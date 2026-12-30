# Scene Webhooks — activate any scene from a plain URL

A single webhook automation turns any Home Assistant scene into a URL you can
hit from a browser, curl, a shortcut, or anything else on the network:

```
http://glados.aperture:8123/api/webhook/scene-c93a6a736efd5fd7?scene=<scene_id>
```

- `<scene_id>` is the entity-id suffix of the scene — the part after `scene.`
  (e.g. `lounge_lights_on` → `http://glados.aperture:8123/api/webhook/scene-c93a6a736efd5fd7?scene=lounge_lights_on`)
- Works for **every** scene, current and future — no per-scene automation needed.
- GET or POST, local network only (`local_only: true`). No token required;
  the webhook ID acts as the shared secret, so keep it out of public docs.

## How it works

The automation lives in the VM's `automations.yaml`
(`/mnt/data/supervisor/homeassistant/automations.yaml` inside the HAOS VM —
see [voice/README.md](../voice/README.md#topology-vm-vs-host) for why the
VM, not the host, is the live HA):

```yaml
- id: scene_webhook
  alias: Scene activation via webhook
  description: >-
    Activate any Home Assistant scene from a plain URL:
    http://glados.aperture:8123/api/webhook/scene-c93a6a736efd5fd7?scene=<scene_id>
    where <scene_id> is the entity id suffix (e.g. lounge_lights_on).
  mode: queued
  max: 10
  trigger:
    - trigger: webhook
      webhook_id: scene-c93a6a736efd5fd7
      allowed_methods:
        - GET
        - POST
      local_only: true
  action:
    - action: scene.turn_on
      target:
        entity_id: scene.{{ trigger.query.scene | default('') }}
```

The webhook trigger exposes URL query parameters as `trigger.query`, so one
automation templates the target entity from `?scene=`. `mode: queued` keeps
rapid hits from being dropped.

## Managing it without SSH (recommended)

HA 2026.11 exposes the YAML config files over an authenticated REST API —
this is the same API the UI uses, and it **writes `automations.yaml` inside
the VM and reloads automatically** (no restart, no console):

```bash
# Create or update (POST validates first; bad config is rejected, not saved)
curl -X POST http://glados.aperture:8123/api/config/automation/config/scene_webhook \
  -H "Authorization: Bearer $HA_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"id": "scene_webhook", "alias": "Scene activation via webhook", ...}'

# Read it back
curl http://glados.aperture:8123/api/config/automation/config/scene_webhook \
  -H "Authorization: Bearer $HA_TOKEN"

# Delete
curl -X DELETE http://glados.aperture:8123/api/config/automation/config/scene_webhook \
  -H "Authorization: Bearer $HA_TOKEN"
```

Notes:

- The path segment is the automation's `id` (`scene_webhook`), and the URL
  component is **singular** (`automation`, not `automations`).
- Send JSON, not YAML — a YAML body fails with `Invalid JSON specified`.
- Requires an admin long-lived access token (the `glados` token file on the
  host works).
- The automation is immediately visible as
  `automation.scene_activation_via_webhook` and can also be edited in the
  UI like any other automation.

## Editing it the long way (serial console)

If the REST API is unavailable, edit the file in the VM over the serial
console (see [voice/README.md](../voice/README.md#vm-serial-console)):

```bash
# from the Mac host (glados)
python3 tools/vmsh.py "cp /mnt/data/supervisor/homeassistant/automations.yaml /mnt/data/supervisor/homeassistant/automations.yaml.bak"
python3 tools/vmdeliver.py automations.yaml /mnt/data/supervisor/homeassistant/automations.yaml
```

…then reload via the API (`POST /api/services/automation/reload`) or wait
for the next HA restart.

## Verifying

```bash
# lights should change within ~10 s (Govee LAN latency)
curl "http://glados.aperture:8123/api/webhook/scene-c93a6a736efd5fd7?scene=lounge_lights_on"

# confirm the run in the automation's last_triggered / traces
curl -H "Authorization: Bearer $HA_TOKEN" \
  http://glados.aperture:8123/api/states/automation.scene_activation_via_webhook
```

Gotchas:

- The webhook always answers `200 OK`, even for a bad/unknown ID — check
  `last_triggered` or the trace to confirm it ran.
- Lights (Govee LAN) take a few seconds to reflect the scene; don't conclude
  failure from an immediate state check.
- A missing/unknown `?scene=` value makes the action fail with an entity
  error in the trace — harmless, nothing changes.