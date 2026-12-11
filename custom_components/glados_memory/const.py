"""Constants for the GLaDOS memory integration (VM edition)."""

DOMAIN = "glados_memory"

# The memory file lives on the Mac host; this integration runs inside the
# HAOS VM and fetches it over HTTP (QEMU SLIRP: 10.0.2.2 -> host loopback).
MEMORY_URL = "http://10.0.2.2:20209/memory.md"
ENTRIES_URL = "http://10.0.2.2:20209/entries"
FETCH_TIMEOUT_S = 5

# Services exposed by the integration (memory editor on the dashboard).
SERVICE_ADD = "add_entry"
SERVICE_REMOVE = "remove_entry"
SERVICE_UPDATE = "update_entry"
SERVICE_REFRESH = "refresh"

# Unique id of the auto-created config entry.
AUTO_SETUP_UNIQUE_ID = "glados-memory"

# Marker used to detect (and avoid double-appending) the memory section in
# the litellm conversation agent's prompt.
MEMORY_MARKER = "\n\n<!-- glados-memory -->\n"

# Rendered into the agent's system prompt on every conversation turn.
MEMORY_TEMPLATE = """## Memory

The following is what you remember about your user. It is updated
automatically from your conversations and can also be edited by hand.
Use it to personalize answers and proactively apply known preferences.
If it is empty, you do not have any long-term memory yet.

{{ states('sensor.glados_memory') }}
"""