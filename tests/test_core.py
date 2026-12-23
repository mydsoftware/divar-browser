import queue
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

import main
import browser.worker as worker_module


class UrlValidationTests(unittest.TestCase):
    def test_accepts_divar_ad_url(self):
        self.assertTrue(main.valid_ad("https://divar.ir/v/abc123"))

    def test_accepts_divar_subdomain_ad_url(self):
        self.assertTrue(main.valid_ad("https://www.divar.ir/v/abc123"))

    def test_rejects_lookalike_domain(self):
        self.assertFalse(main.valid_ad("https://notdivar.ir/v/abc123"))
        self.assertFalse(main.valid_ad("https://divar.ir.example.com/v/abc123"))

    def test_rejects_non_ad_path(self):
        self.assertFalse(main.valid_ad("https://divar.ir/s/dezful/buy-residential"))

    def test_extracts_ad_identifier(self):
        self.assertEqual(main.identifier("https://divar.ir/v/abc123?ref=home"), "abc123")


class DivarDomSelectorTests(unittest.TestCase):
    def test_chat_button_uses_confirmed_accessible_name(self):
        self.assertEqual(main.CHAT_BUTTON_NAME, "چت")

    def test_chat_url_pattern_matches_observed_divar_chat_route(self):
        self.assertRegex("https://divar.ir/chat/gaoGVQlL", main.CHAT_URL_PATTERN)
        self.assertRegex("https://www.divar.ir/chat/abc123", main.CHAT_URL_PATTERN)
        self.assertNotRegex("https://divar.ir/v/gaoGVQlL", main.CHAT_URL_PATTERN)
        self.assertNotRegex("https://divar.ir/chat", main.CHAT_URL_PATTERN)

    def test_composer_targets_chat_textarea_not_ad_note(self):
        self.assertEqual(
            main.MESSAGE_COMPOSER_SELECTOR,
            'textarea[placeholder="متنی بنویسید"]',
        )
        self.assertNotEqual(
            main.MESSAGE_COMPOSER_SELECTOR,
            'textarea[placeholder="یادداشت شما..."]',
        )

    def test_send_button_uses_confirmed_accessible_name(self):
        self.assertEqual(main.SEND_BUTTON_NAME, "ارسال پیام")


class ResponsiveLayoutTests(unittest.TestCase):
    def test_responsive_column_count_switches_at_narrow_width(self):
        self.assertEqual(main.responsive_column_count(619), 1)
        self.assertEqual(main.responsive_column_count(620), 2)
        self.assertEqual(main.responsive_column_count(900), 2)

    def test_responsive_column_count_supports_custom_breakpoint(self):
        self.assertEqual(main.responsive_column_count(499, breakpoint=500), 1)
        self.assertEqual(main.responsive_column_count(500, breakpoint=500), 2)


class CollectionLimitTests(unittest.TestCase):
    def test_parser_accepts_targets_above_nine_without_an_artificial_cap(self):
        for value in ("10", "20", "50", "500"):
            with self.subTest(value=value):
                self.assertEqual(main.parse_collection_limit(value), int(value))

    def test_parser_rejects_zero_and_non_integer_values(self):
        for value in ("0", "-1", "abc", ""):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    main.parse_collection_limit(value)

    def test_default_collection_limit_is_thirty(self):
        self.assertEqual(main.DEFAULT_CONFIG["max_ads_per_run"], 30)

    def test_read_config_preserves_custom_collection_limit(self):
        import json
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(
                json.dumps({"max_ads_per_run": 5}),
                encoding="utf-8",
            )
            with patch.object(main, "CONFIG", config_path):
                config = main.read_config()
        self.assertEqual(config["max_ads_per_run"], 5)
        self.assertEqual(config["delay_seconds"], 8)

    def test_read_config_uses_defaults_when_file_is_missing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "missing.json"
            with patch.object(main, "CONFIG", config_path):
                config = main.read_config()
        self.assertEqual(config["max_ads_per_run"], 30)


class ConsentCreationWorkflowTests(unittest.TestCase):
    def test_allowlist_is_created_only_after_explicit_confirmation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            extracted = Path(temp_dir) / "extracted_ad_ids.txt"
            authorized = Path(temp_dir) / "authorized_ad_ids.txt"
            extracted.write_text("abc123\nxyz789\n", encoding="utf-8")
            self.assertFalse(main.create_authorized_from_extracted(
                confirmed=False, extracted_path=extracted, authorized_path=authorized
            ))
            self.assertFalse(authorized.exists())
            self.assertTrue(main.create_authorized_from_extracted(
                confirmed=True, extracted_path=extracted, authorized_path=authorized
            ))
            self.assertEqual(authorized.read_text(encoding="utf-8"), extracted.read_text(encoding="utf-8"))

    def test_new_extraction_clears_previous_authorization(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            authorized = Path(temp_dir) / "authorized_ad_ids.txt"
            authorized.write_text("old_id\n", encoding="utf-8")
            main.clear_authorized_ad_ids(authorized)
            self.assertFalse(authorized.exists())


class ConsentAllowlistTests(unittest.TestCase):
    def test_reads_one_valid_id_per_line_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "authorized_ad_ids.txt"
            path.write_text("\n".join([
                "# confirmed contacts", "abc123", "", " xyz789 ",
                "abc123", "invalid id", "",
            ]), encoding="utf-8")
            self.assertEqual(main.authorized_ad_ids(path), {"abc123", "xyz789"})

    def test_missing_file_denies_all_ads(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "missing.txt"
            self.assertEqual(main.authorized_ad_ids(path), set())
            self.assertFalse(main.is_authorized_ad("https://divar.ir/v/abc123", path))

    def test_empty_file_denies_all_ads(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "authorized_ad_ids.txt"
            path.write_text("", encoding="utf-8")
            self.assertEqual(main.authorized_ad_ids(path), set())

    def test_only_file_allowlisted_ad_is_authorized(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "authorized_ad_ids.txt"
            path.write_text("abc123", encoding="utf-8")
            self.assertTrue(main.is_authorized_ad("https://divar.ir/v/abc123", path))
            self.assertFalse(main.is_authorized_ad("https://divar.ir/v/other", path))
            self.assertFalse(main.is_authorized_ad("https://notdivar.ir/v/abc123", path))


class HistoryTests(unittest.TestCase):
    def test_only_completed_decisions_are_skipped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "history.sqlite"
            with patch.object(main, "DB", db_path):
                history = main.History()
                history.save("https://divar.ir/v/error1", "failed", "temporary failure")
                self.assertFalse(history.exists("error1"))

                history.save("https://divar.ir/v/check1", "needs_manual_check")
                self.assertFalse(history.exists("check1"))

                history.save("https://divar.ir/v/sent1", "send_clicked")
                self.assertTrue(history.exists("sent1"))

                history.save("https://divar.ir/v/confirmed1", "sent")
                self.assertTrue(history.exists("confirmed1"))

                history.save("https://divar.ir/v/skip1", "skipped")
                self.assertTrue(history.exists("skip1"))
                history.close()


class ProcessingGuardTests(unittest.TestCase):
    def test_unapproved_ad_is_never_opened_or_sent(self):
        url = "https://divar.ir/v/unapproved"

        class FakeHistory:
            def __init__(self):
                self.saved = []

            def save(self, *args):
                self.saved.append(args)

            def exists(self, _ad_id):
                raise AssertionError("Unauthorized ads must be rejected before history lookup")

        class NeverNavigatePage:
            def goto(self, *_args, **_kwargs):
                raise AssertionError("Unapproved ads must never be opened")

        worker = main.BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {})
        worker.history = FakeHistory()
        worker.page = NeverNavigatePage()
        with patch.object(worker_module, "is_authorized_ad", return_value=False):
            worker.process_urls([url])

        self.assertEqual(worker.history.saved[0][1], "needs_manual_check")

    def test_duplicate_completed_ad_is_not_opened_again(self):
        url = "https://divar.ir/v/already-sent"

        class CompletedHistory:
            def exists(self, _ad_id):
                return True

        class NeverNavigatePage:
            def goto(self, *_args, **_kwargs):
                raise AssertionError("Completed ads must not be processed again")

        worker = main.BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {})
        worker.history = CompletedHistory()
        worker.page = NeverNavigatePage()
        with patch.object(worker_module, "is_authorized_ad", return_value=True):
            worker.process_urls([url])

    def test_rate_limit_prevents_starting_any_ad_processing(self):
        class NeverNavigatePage:
            def goto(self, *_args, **_kwargs):
                raise AssertionError("No navigation is allowed after HTTP 429")

        worker = main.BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {})
        worker.page = NeverNavigatePage()
        worker.rate_limited.set()
        worker.process_urls(["https://divar.ir/v/ad-1"])


class UniqueAdCollectionTests(unittest.TestCase):
    def test_collects_more_than_nine_ads_for_common_target_sizes(self):
        for target in (10, 20, 50):
            with self.subTest(target=target):
                seen = set()
                links = [f"https://divar.ir/v/ad-{i}" for i in range(target)]
                collected = main.collect_unique_ad_urls(links, seen, target)
                self.assertEqual(len(collected), target)
                self.assertEqual(len(seen), target)

    def test_deduplicates_links_across_lazy_loaded_batches(self):
        seen = set()
        first = [f"https://divar.ir/v/ad-{i}" for i in range(10)]
        second = [f"https://divar.ir/v/ad-{i}" for i in range(5, 15)]
        self.assertEqual(len(main.collect_unique_ad_urls(first, seen, 20)), 10)
        self.assertEqual(len(main.collect_unique_ad_urls(second, seen, 20)), 5)
        self.assertEqual(len(seen), 15)

    def test_ignores_non_ad_and_invalid_urls(self):
        seen = set()
        links = [
            "https://divar.ir/s/dezful",
            "https://example.com/v/not-divar",
            "https://divar.ir/v/valid?ref=home",
            "https://divar.ir/v/valid#details",
        ]
        self.assertEqual(
            main.collect_unique_ad_urls(links, seen, 10),
            ["https://divar.ir/v/valid"],
        )



class CollectionSafetyTests(unittest.TestCase):
    def test_zero_limit_returns_no_ads(self):
        self.assertEqual(main.collect_unique_ad_urls(
            ["https://divar.ir/v/a"], set(), 0
        ), [])

    def test_collection_finishes_at_target(self):
        self.assertTrue(main.should_finish_collection(10, 10, False, 0, 0))

    def test_collection_finishes_only_after_confirmed_bottom_without_growth(self):
        self.assertFalse(main.should_finish_collection(8, 20, True, 1, 1))
        self.assertTrue(main.should_finish_collection(8, 20, True, 2, 2))

    def test_collection_has_a_hard_no_growth_bound(self):
        self.assertTrue(main.should_finish_collection(3, 20, False, 6, 0))

    def test_detects_only_divar_http_429(self):
        self.assertTrue(main.is_divar_rate_limit_response(
            SimpleNamespace(url="https://divar.ir/v/search", status=429)
        ))
        self.assertTrue(main.is_divar_rate_limit_response(
            SimpleNamespace(url="https://api.divar.ir/v1/search", status=429)
        ))
        self.assertFalse(main.is_divar_rate_limit_response(
            SimpleNamespace(url="https://example.com/v/search", status=429)
        ))
        self.assertFalse(main.is_divar_rate_limit_response(
            SimpleNamespace(url="https://divar.ir/v/search", status=503)
        ))

    def test_worker_marks_rate_limit_and_does_not_retry(self):
        worker = main.BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {})
        worker._on_response(SimpleNamespace(
            url="https://divar.ir/v/search", status=429
        ))
        self.assertTrue(worker.rate_limited.is_set())

    def test_manual_stop_preserves_partial_results_and_does_not_continue_scrolling(self):
        events = queue.Queue()
        worker = main.BrowserWorker(events, queue.Queue(), queue.Queue(), {
            "max_ads_per_run": 20,
            "max_scrolls": 20,
        })
        worker.stop_event.set()

        class NeverReadPage:
            def evaluate(self, _script):
                raise AssertionError("Collection must not read or scroll after stop")

        worker.page = NeverReadPage()
        with patch.object(worker_module, "clear_authorized_ad_ids"), \
             patch.object(worker_module, "save_extracted_ad_ids") as save_ids, \
             patch.object(worker_module, "write_config"):
            worker.collect(20)

        save_ids.assert_called_with([], None)
        emitted = []
        while not events.empty():
            emitted.append(events.get_nowait())
        self.assertIn(("collection_stopped", "user"), emitted)
        self.assertFalse(any(kind == "collection_complete" for kind, _ in emitted))

    def test_collection_stops_immediately_when_429_arrives_mid_scroll(self):
        events = queue.Queue()
        worker = main.BrowserWorker(events, queue.Queue(), queue.Queue(), {
            "max_ads_per_run": 20,
            "max_scrolls": 20,
        })

        class RateLimitedPage:
            def evaluate(self, script):
                if script == main._LISTING_STATE_JS:
                    return {
                        "links": [f"https://divar.ir/v/ad-{i}" for i in range(9)],
                        "atBottom": False,
                    }
                if script == main._SCROLL_LISTING_JS:
                    worker.rate_limited.set()
                    return {"moved": True, "atBottom": False}
                raise AssertionError("Unexpected page evaluation script")

        worker.page = RateLimitedPage()
        with patch.object(worker_module, "clear_authorized_ad_ids"), \
             patch.object(worker_module, "save_extracted_ad_ids"), \
             patch.object(worker_module, "write_config"):
            worker.collect(20)

        errors = [value for kind, value in list(events.queue) if kind == "error"]
        self.assertFalse(errors, f"worker emitted an error: {errors}")
        self.assertEqual(len(worker.ads), 9)
        emitted = []
        while not events.empty():
            emitted.append(events.get_nowait())
        self.assertIn(("collection_stopped", "http_429"), emitted)
        self.assertFalse(any(kind == "collection_complete" for kind, _ in emitted))

    def test_collect_handles_virtualized_batches_of_more_than_nine_ads(self):
        # Each batch represents a virtualized list replacing most previously rendered cards.
        batches = []
        start = 0
        for _ in range(7):
            batches.append([
                f"https://divar.ir/v/ad-{index}"
                for index in range(start, min(start + 9, 50))
            ])
            start += 7

        class FakePage:
            def __init__(self, values):
                self.values = values
                self.index = 0

            def evaluate(self, script):
                if script == main._LISTING_STATE_JS:
                    return {
                        "links": self.values[self.index],
                        "top": self.index * 700,
                        "height": 10000,
                        "client": 900,
                        "atBottom": self.index == len(self.values) - 1,
                    }
                if script == main._SCROLL_LISTING_JS:
                    previous = self.index
                    self.index = min(self.index + 1, len(self.values) - 1)
                    return {
                        "moved": self.index > previous,
                        "atBottom": self.index == len(self.values) - 1,
                    }
                raise AssertionError("Unexpected page evaluation script")

            def wait_for_function(self, *args, **kwargs):
                return True

            def wait_for_timeout(self, _milliseconds):
                return None

        worker = main.BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {
            "max_ads_per_run": 50,
            "max_scrolls": 20,
        })
        worker.page = FakePage(batches)
        with patch.object(worker_module, "clear_authorized_ad_ids"), \
             patch.object(worker_module, "save_extracted_ad_ids"), \
             patch.object(worker_module, "write_config"):
            worker.collect(50)

        errors = [value for kind, value in list(worker.events.queue) if kind == "error"]
        self.assertFalse(errors, f"worker emitted an error: {errors}")
        self.assertEqual(len(worker.ads), 50)
        self.assertEqual(len(set(worker.ads)), 50)
        self.assertEqual(worker.ads[0], "https://divar.ir/v/ad-0")
        self.assertEqual(worker.ads[-1], "https://divar.ir/v/ad-49")





class ProfileDataIsolationTests(unittest.TestCase):
    def test_extracted_ids_are_written_to_the_selected_profile_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            default_file = root / "legacy_ids.txt"
            profile_file = root / "profile_a" / "extracted_ad_ids.txt"
            with patch.object(main, "AD_IDS_FILE", default_file):
                main.save_extracted_ad_ids(
                    ["https://divar.ir/v/a1", "https://divar.ir/v/a2"],
                    profile_file,
                )
            self.assertEqual(profile_file.read_text(encoding="utf-8"), "a1\na2\n")
            self.assertFalse(default_file.exists())

    def test_consent_allowlists_do_not_cross_profiles(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            extracted_a = root / "a" / "extracted.txt"
            consent_a = root / "a" / "authorized.txt"
            consent_b = root / "b" / "authorized.txt"
            extracted_a.parent.mkdir(parents=True)
            extracted_a.write_text("ad-a\n", encoding="utf-8")
            self.assertTrue(main.create_authorized_from_extracted(
                confirmed=True,
                extracted_path=extracted_a,
                authorized_path=consent_a,
            ))
            url = "https://divar.ir/v/ad-a"
            self.assertTrue(main.is_authorized_ad(url, consent_a))
            self.assertFalse(main.is_authorized_ad(url, consent_b))

    def test_sqlite_history_is_separate_per_profile(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            history_a = main.History(root / "a" / "history.db")
            history_b = main.History(root / "b" / "history.db")
            try:
                url = "https://divar.ir/v/ad-a"
                history_a.save(url, "send_clicked")
                self.assertTrue(history_a.exists("ad-a"))
                self.assertFalse(history_b.exists("ad-a"))
            finally:
                history_a.close()
                history_b.close()


if __name__ == "__main__":
    unittest.main()
