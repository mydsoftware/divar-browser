import unittest
from unittest.mock import MagicMock, patch

from platform_adapters.windows_playwright import WindowsPlaywrightAdapter


class WindowsAdapterTests(unittest.TestCase):
    @patch("platform_adapters.windows_playwright.platform.system", return_value="Windows")
    @patch("platform_adapters.windows_playwright.BrowserManager")
    def test_delegates_context_lifecycle_and_exposes_page(self, manager_factory, _system):
        manager = manager_factory.return_value
        manager.page = object()
        adapter = WindowsPlaywrightAdapter("C:/MYD/profile", headless=True)
        with adapter as active:
            self.assertIs(active, adapter)
            self.assertIs(active.page, manager.page)
        manager_factory.assert_called_once()
        manager.__enter__.assert_called_once()
        manager.__exit__.assert_called_once()

    @patch("platform_adapters.windows_playwright.platform.system", return_value="Linux")
    def test_refuses_to_run_on_non_windows(self, _system):
        with self.assertRaises(RuntimeError):
            WindowsPlaywrightAdapter("/tmp/profile")

    def test_capabilities_are_explicit(self):
        capabilities = WindowsPlaywrightAdapter.capabilities()
        self.assertTrue(capabilities["persistent_context"])
        self.assertTrue(capabilities["manual_login"])
        self.assertTrue(capabilities["session_persistence"])
        self.assertFalse(capabilities["cdp"])


if __name__ == "__main__":
    unittest.main()
