#!/usr/bin/env python3
"""Shared memory-store helpers for the GLaDOS voice stack.

The memory is a plain markdown file (default:
``/Users/codeneko/homeassistant/voice/memory.md``) that is:

  * read by the ``glados_memory`` HA custom integration, which exposes the
    bullet lines as ``sensor.glados_memory``; the litellm conversation
    agent's prompt template renders that sensor into every system prompt.
  * written by the always-listening client after each exchange (the LLM
    extracts durable facts/preferences from the transcript) and by hand.

Format: the file has a free-form header; everything below it that matches
``- [category] text`` is an entry. Manual modification = edit the file or
use ``memory.py``.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import urllib.request
from pathlib import Path

MEMORY_FILE = Path("/Users/codeneko/homeassistant/voice/memory.md")
LMSTUDIO_URL = "http://localhost:1234/v1/chat/completions"
LMSTUDIO_MODEL = "qwen/qwen3.5-4b"

ENTRY_RE = re.compile(r"^- \[([^\]]+)\]\s+(.+?)\s*$")
MAX_ENTRIES = 60

LEARN_SYSTEM_PROMPT = """\
You are the long-term memory manager for a home voice assistant.

From the conversation exchange and the current memory, decide what durable
information is worth remembering: user preferences, routines, facts about
the user or their home/devices, corrections, or behavioral rules.

Ignore one-off device commands, transient requests, and small talk.

Reply with JSON only, no markdown fences:
{"add": ["short fact"], "remove": ["exact existing entry text"], "update": [{"old": "exact existing entry text", "new": "replacement text"}]}

Rules:
- Each entry is one short sentence, written as a fact or directive about the user.
- Never duplicate or paraphrase an existing entry; only touch it via update/remove.
- Maximum 3 adds per exchange.
- If nothing is worth remembering, return empty lists for all keys.
"""


def load_entries(path: Path = MEMORY_FILE) -> list[dict]:
    """Parse bullet entries from the memory file."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    entries = []
    for line in text.splitlines():
        m = ENTRY_RE.match(line.strip())
        if m:
            entries.append({"category": m.group(1), "text": m.group(2)})
    return entries


def render_bullets(entries: list[dict]) -> str:
    if not entries:
        return "(nothing yet)"
    return "\n".join(f"- [{e['category']}] {e['text']}" for e in entries)


def save_entries(entries: list[dict], path: Path = MEMORY_FILE) -> None:
    """Atomically rewrite the file, preserving the header above the bullets."""
    path.parent.mkdir(parents=True, exist_ok=True)
    header = ""
    if path.exists():
        old = path.read_text(encoding="utf-8")
        # Keep everything before the first bullet line as the header.
        lines = old.splitlines()
        keep = []
        for line in lines:
            if ENTRY_RE.match(line.strip()):
                break
            keep.append(line)
        # Drop trailing blank lines from the header; we re-add two.
        while keep and not keep[-1].strip():
            keep.pop()
        header = "\n".join(keep)
    body = render_bullets(entries)
    new_text = header + "\n\n" + body + "\n" if entries else header + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".memory-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new_text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def apply_patch(entries: list[dict], patch: dict) -> tuple[list[dict], list[str]]:
    """Apply an LLM-produced patch; return (new_entries, log_lines)."""
    entries = [dict(e) for e in entries]
    log: list[str] = []

    def _find(text: str) -> int | None:
        text = text.strip()
        for i, e in enumerate(entries):
            if e["text"].strip() == text:
                return i
        for i, e in enumerate(entries):
            if text and text in e["text"]:
                return i
        return None

    for upd in patch.get("update") or []:
        if not isinstance(upd, dict):
            continue
        old, new = upd.get("old"), upd.get("new")
        if not old or not new:
            continue
        i = _find(old)
        if i is not None:
            entries[i]["text"] = str(new).strip()
            log.append(f"updated entry {i}: {new}")

    for rem in patch.get("remove") or []:
        i = _find(str(rem))
        if i is not None:
            removed = entries.pop(i)
            log.append(f"removed entry: {removed['text']}")

    for add in patch.get("add") or []:
        add = str(add).strip()
        if not add or any(e["text"] == add for e in entries):
            continue
        if len(entries) >= MAX_ENTRIES:
            log.append("memory full; skipped add: " + add)
            continue
        entries.append({"category": "note", "text": add})
        log.append(f"added entry: {add}")

    return entries, log


def _call_lmstudio(system: str, user: str, timeout: float = 60.0) -> str:
    payload = json.dumps(
        {
            "model": LMSTUDIO_MODEL,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.0,
            "max_tokens": 512,
        }
    ).encode()
    req = urllib.request.Request(
        LMSTUDIO_URL,
        data=payload,
        headers={"Content-Type": "application/json", "Authorization": "Bearer lm-studio"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return data["choices"][0]["message"]["content"]


def _extract_json(text: str) -> dict:
    text = text.strip()
    # Strip markdown fences if the model ignored instructions.
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"no JSON object in LLM response: {text[:200]!r}")
    return json.loads(text[start : end + 1])


def learn_from_exchange(
    user_text: str,
    assistant_text: str,
    path: Path = MEMORY_FILE,
    lmstudio_url: str | None = None,
) -> list[str]:
    """Ask the LLM what (if anything) to remember from one exchange.

    Returns log lines describing changes (empty list = no changes).
    Synchronous; call from a worker thread.
    """
    global LMSTUDIO_URL
    if lmstudio_url:
        LMSTUDIO_URL = lmstudio_url
    entries = load_entries(path)
    user_prompt = (
        "CURRENT MEMORY:\n"
        + render_bullets(entries)
        + "\n\nEXCHANGE:\nUser: "
        + user_text
        + "\nAssistant: "
        + assistant_text
    )
    raw = _call_lmstudio(LEARN_SYSTEM_PROMPT, user_prompt)
    patch = _extract_json(raw)
    entries, log = apply_patch(entries, patch)
    if log:
        save_entries(entries, path)
    return log