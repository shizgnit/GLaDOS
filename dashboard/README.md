# GLaDOS dashboard

Lovelace dashboard for the GLaDOS voice assistant, deployed to the HAOS VM.

- `glados_dashboard.yaml` — dashboard definition (YAML mode). Two views:
  - **Status**: voice pipeline entities + 24h logbook (prompt/action history)
  - **Memory**: the custom memory card
- `glados-memory-card.js` — no-build LitElement card for viewing/adding/
  editing/removing memory entries. Served from `/config/www/` (URL
  `/local/glados-memory-card.js`).

## Installation (VM)

1. Copy `glados_dashboard.yaml` to the HA config dir.
2. Copy `glados-memory-card.js` to `<config>/www/`.
3. Append this to `configuration.yaml`:

   ```yaml
   lovelace:
     resource_mode: yaml
     resources:
       - type: module
         url: /local/glados-memory-card.js
     dashboards:
       glados-dashboard:
         title: GLaDOS
         icon: mdi:robot
         require_admin: false
         show_in_sidebar: true
         mode: yaml
         filename: glados_dashboard.yaml
   ```

4. Restart Home Assistant. The dashboard appears in the sidebar as
   **GLaDOS** at `/glados-dashboard`.

## Notes

- HA requires YAML dashboard URL path slugs to contain a hyphen
  (`glados-dashboard`); the title can still be "GLaDOS".
- The card uses the `glados_memory` integration services
  (`add_entry`, `update_entry`, `remove_entry`, `refresh`) and the
  `entries` attribute of `sensor.glados_memory`.
- Keep these files LF-terminated; CRLF breaks YAML parsing on the VM.