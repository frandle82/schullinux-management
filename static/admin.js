"use strict";
// Verwaltung von Geräten, Räumen und Benutzern (nur Administratoren; die API erzwingt die Rolle zusätzlich).
let users = [], usersState = "idle";
const roleLabel = { lehrkraft: "Lehrkraft", administrator: "Administrator" };
const kinds = {
  rooms: {
    noun: "Raum", endpoint: "/api/rooms",
    head: ["Name", "Geräte"],
    rows: () => rooms.map(r => ({ item: r, name: r.name, cells: [text(r.name), String(devices.filter(d => Number(d.room_id) === Number(r.id)).length)] })),
    fields: () => [{ name: "name", label: "Name", required: true, maxlength: 80 }],
    empty: "Noch keine Räume angelegt.",
    deleteHint: "Geräte dieses Raums bleiben erhalten und stehen danach ohne Raum da."
  },
  devices: {
    noun: "Gerät", endpoint: "/api/devices",
    head: ["Name", "Host", "MAC-Adresse", "Raum", "Status", "Agent"],
    rows: () => devices.map(d => ({ item: d, name: d.name, cells: [text(d.name), text(d.host), text(d.mac || "–"), text(d.room || "Ohne Raum"), stateOf(d)[1], agentText(d.id)], mono: [1, 2] })),
    actions: d => agentsEnabled && $("#user-name").textContent.endsWith("administrator") ? [
      el("button", { type: "button", className: "quiet small", "aria-label": "Agent auf " + d.name + " registrieren", onclick: () => registerAgent(d) }, "Agent registrieren"),
      ...(agents.get(Number(d.id))?.state && agents.get(Number(d.id)).state !== "gesperrt" ? [el("button", { type: "button", className: "quiet small danger-text", "aria-label": "Agent auf " + d.name + " sperren", onclick: () => revokeAgent(d) }, "Agent sperren")] : [])
    ] : [],
    fields: item => [
      { name: "name", label: "Name", required: true, maxlength: 80 },
      { name: "host", label: "Hostname oder IP-Adresse", required: true, maxlength: 253, mono: true },
      { name: "room_id", label: "Raum", type: "select", options: [["", "Ohne Raum"], ...rooms.map(r => [String(r.id), text(r.name)])] },
      { name: "mac", label: "MAC-Adresse für „Einschalten“ (optional, 00:11:22:33:44:55)", maxlength: 17, mono: true },
      ...(item ? [{ name: "enabled", label: "Gerät aktiv (Steuerung und Dateiübertragung erlaubt)", type: "checkbox" }] : [])
    ],
    empty: "Noch keine Geräte angelegt.",
    deleteHint: "Das Gerät wird nur aus der Verwaltung entfernt."
  },
  users: {
    noun: "Benutzer", endpoint: "/api/users",
    head: ["Benutzername", "Rolle", "Angelegt"],
    rows: () => users.map(u => ({ item: u, name: u.username, cells: [text(u.username), roleLabel[u.role] || text(u.role), text(u.created_at).slice(0, 10)], mono: [2] })),
    fields: item => item
      ? [{ name: "role", label: "Rolle", type: "select", options: Object.entries(roleLabel) },
         { name: "password", label: "Neues Passwort (leer lassen, um es nicht zu ändern)", type: "password", minlength: 12, autocomplete: "new-password" }]
      : [{ name: "username", label: "Benutzername", required: true, maxlength: 80, autocomplete: "off" },
         { name: "role", label: "Rolle", type: "select", options: Object.entries(roleLabel) },
         { name: "password", label: "Passwort (mindestens 12 Zeichen)", type: "password", required: true, minlength: 12, autocomplete: "new-password" }],
    empty: "Keine Benutzer vorhanden.",
    deleteHint: "Offene Sitzungen des Benutzers werden beendet."
  }
};
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) key in node ? node[key] = value : node.setAttribute(key, value);
  node.append(...children); return node;
}
function stateLine(box, kind, message) { box.replaceChildren(el("p", { className: "state " + kind, role: kind === "error" ? "alert" : "status" }, message)); }
function renderAdmin(kind) {
  const box = $("#" + kind + "-table"), cfg = kinds[kind];
  if (kind === "users" && usersState === "loading") return stateLine(box, "loading", "Benutzer werden geladen …");
  if (kind === "users" && usersState.startsWith("error:")) return stateLine(box, "error", usersState.slice(6));
  const rows = cfg.rows();
  if (!rows.length) return stateLine(box, "empty", cfg.empty);
  const head = el("tr", {}, ...cfg.head.map(h => el("th", { scope: "col" }, h)), el("th", { scope: "col", className: "actions-col" }, "Aktionen"));
  const body = rows.map(row => el("tr", {}, ...row.cells.map((c, i) => el("td", { className: (row.mono || []).includes(i) ? "mono" : "" }, c)),
    el("td", { className: "actions-col" },
      ...(cfg.actions ? cfg.actions(row.item) : []),
      el("button", { type: "button", className: "quiet small", "aria-label": cfg.noun + " " + row.name + " bearbeiten", onclick: () => openForm(kind, row.item) }, "Bearbeiten"),
      el("button", { type: "button", className: "quiet small danger-text", "aria-label": cfg.noun + " " + row.name + " löschen", onclick: () => remove(kind, row) }, "Löschen"))));
  box.replaceChildren(el("table", { className: "grid-table" }, el("thead", {}, head), el("tbody", {}, ...body)));
}
async function loadUsers() {
  usersState = "loading"; renderAdmin("users");
  try { users = (await api("/api/users")).users; usersState = "idle"; } catch (e) { usersState = "error:" + e.message; }
  renderAdmin("users");
}
function showAdmin(view, fresh) {
  if (!kinds[view] || $("#dashboard-view").classList.contains("hidden")) return;
  if (view === "users" && fresh) return loadUsers();
  renderAdmin(view);
}
let dialogKind = null, dialogItem = null;
function openForm(kind, item) {
  const cfg = kinds[kind]; dialogKind = kind; dialogItem = item || null;
  $("#admin-title").textContent = cfg.noun + (item ? " bearbeiten" : " hinzufügen"); $("#admin-error").textContent = "";
  const holder = $("#admin-fields"); holder.replaceChildren();
  for (const f of cfg.fields(item)) {
    const value = item ? (f.name === "room_id" ? String(item.room_id ?? "") : f.name === "enabled" ? !!item.enabled : item[f.name]) : "";
    let control;
    if (f.type === "select") { control = el("select", { name: f.name }); f.options.forEach(([v, l]) => control.add(new Option(l, v))); if (value) control.value = value; }
    else if (f.type === "checkbox") { control = el("input", { type: "checkbox", name: f.name, checked: !!value }); }
    else { control = el("input", { type: f.type || "text", name: f.name, required: !!f.required, maxLength: f.maxlength || 200, value: f.type === "password" ? "" : (value ?? ""), autocomplete: f.autocomplete || "off", className: f.mono ? "mono" : "" }); if (f.minlength) control.minLength = f.minlength; }
    holder.append(el("label", { className: f.type === "checkbox" ? "check-row" : "" }, ...(f.type === "checkbox" ? [control, " " + f.label] : [f.label, control])));
  }
  $("#admin-dialog").showModal(); holder.querySelector("input:not([type=checkbox]),select")?.focus();
}
function collectForm() {
  const data = {};
  for (const f of kinds[dialogKind].fields(dialogItem)) {
    const c = $("#admin-fields [name=" + f.name + "]");
    if (f.type === "checkbox") data[f.name] = c.checked;
    else if (f.name === "room_id") data[f.name] = c.value ? Number(c.value) : null;
    else if (f.type === "password") { if (c.value) data[f.name] = c.value; }
    else data[f.name] = c.value.trim();
  }
  return data;
}
async function afterChange(kind) {
  if (kind === "users") await loadUsers(); else { await load(); renderAdmin(kind); }
}
$("#admin-form").addEventListener("submit", async e => {
  e.preventDefault(); const submit = $("#admin-submit"); submit.disabled = true; $("#admin-error").textContent = "";
  try {
    const cfg = kinds[dialogKind], url = cfg.endpoint + (dialogItem ? "/" + encodeURIComponent(dialogItem.id) : "");
    await api(url, { method: dialogItem ? "PUT" : "POST", body: JSON.stringify(collectForm()) });
    $("#admin-dialog").close(); await afterChange(dialogKind); message(cfg.noun + (dialogItem ? " gespeichert" : " angelegt"));
  } catch (err) { $("#admin-error").textContent = err.message; } finally { submit.disabled = false; }
});
$("#admin-cancel").addEventListener("click", () => $("#admin-dialog").close());
async function remove(kind, row) {
  const cfg = kinds[kind];
  if (!confirm(cfg.noun + " „" + row.name + "“ wirklich löschen?\n" + cfg.deleteHint)) return;
  try { await api(cfg.endpoint + "/" + encodeURIComponent(row.item.id), { method: "DELETE", body: "{}" }); await afterChange(kind); message(cfg.noun + " gelöscht"); }
  catch (e) { message(e.message, true); }
}
document.querySelectorAll("[data-new]").forEach(b => b.addEventListener("click", () => openForm(b.dataset.new, null)));
