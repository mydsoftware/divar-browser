#!/usr/bin/env python3
"""Read-only loopback endpoint for the Android WebView feasibility probe."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        body = json.dumps({"ok": True, "service": "myd-android-probe", "read_only": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print("[probe-api]", fmt % args)

if __name__ == "__main__":
    server = HTTPServer(("127.0.0.1", 8765), Handler)
    print("MYD Android probe API: http://127.0.0.1:8765/health")
    print("Loopback only. Press Ctrl+C to stop.")
    server.serve_forever()
