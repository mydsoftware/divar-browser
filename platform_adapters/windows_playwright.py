"""Windows Playwright adapter with explicit runtime capabilities.

This adapter intentionally owns only the browser lifecycle. Domain workflows remain
in BrowserWorker and can receive another implementation through BrowserAdapter.
"""
from __future__ import annotations

import platform
from pathlib import Path
from typing import Any

from browser.manager import BrowserManager


class WindowsPlaywrightAdapter:
    """Persistent Chrome/Chromium adapter for Windows desktop installations."""

    platform_id = "windows"

    def __init__(self, user_data_dir: str | Path, *, channel: str = "chrome",
                 headless: bool = False, viewport: dict[str, int] | None = None,
                 args: list[str] | None = None, **_: Any):
        if platform.system().lower() != "windows":
            raise RuntimeError("WindowsPlaywrightAdapter فقط روی Windows قابل اجراست.")
        self.user_data_dir = str(Path(user_data_dir).expanduser().resolve())
        self.channel = channel
        self.headless = bool(headless)
        self.viewport = viewport or {"width": 1365, "height": 900}
        self.args = list(args or [])
        self._manager = None
        self.page = None

    @classmethod
    def capabilities(cls) -> dict[str, Any]:
        return {
            "platform": cls.platform_id,
            "persistent_context": True,
            "headless": True,
            "headful": True,
            "manual_login": True,
            "session_persistence": True,
            "cdp": False,
            "requires_local_browser": True,
        }

    def __enter__(self):
        self._manager = BrowserManager(
            self.user_data_dir,
            channel=self.channel,
            headless=self.headless,
            viewport=self.viewport,
            args=self.args,
        )
        try:
            self._manager.__enter__()
            self.page = self._manager.page
            return self
        except Exception:
            self._manager = None
            raise

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            if self._manager is not None:
                return self._manager.__exit__(exc_type, exc_value, traceback)
        finally:
            self._manager = None
            self.page = None
        return False
