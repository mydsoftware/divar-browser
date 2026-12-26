#!/usr/bin/env python3
"""Real Windows smoke test for persistent Playwright Chrome profiles.

Uses a temporary profile, opens only about:blank, and verifies a synthetic local
cookie survives closing and reopening the persistent browser context.
"""
from __future__ import annotations

import json
import platform
import tempfile
from pathlib import Path
from uuid import uuid4

from browser.manager import BrowserManager


def main() -> int:
    if platform.system().lower() != "windows":
        raise SystemExit("این آزمون باید مستقیماً روی Windows اجرا شود.")
    with tempfile.TemporaryDirectory(prefix="myd-w2-browser-") as temp:
        profile = Path(temp) / "chrome-profile"
        cookie_value = uuid4().hex
        with BrowserManager(str(profile), channel="chrome", headless=False,
                            viewport={"width": 1100, "height": 800}, args=[]) as browser:
            browser.page.goto("about:blank")
            user_agent = browser.page.evaluate("navigator.userAgent")
            browser.context.add_cookies([{
                "name": "myd_w2_probe",
                "value": cookie_value,
                "url": "http://127.0.0.1",
                "httpOnly": True,
                "sameSite": "Lax",
            }])
        with BrowserManager(str(profile), channel="chrome", headless=False,
                            viewport={"width": 1100, "height": 800}, args=[]) as browser:
            cookies = browser.context.cookies(["http://127.0.0.1"])
            persisted = any(
                item.get("name") == "myd_w2_probe" and item.get("value") == cookie_value
                for item in cookies
            )
            result = {
                "platform": platform.platform(),
                "browser_user_agent": user_agent,
                "persistent_profile_reopened": True,
                "synthetic_cookie_persisted": persisted,
                "profile_was_temporary": True,
                "visited_external_sites": False,
            }
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if not persisted:
                return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
