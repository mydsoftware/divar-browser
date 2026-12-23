import unittest

from extraction.search import normalize_keyword_request


class FakeSearchLocator:
    def __init__(self, page, count=1, entries=None, is_suggestion=False):
        self.page = page
        self.value = ""
        self.visible_count = count
        self.is_suggestion = is_suggestion
        self.entries = entries or [{
            "index": index, "visible": True, "disabled": False,
            "label": "جستجو در همهٔ آگهی‌ها", "tag": "input"
        } for index in range(count)]

    def count(self):
        return self.visible_count

    def evaluate_all(self, _script):
        return self.entries

    def nth(self, _index):
        return self

    def bounding_box(self):
        if self.is_suggestion:
            return {"x": 110, "y": 145, "width": 300, "height": 36}
        return {"x": 100, "y": 100, "width": 400, "height": 40}

    def is_visible(self):
        return True

    def is_enabled(self):
        return True

    def fill(self, value, timeout=None):
        self.value = value

    def click(self, timeout=None):
        self.page.first_suggestion_clicked = True
        self.page.url = "https://divar.ir/s/keyword-results"


class FakeSearchPage:
    def __init__(self, search_count=1):
        self.url = "https://divar.ir/"
        self.locator_instance = FakeSearchLocator(self, search_count)
        self.suggestion_locator = FakeSearchLocator(self, 1, is_suggestion=True)
        self.first_suggestion_clicked = False
        self.visited_urls = []

    def goto(self, url, **_kwargs):
        self.url = url
        self.visited_urls.append(url)

    def locator(self, _selector):
        if "input" in _selector:
            return self.locator_instance
        return self.suggestion_locator

    def get_by_role(self, role):
        if role == "option":
            return self.suggestion_locator
        raise AssertionError(f"Unexpected role: {role}")

    def wait_for_function(self, _script, timeout=None, arg=None):
        return True

    def wait_for_load_state(self, _state, timeout=None):
        return True

    def wait_for_url(self, predicate, timeout=None):
        if not predicate(self.url):
            raise AssertionError("Search results URL was not reached")


class KeywordSearchWorkerTests(unittest.TestCase):
    def test_worker_does_not_guess_a_search_url_when_search_box_is_ambiguous(self):
        import queue
        from browser.worker import BrowserWorker

        worker = BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {
            "group_url": "https://divar.ir/s/dezful/buy-residential"
        })
        worker.page = FakeSearchPage(search_count=2)
        worker.search_by_keyword({"keyword": "خانه", "target_count": 3})
        self.assertEqual(worker.ads, [])
        self.assertEqual(worker.page.url, "https://divar.ir/s/dezful")
        initial_event = worker.events.get_nowait()
        self.assertEqual(initial_event.kind, "status")
        event = worker.events.get_nowait()
        self.assertEqual(event.kind, "error")
        self.assertIn("چند کادر جستجوی هم‌اولویت", event.value)

    def test_worker_uses_visible_search_ui_and_then_extracts(self):
        import queue
        from browser.worker import BrowserWorker

        class Worker(BrowserWorker):
            def collect(self, requested_limit=None):
                self.collected_limit = requested_limit
                self.ads = ["https://divar.ir/v/sample"]
            def extract_details(self):
                self.details_called = True

        worker = Worker(queue.Queue(), queue.Queue(), queue.Queue(), {
            "group_url": "https://divar.ir/s/dezful/buy-residential"
        })
        worker.page = FakeSearchPage()
        worker.search_by_keyword({
            "keyword": "آپارتمان دزفول", "target_count": 7, "message": "سلام"
        })
        self.assertEqual(worker.page.visited_urls[0], "https://divar.ir/s/dezful")
        self.assertEqual(worker.page.url, "https://divar.ir/s/keyword-results")
        self.assertEqual(worker.page.locator_instance.value, "آپارتمان دزفول")
        self.assertTrue(worker.page.first_suggestion_clicked)
        self.assertEqual(worker.collected_limit, 7)
        self.assertTrue(worker.details_called)

    def test_city_url_is_derived_from_configured_group_url(self):
        import queue
        from browser.worker import BrowserWorker

        worker = BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {
            "group_url": "https://divar.ir/s/ahvaz/rent-residential"
        })
        self.assertEqual(worker._configured_city_search_url(), "https://divar.ir/s/ahvaz")

    def test_rejects_group_url_without_a_divar_city_path(self):
        import queue
        from browser.worker import BrowserWorker

        worker = BrowserWorker(queue.Queue(), queue.Queue(), queue.Queue(), {
            "group_url": "https://divar.ir/v/some-ad"
        })
        with self.assertRaisesRegex(RuntimeError, "شهر از تنظیمات فعلی قابل تشخیص نیست"):
            worker._configured_city_search_url()

class KeywordSearchValidationTests(unittest.TestCase):
    def test_normalizes_keyword_and_count(self):
        self.assertEqual(
            normalize_keyword_request({
                "keyword": "  آپارتمان دزفول  ",
                "target_count": "25",
                "message": " سلام ",
            }),
            {"keyword": "آپارتمان دزفول", "target_count": 25, "message": "سلام"},
        )

    def test_rejects_empty_keyword(self):
        with self.assertRaisesRegex(ValueError, "کلمه کلیدی"):
            normalize_keyword_request({"keyword": "  ", "target_count": 5})

    def test_rejects_invalid_count(self):
        for value in ("0", "-1", "abc", ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_keyword_request({"keyword": "خانه", "target_count": value})

    def test_rejects_oversized_input(self):
        with self.assertRaises(ValueError):
            normalize_keyword_request({"keyword": "x" * 161, "target_count": 1})
        with self.assertRaises(ValueError):
            normalize_keyword_request({
                "keyword": "خانه", "target_count": 1, "message": "x" * 2001
            })


if __name__ == "__main__":
    unittest.main()
