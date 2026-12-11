#!/usr/bin/env python3
"""Tiny HTTP server exposing the GLaDOS memory file to the HAOS VM.

The VM's glados_memory integration polls GET /memory.md from here
(reachable at 10.0.2.2:20209 via QEMU SLIRP -> host loopback) and calls
the write endpoints below for the dashboard's memory editor.

Endpoints:
  GET  /memory.md          the memory file (markdown)
  GET  /entries            JSON list of {"index", "category", "text"}
  POST /entries            {"action": "add", "category"?, "text"}
                           {"action": "remove", "index"}
                           {"action": "update", "index", "category"?, "text"}
Writes go through memorylib so the file format stays identical.
"""
import http.server
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memorylib  # noqa: E402

MEMORY_FILE = memorylib.MEMORY_FILE
PORT = 20209
MAX_TEXT_LEN = 500


class Handler(http.server.BaseHTTPRequestHandler):
    # --- helpers ---------------------------------------------------------------
    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 64 * 1024:
            raise ValueError("bad content length")
        return json.loads(self.rfile.read(length))

    # --- routes ----------------------------------------------------------------
    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/memory.md", "/"):
            try:
                with open(MEMORY_FILE, "rb") as f:
                    body = f.read()
            except OSError:
                self.send_error(500, "memory file unreadable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif path == "/entries":
            entries = memorylib.load_entries(MEMORY_FILE)
            self._send_json(
                [{"index": i, **e} for i, e in enumerate(entries)]
            )
        else:
            self.send_error(404)

    def do_POST(self):  # noqa: N802
        if self.path.split("?")[0] != "/entries":
            self.send_error(404)
            return
        try:
            data = self._read_json()
        except (ValueError, json.JSONDecodeError):
            self._send_json({"error": "invalid JSON body"}, 400)
            return

        action = data.get("action")
        text = str(data.get("text") or "").strip()
        category = str(data.get("category") or "note").strip() or "note"
        entries = memorylib.load_entries(MEMORY_FILE)

        if action == "add":
            if not text:
                self._send_json({"error": "text required"}, 400)
                return
            if len(text) > MAX_TEXT_LEN:
                text = text[:MAX_TEXT_LEN]
            if any(e["text"] == text for e in entries):
                self._send_json({"error": "entry already exists"}, 409)
                return
            if len(entries) >= memorylib.MAX_ENTRIES:
                self._send_json({"error": "memory is full"}, 409)
                return
            entries.append({"category": category, "text": text})
        elif action in ("remove", "update"):
            try:
                index = int(data.get("index"))
            except (TypeError, ValueError):
                self._send_json({"error": "index required"}, 400)
                return
            if not 0 <= index < len(entries):
                self._send_json({"error": "index out of range"}, 400)
                return
            if action == "remove":
                entries.pop(index)
            else:
                if not text:
                    self._send_json({"error": "text required"}, 400)
                    return
                if len(text) > MAX_TEXT_LEN:
                    text = text[:MAX_TEXT_LEN]
                if any(
                    i != index and e["text"] == text for i, e in enumerate(entries)
                ):
                    self._send_json({"error": "entry already exists"}, 409)
                    return
                new_category = data.get("category")
                if new_category is None:
                    new_category = entries[index].get("category", "note")
                entries[index] = {
                    "category": str(new_category).strip() or "note",
                    "text": text,
                }
        else:
            self._send_json({"error": "unknown action"}, 400)
            return

        memorylib.save_entries(entries, MEMORY_FILE)
        self._send_json({"ok": True, "entries": [
            {"index": i, **e} for i, e in enumerate(entries)
        ]})

    def log_message(self, fmt, *args):  # keep the log quiet
        pass


if __name__ == "__main__":
    # Bind 0.0.0.0 so the HAOS VM can reach it via QEMU SLIRP (10.0.2.2).
    # The payload is only the assistant's memory notes; nothing sensitive.
    http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()