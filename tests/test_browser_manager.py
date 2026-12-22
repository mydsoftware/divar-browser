import unittest
from unittest.mock import MagicMock, patch

from browser.manager import BrowserManager


class BrowserManagerTests(unittest.TestCase):
    def test_owns_persistent_context_and_closes_context_and_playwright(self):
        page = object()
        context = MagicMock()
        context.pages = [page]
        chromium = MagicMock()
        chromium.launch_persistent_context.return_value = context
        playwright = MagicMock()
        playwright.chromium = chromium

        with patch("browser.manager.sync_playwright") as factory:
            factory.return_value.start.return_value = playwright
            with BrowserManager("profile-dir") as manager:
                self.assertIs(manager.page, page)
                chromium.launch_persistent_context.assert_called_once()
            context.close.assert_called_once()
            playwright.stop.assert_called_once()

    def test_stops_playwright_if_context_launch_fails(self):
        playwright = MagicMock()
        playwright.chromium.launch_persistent_context.side_effect = RuntimeError("launch failed")
        with patch("browser.manager.sync_playwright") as factory:
            factory.return_value.start.return_value = playwright
            with self.assertRaises(RuntimeError):
                with BrowserManager("profile-dir"):
                    pass
            playwright.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
