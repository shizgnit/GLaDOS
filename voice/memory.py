#!/usr/bin/env python3
"""Manage the GLaDOS assistant's long-term memory.

The memory lives in a plain markdown file (default:
/Users/codeneko/homeassistant/voice/memory.md). You can edit that file by
hand in any editor, or use this CLI:

  memory.py list                     show numbered entries
  memory.py show                     show the raw file
  memory.py add "text" [-c CATEGORY] append an entry (default category: note)
  memory.py remove N|SUBSTRING       remove entry by number or text match
  memory.py path                     print the memory file path

Changes reach the assistant within a few seconds (the glados_memory sensor
polls the file and the conversation prompt renders it live).
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import memorylib  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="show numbered entries")
    sub.add_parser("show", help="show the raw memory file")
    p_add = sub.add_parser("add", help="append an entry")
    p_add.add_argument("text")
    p_add.add_argument("-c", "--category", default="note")
    p_rm = sub.add_parser("remove", help="remove by number or substring")
    p_rm.add_argument("target")
    sub.add_parser("path", help="print the memory file path")

    args = parser.parse_args()
    path = memorylib.MEMORY_FILE

    if args.cmd == "path":
        print(path)
        return

    entries = memorylib.load_entries(path)

    if args.cmd == "list":
        if not entries:
            print("(memory is empty)")
            return
        for i, e in enumerate(entries):
            print(f"{i + 1}. [{e['category']}] {e['text']}")
        return

    if args.cmd == "show":
        print(path.read_text() if path.exists() else "(file does not exist)")
        return

    if args.cmd == "add":
        entries.append({"category": args.category, "text": args.text.strip()})
        memorylib.save_entries(entries, path)
        print(f"added: [{args.category}] {args.text.strip()}")
        return

    if args.cmd == "remove":
        target = args.target.strip()
        idx = None
        if target.isdigit():
            n = int(target)
            if 1 <= n <= len(entries):
                idx = n - 1
        if idx is None:
            idx = next(
                (i for i, e in enumerate(entries) if target.lower() in e["text"].lower()),
                None,
            )
        if idx is None:
            raise SystemExit(f"no entry matches {target!r}")
        removed = entries.pop(idx)
        memorylib.save_entries(entries, path)
        print(f"removed: [{removed['category']}] {removed['text']}")
        return


if __name__ == "__main__":
    main()