/**
 * GLaDOS Memory card for Home Assistant Lovelace (no-build ES module).
 *
 * Shows the assistant's long-term memory with add / edit / remove controls,
 * backed by the `glados_memory` integration services and the
 * sensor.glados_memory `entries` attribute.
 *
 * Served from /local/glados-memory-card.js and loaded via a Lovelace
 * resource (type: module).
 */
import { LitElement, html, css } from "lit";

if (!customElements.get("glados-memory-card")) {
  class GladosMemoryCard extends LitElement {
    static properties = {
      _hass: { state: false },
      _entries: { state: true },
      _newText: { state: true },
      _newCategory: { state: true },
      _editing: { state: true },
      _editText: { state: true },
      _editCategory: { state: true },
      _busy: { state: true },
      _error: { state: true },
    };

    static styles = css`
      ha-card {
        --card-background-color: var(--ha-card-background, var(--card-background-color));
      }
      .content {
        padding: 16px;
      }
      .error {
        color: var(--error-color, #db4437);
        margin-bottom: 8px;
        font-size: 0.9em;
      }
      .empty {
        opacity: 0.6;
        font-style: italic;
        padding: 8px 0;
      }
      .entry {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 6px 0;
        border-bottom: 1px solid var(--divider-color, rgba(0, 0, 0, 0.12));
      }
      .entry:last-of-type {
        border-bottom: none;
      }
      .cat {
        font-family: var(--code-font-family, monospace);
        font-size: 0.8em;
        background: var(--secondary-background-color, rgba(0, 0, 0, 0.05));
        border-radius: 4px;
        padding: 2px 6px;
        white-space: nowrap;
      }
      .txt {
        flex: 1;
        word-break: break-word;
      }
      .actions {
        display: flex;
        gap: 0;
      }
      .actions ha-icon-button {
        --mdc-icon-button-size: 36px;
        color: var(--secondary-text-color);
      }
      .edit-row,
      .add-row {
        display: flex;
        gap: 8px;
        align-items: center;
        margin-top: 12px;
      }
      input.cat-input {
        width: 90px;
        flex: none;
      }
      input.txt-input {
        flex: 1;
      }
      input {
        border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.2));
        border-radius: 4px;
        padding: 6px 8px;
        background: var(--card-background-color, #fff);
        color: var(--primary-text-color);
        font: inherit;
      }
      button {
        border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.2));
        border-radius: 4px;
        padding: 6px 14px;
        background: var(--primary-color, #03a9f4);
        color: var(--text-primary-color, #fff);
        font: inherit;
        cursor: pointer;
      }
      button.secondary {
        background: transparent;
        color: var(--primary-text-color);
      }
      button:disabled {
        opacity: 0.5;
        cursor: default;
      }
      ha-icon-button {
        cursor: pointer;
      }
    `;

    constructor() {
      super();
      this._hass = undefined;
      this._entries = [];
      this._newText = "";
      this._newCategory = "note";
      this._editing = null;
      this._editText = "";
      this._editCategory = "note";
      this._busy = false;
      this._error = "";
    }

    setConfig(config) {
      this._config = config || {};
    }

    set hass(hass) {
      this._hass = hass;
      const st = hass.states["sensor.glados_memory"];
      if (st) {
        const entries = st.attributes?.entries ?? [];
        if (JSON.stringify(entries) !== JSON.stringify(this._entries)) {
          this._entries = entries;
        }
      }
    }

    get cardSize() {
      return { rows: Math.max(2, Math.ceil(this._entries.length / 2) + 2) };
    }

    async _call(service, data) {
      if (!this._hass) return;
      this._busy = true;
      this._error = "";
      this.requestUpdate();
      try {
        await this._hass.callService("glados_memory", service, data);
      } catch (err) {
        this._error = err instanceof Error ? err.message : String(err);
      } finally {
        this._busy = false;
        this.requestUpdate();
      }
    }

    _add() {
      const text = (this._newText || "").trim();
      if (!text) return;
      this._call("add_entry", { text, category: this._newCategory || "note" });
      this._newText = "";
    }

    _startEdit(entry) {
      this._editing = entry.index;
      this._editText = entry.text;
      this._editCategory = entry.category;
    }

    _saveEdit() {
      if (this._editing === null) return;
      const text = (this._editText || "").trim();
      if (!text) return;
      this._call("update_entry", {
        index: this._editing,
        text,
        category: this._editCategory || "note",
      });
      this._editing = null;
    }

    _cancelEdit() {
      this._editing = null;
      this._editText = "";
    }

    _remove(index) {
      this._call("remove_entry", { index });
    }

    render() {
      if (!this._hass) {
        return html`<ha-card><div class="content">Loading…</div></ha-card>`;
      }
      return html`
        <ha-card header="GLaDOS Memory">
          <div class="content">
            ${this._error ? html`<div class="error">⚠ ${this._error}</div>` : ""}
            <div class="entries">
              ${this._entries.length === 0
                ? html`<div class="empty">No memories yet.</div>`
                : this._entries.map(
                    (e) => html`
                      <div class="entry">
                        ${this._editing === e.index
                          ? html`
                              <input
                                class="cat-input"
                                .value=${this._editCategory}
                                @input=${(ev) =>
                                  (this._editCategory = ev.target.value)}
                              />
                              <input
                                class="txt-input"
                                .value=${this._editText}
                                @input=${(ev) => (this._editText = ev.target.value)}
                                @keydown=${(ev) => {
                                  if (ev.key === "Enter") this._saveEdit();
                                  if (ev.key === "Escape") this._cancelEdit();
                                }}
                              />
                              <button ?disabled=${this._busy} @click=${() => this._saveEdit()}>
                                Save
                              </button>
                              <button class="secondary" @click=${() => this._cancelEdit()}>
                                Cancel
                              </button>
                            `
                          : html`
                              <span class="cat">[${e.category}]</span>
                              <span class="txt">${e.text}</span>
                              <span class="actions">
                                <ha-icon-button
                                  .label=${"Edit"}
                                  @click=${() => this._startEdit(e)}
                                  ><ha-icon icon="mdi:pencil"></ha-icon
                                ></ha-icon-button>
                                <ha-icon-button
                                  .label=${"Remove"}
                                  ?disabled=${this._busy}
                                  @click=${() => this._remove(e.index)}
                                  ><ha-icon icon="mdi:delete"></ha-icon
                                ></ha-icon-button>
                              </span>
                            `}
                      </div>
                    `
                  )}
            </div>
            <div class="add-row">
              <input
                class="cat-input"
                placeholder="category"
                .value=${this._newCategory}
                @input=${(ev) => (this._newCategory = ev.target.value)}
              />
              <input
                class="txt-input"
                placeholder="Add a memory…"
                .value=${this._newText}
                ?disabled=${this._busy}
                @input=${(ev) => (this._newText = ev.target.value)}
                @keydown=${(ev) => {
                  if (ev.key === "Enter") this._add();
                }}
              />
              <button ?disabled=${this._busy || !this._newText.trim()} @click=${() => this._add()}>
                Add
              </button>
            </div>
          </div>
        </ha-card>
      `;
    }
  }
  customElements.define("glados-memory-card", GladosMemoryCard);
}

window.customCards = window.customCards || [];
window.customCards.push({
  type: "glados-memory-card",
  name: "GLaDOS Memory",
  description: "View and edit the GLaDOS assistant's long-term memory.",
});