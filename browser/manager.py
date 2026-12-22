"""Own the persistent Playwright context and page lifecycle."""
from __future__ import annotations

from playwright.sync_api import sync_playwright


class BrowserManager:
    """Context manager for one persistent Chrome profile in the worker thread."""

    def __init__(self, user_data_dir, *, channel="chrome", headless=False,
                 viewport=None, args=None):
        self.user_data_dir = str(user_data_dir)
        self.channel = channel
        self.headless = headless
        self.viewport = viewport or {"width": 1365, "height": 900}
        self.args = list(args or ["--start-maximized"])
        self.playwright = None
        self.context = None
        self.page = None

    def __enter__(self):
        self.playwright = sync_playwright().start()
        try:
            self.context = self.playwright.chromium.launch_persistent_context(
                user_data_dir=self.user_data_dir,
                channel=self.channel,
                headless=self.headless,
                viewport=self.viewport,
                args=self.args,
            )
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
            return self
        except Exception:
            self.playwright.stop()
            self.playwright = None
            raise

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            if self.context is not None:
                self.context.close()
        finally:
            if self.playwright is not None:
                self.playwright.stop()
            self.context = None
            self.page = None
            self.playwright = None
        return False
