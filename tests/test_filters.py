import queue
import tempfile
import unittest
from pathlib import Path

from filters.engine import collect_matching_ad_items, matches_keywords
from filters.repository import FilterRepository
from filters.spec import normalize_filter_spec, validate_search_url
from browser.worker import BrowserWorker
from filters.ui import FilterManagerDialog


def sample_filter(name="فروش آپارتمان", **overrides):
    data = {
        "name": name,
        "search_url": "https://divar.ir/s/dezful/buy-residential",
        "city": "دزفول",
        "neighborhood": "فرهنگ‌شهر",
        "target_count": 25,
        "category_id": "real_estate",
        "subcategory_id": "residential_sale",
        "category_fields": {"price_min": "1000", "price_max": "5000", "area_min": "80"},
        "include_keywords": ["آسانسور", "پارکینگ"],
        "exclude_keywords": ["قولنامه"],
    }
    data.update(overrides)
    return data


class FilterSpecTests(unittest.TestCase):
    def test_normalizes_and_preserves_filter_conditions(self):
        value = normalize_filter_spec(sample_filter(
            include_keywords="آسانسور، پارکینگ\nآسانسور",
            exclude_keywords="قولنامه, معاوضه",
        ))
        self.assertEqual(value["target_count"], 25)
        self.assertEqual(value["include_keywords"], ["آسانسور", "پارکینگ"])
        self.assertEqual(value["exclude_keywords"], ["قولنامه", "معاوضه"])
        self.assertEqual(value["category_fields"]["price_min"], "1000")

    def test_rejects_non_divar_or_non_search_urls(self):
        for url in (
            "https://example.com/s/dezful",
            "https://divar.ir/v/123",
            "file:///s/dezful",
            "https://user:pass@divar.ir/s/dezful",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_search_url(url)

    def test_accepts_verified_catalog_category_without_legacy_registry_mapping(self):
        value = normalize_filter_spec(sample_filter(
            search_url="https://divar.ir/s/dezful/real-estate",
            category_node_id="dezful.real-estate",
            category_city="dezful",
            category_title="املاک",
            category_breadcrumb=["املاک"],
        ))
        self.assertEqual(value["category_node_id"], "dezful.real-estate")
        self.assertEqual(value["category_city"], "dezful")
        self.assertEqual(value["category_breadcrumb"], ["املاک"])
        self.assertEqual(value["category_id"], "")
        self.assertEqual(value["category_fields"], {})

    def test_rejects_forged_catalog_category_or_mismatched_url(self):
        with self.assertRaises(ValueError):
            normalize_filter_spec(sample_filter(
                category_node_id="dezful.not-a-real-category",
                category_city="dezful",
                category_title="املاک",
                category_breadcrumb=["املاک"],
            ))
        with self.assertRaises(ValueError):
            normalize_filter_spec(sample_filter(
                search_url="https://divar.ir/s/dezful/buy-residential",
                category_node_id="dezful.real-estate",
                category_city="dezful",
                category_title="املاک",
                category_breadcrumb=["املاک"],
            ))

    def test_rejects_invalid_count_and_conflicting_keywords(self):
        with self.assertRaises(ValueError):
            normalize_filter_spec(sample_filter(target_count=0))
        with self.assertRaises(ValueError):
            normalize_filter_spec(sample_filter(
                include_keywords=["پارکینگ"], exclude_keywords=["پارکینگ"]
            ))
        with self.assertRaises(ValueError):
            normalize_filter_spec(sample_filter(
                include_keywords=["پارکينگ"], exclude_keywords=["پارکینگ"]
            ))

    def test_rejects_invalid_category_fields_and_range(self):
        with self.assertRaises(ValueError):
            normalize_filter_spec(sample_filter(category_fields={"rooms": "12"}))
        with self.assertRaises(ValueError):
            normalize_filter_spec(sample_filter(
                category_fields={"price_min": "9000", "price_max": "100"}
            ))


class KeywordFilterTests(unittest.TestCase):
    def test_all_include_terms_must_match_and_any_exclude_rejects(self):
        self.assertTrue(matches_keywords("آپارتمان دارای آسانسور و پارکینگ", ["آسانسور", "پارکینگ"], []))
        self.assertFalse(matches_keywords("آپارتمان دارای آسانسور", ["آسانسور", "پارکینگ"], []))
        self.assertFalse(matches_keywords("پارکینگ قولنامه‌ای", ["پارکینگ"], ["قولنامه"]))
        self.assertTrue(matches_keywords("آپارتمان سنددار", [], ["قولنامه"]))

    def test_keyword_matching_normalizes_arabic_yah_kaf_and_zwnj(self):
        self.assertTrue(matches_keywords("آپارتمان دارای پارکينگ", ["پارکینگ"], []))
        self.assertFalse(matches_keywords("قولنامه ای", [], ["قولنامه‌ای"]))

    def test_collection_counts_observed_rejected_cards_for_scroll_progress(self):
        seen = set()
        items = [
            {"url": "https://divar.ir/v/rejected", "text": "زمین قولنامه‌ای"},
            {"url": "https://divar.ir/v/accepted", "text": "آپارتمان آسانسور پارکینگ"},
            {"url": "https://divar.ir/v/accepted", "text": "duplicate"},
        ]
        accepted, observed = collect_matching_ad_items(
            items, seen, 10, ["آسانسور"], ["قولنامه"]
        )
        self.assertEqual(accepted, ["https://divar.ir/v/accepted"])
        self.assertEqual(observed, 2)
        self.assertEqual(len(seen), 2)

    def test_legacy_link_only_items_work_without_keyword_conditions(self):
        accepted, observed = collect_matching_ad_items(
            ["https://divar.ir/v/one", "https://divar.ir/v/two"], set(), 10
        )
        self.assertEqual(len(accepted), 2)
        self.assertEqual(observed, 2)


class FilterWorkerIntegrationTests(unittest.TestCase):
    def test_worker_applies_saved_keywords_once_and_keeps_manual_collection_unfiltered(self):
        class FakePage:
            def __init__(self):
                self.items = [
                    {"url": "https://divar.ir/v/rejected", "text": "آپارتمان قولنامه‌ای"},
                    {"url": "https://divar.ir/v/accepted", "text": "آپارتمان دارای آسانسور"},
                ]

            def evaluate(self, _script):
                return {"items": list(self.items), "links": [item["url"] for item in self.items], "atBottom": False}

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            events = queue.Queue()
            worker = BrowserWorker(events, queue.Queue(), queue.Queue(), {
                "_authorized_ad_ids_file": str(root / "authorized.txt"),
                "_extracted_ids_file": str(root / "extracted.txt"),
                "_config_path": str(root / "config.json"),
                "max_scrolls": 5,
                "_active_filter_spec": {
                    "include_keywords": ["آسانسور"],
                    "exclude_keywords": ["قولنامه"],
                },
            })
            worker.page = FakePage()
            worker.collect(1)
            first_ads = next(value for kind, value in list(events.queue) if kind == "ads")
            self.assertEqual(first_ads, ["https://divar.ir/v/accepted"])
            self.assertNotIn("_active_filter_spec", worker.config)
            self.assertFalse(worker.collecting)

            events.queue.clear()
            worker.page.items = [{"url": "https://divar.ir/v/manual", "text": "بدون واژه فیلتر"}]
            worker.collect(1)
            second_ads = next(value for kind, value in list(events.queue) if kind == "ads")
            self.assertEqual(second_ads, ["https://divar.ir/v/manual"])

    def test_collection_falls_back_to_links_when_items_is_empty(self):
        class LinksOnlyPage:
            def __init__(self):
                self.reads = 0

            def evaluate(self, _script):
                self.reads += 1
                return {
                    "items": [],
                    "links": ["https://divar.ir/v/fallback-one", "https://divar.ir/v/fallback-two"],
                    "atBottom": True,
                }

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            events = queue.Queue()
            worker = BrowserWorker(events, queue.Queue(), queue.Queue(), {
                "_authorized_ad_ids_file": str(root / "authorized.txt"),
                "_extracted_ids_file": str(root / "extracted.txt"),
                "_config_path": str(root / "config.json"),
                "max_scrolls": 5,
            })
            worker.page = LinksOnlyPage()
            worker.collect(2)
            self.assertEqual(worker.ads, [
                "https://divar.ir/v/fallback-one",
                "https://divar.ir/v/fallback-two",
            ])

    def test_filter_scan_stops_after_three_no_growth_rounds_even_before_bottom(self):
        from browser.dom import _LISTING_STATE_JS, _SCROLL_LISTING_JS

        class FakePage:
            def __init__(self):
                self.scroll_calls = 0
                self.items = [
                    {"url": "https://divar.ir/v/rejected", "text": "فروش زمین"}
                ]

            def evaluate(self, script):
                if script == _LISTING_STATE_JS:
                    return {
                        "items": list(self.items),
                        "links": [item["url"] for item in self.items],
                        "atBottom": False,
                    }
                if script == _SCROLL_LISTING_JS:
                    self.scroll_calls += 1
                    return {"moved": True, "atBottom": False}
                raise AssertionError("Unexpected browser script")

            def wait_for_function(self, *_args, **_kwargs):
                return None

            def wait_for_timeout(self, _milliseconds):
                return None

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            events = queue.Queue()
            worker = BrowserWorker(events, queue.Queue(), queue.Queue(), {
                "_authorized_ad_ids_file": str(root / "authorized.txt"),
                "_extracted_ids_file": str(root / "extracted.txt"),
                "_config_path": str(root / "config.json"),
                "max_scrolls": 100,
                "_active_filter_spec": {
                    "name": "فیلتر آزمایشی",
                    "include_keywords": ["آسانسور"],
                    "exclude_keywords": [],
                },
            })
            worker.page = FakePage()
            worker.collect(5)

            self.assertEqual(worker.page.scroll_calls, 3)
            self.assertEqual(worker.ads, [])
            self.assertEqual(worker.config["max_scrolls"], 100)
            self.assertIn(
                ("collection_complete", 0),
                [(event.kind, event.value) for event in list(events.queue)],
            )

    def test_filter_scan_has_a_hard_scroll_cap_when_new_cards_keep_appearing(self):
        from browser.dom import _LISTING_STATE_JS, _SCROLL_LISTING_JS

        class GrowingFakePage:
            def __init__(self):
                self.scroll_calls = 0
                self.card_number = 0

            def evaluate(self, script):
                if script == _LISTING_STATE_JS:
                    self.card_number += 1
                    item = {
                        "url": f"https://divar.ir/v/rejected-{self.card_number}",
                        "text": "فروش زمین",
                    }
                    return {
                        "items": [item],
                        "links": [item["url"]],
                        "atBottom": False,
                    }
                if script == _SCROLL_LISTING_JS:
                    self.scroll_calls += 1
                    return {"moved": True, "atBottom": False}
                raise AssertionError("Unexpected browser script")

            def wait_for_function(self, *_args, **_kwargs):
                return None

            def wait_for_timeout(self, _milliseconds):
                return None

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            worker = BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {
                "_authorized_ad_ids_file": str(root / "authorized.txt"),
                "_extracted_ids_file": str(root / "extracted.txt"),
                "_config_path": str(root / "config.json"),
                "max_scrolls": 100,
                "_active_filter_spec": {
                    "name": "فیلتر آزمایشی",
                    "include_keywords": ["آسانسور"],
                    "exclude_keywords": [],
                },
            })
            worker.page = GrowingFakePage()
            worker.collect(50)

            self.assertEqual(worker.page.scroll_calls, 12)
            self.assertEqual(len(worker.ads), 0)

    def test_filter_dialog_module_imports_without_creating_a_window(self):
        self.assertTrue(callable(FilterManagerDialog))


class FilterRepositoryTests(unittest.TestCase):
    def test_filters_persist_update_copy_delete_and_run_snapshot_survives(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repository = FilterRepository(Path(temp_dir) / "profile.db")
            saved = repository.save_filter(sample_filter())
            reopened = FilterRepository(Path(temp_dir) / "profile.db")
            self.assertEqual(reopened.get_filter(saved["id"])["city"], "دزفول")
            self.assertEqual(len(reopened.list_filters()), 1)

            updated = dict(saved)
            updated["name"] = "نسخه ویرایش‌شده"
            updated["target_count"] = 40
            changed = reopened.save_filter(updated, saved["id"])
            self.assertEqual(changed["target_count"], 40)

            copied = reopened.copy_filter(saved["id"], "کپی مستقل")
            self.assertNotEqual(copied["id"], saved["id"])
            self.assertEqual(copied["target_count"], 40)

            run_id = reopened.start_run(saved["id"], changed)
            self.assertTrue(reopened.finish_run(run_id, "completed", 17))
            reopened.delete_filter(saved["id"])
            runs = reopened.list_runs()
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["filter_snapshot"]["name"], "نسخه ویرایش‌شده")
            self.assertEqual(runs[0]["result_count"], 17)
            self.assertEqual(runs[0]["status"], "completed")

    def test_profile_databases_are_isolated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            first = FilterRepository(Path(temp_dir) / "profile-a.db")
            second = FilterRepository(Path(temp_dir) / "profile-b.db")
            first.save_filter(sample_filter("فیلتر پروفایل اول"))
            self.assertEqual(len(first.list_filters()), 1)
            self.assertEqual(second.list_filters(), [])

    def test_running_status_can_finish_only_once(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repository = FilterRepository(Path(temp_dir) / "profile.db")
            run_id = repository.start_run(None, sample_filter())
            self.assertTrue(repository.finish_run(run_id, "stopped", 3, "user"))
            self.assertFalse(repository.finish_run(run_id, "completed", 25))
            with self.assertRaises(ValueError):
                repository.finish_run(run_id, "unknown")


if __name__ == "__main__":
    unittest.main()
