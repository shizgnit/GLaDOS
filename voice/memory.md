# GLaDOS memory

Durable facts, preferences, and routines the assistant has learned.
One bullet per line: `- [category] text` (categories are free-form, e.g.
pref, fact, routine, rule). Only the bullet lines below are used — they are
exposed as `sensor.glados_memory` and injected into the assistant's system
prompt on every turn.

Edit by hand in any editor, or use:
  ~/homeassistant/voice/venv/bin/python ~/homeassistant/voice/memory.py list|add|remove

The assistant appends/edits entries automatically after conversations.
