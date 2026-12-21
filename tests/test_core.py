import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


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


class CollectionLimitTests(unittest.TestCase):
    def test_default_collection_limit_is_ten(self):
        self.assertEqual(main.DEFAULT_CONFIG["max_ads_per_run"], 10)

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
        self.assertEqual(config["max_ads_per_run"], 10)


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


if __name__ == "__main__":
    unittest.main()
