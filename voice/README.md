# GLaDOS Voice — multi-source I/O + persistent memory

This directory holds the host-side scripts for the GLaDOS voice assistant,
plus the tooling used to deploy and debug the Home Assistant side (which runs
inside a HAOS QEMU VM — see [Topology](#topology-vm-vs-host)).

## Files

| File | Role |
|------|------|
| `always_listening.py` | Multi-source wake-word client. Captures the built-in (or headset) mic, streams to the HA Assist pipeline, plays TTS on the **paired** output device. |
| `memory.py` | CLI for the assistant's long-term memory: `list`, `add "<text>"`, `remove <n>`. |
| `memorylib.py` | Memory read/write + auto-learn helper (asks LM Studio to extract durable facts after a conversation). |
| `memory_server.py` | Tiny HTTP server (`:20209`) that serves `memory.md` to the HAOS VM. |
| `memory.md` | The memory itself — plain markdown, one bullet per line: `- [category] text`. Edit by hand or via `memory.py`. |
| `sources.json` | Optional overrides for the multi-source manager (ignored inputs, extra pairs). |
| `wake_word_satellite.py` | wyoming openWakeWord satellite with the custom "glados" model + whisper verify (runs on the host, `:10203`). |
| `run_train.py` | Helper used while training the custom wake-word model. |

## Multi-source input/output

`always_listening.py` runs one capture+playback pair **per audio device pair**,
in parallel:

- Devices are grouped by **base name** — e.g. *MacBook Pro Microphone* pairs
  with *MacBook Pro Speakers*; a *USB Headset Microphone* would pair with
  *USB Headset* output. Mic input always plays back on its paired output.
- New devices are picked up hot (rescan every `rescan_interval_s`, default 5 s);
  removed devices are torn down automatically.
- `sources.json` can ignore devices (`ignored_inputs`) or force extra pairs
  (`extra_pairs`).
- Single source: `--source mic`; a specific pair: `--source "<base name>"`;
  all pairs: `--source all`.

Run it (launchd `ha-always-listening` does this at login):

```sh
~/homeassistant/voice/venv/bin/python ~/homeassistant/voice/always_listening.py --source all
```

## Memory / context system

The assistant learns durable facts, preferences and routines and can use them
on every following turn:

```
memory.md (host) ──HTTP :20209──► sensor.glados_memory (HAOS VM, 30 s poll)
                                        │
                                        ▼
                       litellm conversation prompt ({{ states('sensor.glados_memory') }})
```

- **Manual:** edit `~/homeassistant/voice/memory.md` in any editor, or use
  `memory.py list|add|remove`.
- **Automatic:** `memorylib.py` extracts candidate facts after conversations
  (via LM Studio) and appends them as `- [category] text` bullets.
- The bullet lines are exposed verbatim as the state of
  `sensor.glados_memory` and injected into the assistant's system prompt by
  the `glados_memory` integration (see below).

## Topology: VM vs host

The **live** Home Assistant is HAOS **2026.11.3 running inside a QEMU VM**
(`launchd homeassistant.glados-vm`, owns host port 8123). The host also has a
dormant core HA install (2026.10.4, `launchd home-assistant`) that cannot bind
8123 — treat it as a spare.

- VM config dir (VM host): `/mnt/data/supervisor/homeassistant` = container
  `/config`. Custom components go in
  `/mnt/data/supervisor/homeassistant/custom_components/`.
- VM → host networking is QEMU SLIRP: `10.0.2.2` = the Mac. The wyoming
  entries point at `10.0.2.2:1020x`, litellm at `http://10.0.2.2:1234/v1`,
  and the memory sensor fetches `http://10.0.2.2:20209/memory.md`.
- `docker cp` into the `homeassistant` container silently fails on this VM;
  deliver files via `/mnt/data/supervisor/...` or
  `cat file | docker exec -i homeassistant python -`.

## `custom_components/glados_memory/` (deploy inside the VM)

Auto-creates its config entry on first start and patches the litellm
conversation subentry prompt with a memory section (marker
`<!-- glados-memory -->`). The sensor polls the memory server every 30 s and
stays on the last known value if the host is unreachable.

Deploy:

```sh
# from the Mac, over the VM serial console (tools/vmsh.py + tools/vmdeliver.py)
python3 tools/vmdeliver.py custom_components/glados_memory/sensor.py /tmp/sensor.py
# ... then move into /mnt/data/supervisor/homeassistant/custom_components/glados_memory/
# and: docker restart homeassistant
```

HA 2026.11 gotchas hit while building this integration:

- `ConfigFlow` subclasses must declare their domain:
  `class MyFlow(ConfigFlow, domain=DOMAIN)` or the handler is never registered
  (`UnknownHandler` on `flow.async_init`).
- Sensors must **not** call `async_write_ha_state()` inside `async_update()` —
  the initial update runs before an `entity_id` exists
  (`NoEntitySpecifiedError`).
- Per-entity `scan_interval` was removed; the sensor platform polls at its
  default (30 s).

## `tools/` — VM serial console

The VM exposes its serial console on `127.0.0.1:18804` (telnet, root, no
password). Lines longer than ~500 chars get truncated, so:

- `vmsh.py "<command>"` — run one command, marker-based completion detection.
- `vmdeliver.py <local> <remote>` — chunked base64 file delivery (250-char
  chunks), for files the console would mangle.

## `vm/` — VM runner + relay

- `run-vm.sh` — launches the HAOS QEMU VM (exit 0 if already running;
  launchd `KeepAlive` restarts it).
- `relay.py` — forwards `0.0.0.0:2020x → 127.0.0.1:1020x` so the VM can reach
  host wyoming services (currently unused — VM config points directly at
  `10.0.2.2` — but kept for flexibility).
- `agentx.py` — the original single-command serial console helper that
  `vmsh.py` evolved from.

## `launchd/` plists

| Plist | Label | Notes |
|-------|-------|-------|
| `homeassistant.glados-vm.plist` | `homeassistant.glados-vm` | QEMU HAOS VM, owns :8123 |
| `ha-always-listening.plist` | `ha-always-listening` | multi-source wake client |
| `homeassistant.glados-memory-server.plist` | `homeassistant.glados-memory-server` | serves memory.md on :20209 |
| `homeassistant.glados-voice-relay.plist` | `homeassistant.glados-voice-relay` | 2020x→1020x relay |
| `wyoming-omnivoice-tts.plist` | `wyoming-omnivoice-tts` | GLaDOS-clone TTS (:10205) |

After editing a plist: `launchctl bootout gui/$(id -u)/<label>` then
`launchctl bootstrap gui/$(id -u) <plist>` — `kickstart -k` does **not**
reload plist changes.

## Mac gotchas

- `/usr/bin/python3` and `/usr/bin/git` fail with *"You have not agreed to the
  Xcode license agreements"*. Use `~/homeassistant/voice/venv/bin/python` and
  `/Library/Developer/CommandLineTools/usr/bin/git` instead.
- launchd jobs must use the venv python, never `/usr/bin/python3`.