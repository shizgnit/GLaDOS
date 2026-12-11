#!/usr/bin/env python3
"""Tiny HTTP server exposing the GLaDOS memory file to the HAOS VM.

The VM's glados_memory integration polls GET /memory.md from here
(reachable at 10.0.2.2:20209 via QEMU SLIRP -> host loopback).
Only the memory file is served; nothing else on the host is exposed.
"""
import http.server
import os

MEMORY_FILE = os.path.expanduser("~/homeassistant/voice/memory.md")
PORT = 20209


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path.split("?")[0] not in ("/memory.md", "/"):
            self.send_error(404)
            return
        try:
            with open(MEMORY_FILE, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            self.send_error(500, "memory file unreadable")

    def log_message(self, fmt, *args):  # keep the log quiet
        pass


if __name__ == "__main__":
    # Bind 0.0.0.0 so the HAOS VM can reach it via QEMU SLIRP (10.0.2.2).
    # The payload is only the assistant's memory notes; nothing sensitive.
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()