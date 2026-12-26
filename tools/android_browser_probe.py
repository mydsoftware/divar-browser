#!/usr/bin/env python3
"""Read-only feasibility probe for browser automation in Android/Termux.

The probe does not install packages, start browsers, read cookies, or modify profiles.
It reports local runtime facts and checks only loopback DevTools endpoints.
"""
from __future__ import annotations

import importlib.util
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen


def command_output(command: list[str], timeout: float = 2.0) -> str | None:
    executable = shutil.which(command[0])
    if not executable:
        return None
    try:
        result = subprocess.run(
            [executable, *command[1:]], capture_output=True, text=True,
            timeout=timeout, check=False,
        )
        value = (result.stdout or result.stderr).strip()
        return value[:500] if value else f"exit_code={result.returncode}"
    except Exception as exc:
        return f"error: {type(exc).__name__}: {exc}"


def probe_http(port: int) -> dict:
    url = f"http://127.0.0.1:{port}/json/version"
    try:
        with urlopen(url, timeout=0.6) as response:
            payload = response.read(4096).decode("utf-8", errors="replace")
        try:
            data = json.loads(payload)
            return {"port": port, "reachable": True,
                    "browser": data.get("Browser"), "protocol": data.get("Protocol-Version")}
        except json.JSONDecodeError:
            return {"port": port, "reachable": True, "response": "non-json"}
    except Exception as exc:
        return {"port": port, "reachable": False, "error": type(exc).__name__}


def main() -> int:
    prefixes = ["/data/data/com.termux/files/usr/bin", "/usr/bin", "/system/bin"]
    browser_names = ["chromium", "chromium-browser", "chrome", "google-chrome",
                     "firefox", "termux-chromium"]
    binaries = {name: shutil.which(name) for name in browser_names}
    binary_candidates = []
    for prefix in prefixes:
        for name in browser_names:
            candidate = Path(prefix) / name
            if candidate.exists() and str(candidate) not in binary_candidates:
                binary_candidates.append(str(candidate))

    unix_sockets = []
    unix_path = Path("/proc/net/unix")
    if unix_path.exists():
        try:
            for line in unix_path.read_text(errors="replace").splitlines():
                if "webview_devtools_remote" in line or "chrome_devtools_remote" in line:
                    unix_sockets.append(line[-180:])
        except OSError:
            pass

    report = {
        "probe_version": 1,
        "device": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
            "prefix": sys.prefix,
            "is_termux": "com.termux" in os.environ.get("PREFIX", ""),
            "termux_prefix": os.environ.get("PREFIX"),
            "android_sdk": command_output(["getprop", "ro.build.version.sdk"]),
            "android_abi": command_output(["getprop", "ro.product.cpu.abi"]),
            "termux_pkg": command_output(["pkg", "--version"]),
        },
        "python_modules": {
            "playwright": importlib.util.find_spec("playwright") is not None,
            "greenlet": importlib.util.find_spec("greenlet") is not None,
            "aiohttp": importlib.util.find_spec("aiohttp") is not None,
        },
        "browser_binaries": binaries,
        "browser_binary_candidates": binary_candidates,
        "android_tools": {
            "am": shutil.which("am"),
            "pm": shutil.which("pm"),
            "adb": shutil.which("adb"),
        },
        "devtools_loopback": [probe_http(port) for port in (9222, 9223, 9224)],
        "webview_devtools_sockets": unix_sockets[:20],
        "notes": [
            "No packages were installed and no browser was launched.",
            "A reachable DevTools endpoint is not sufficient until a real page can be controlled.",
            "No cookies, page content, account data, or profile files are read.",
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
