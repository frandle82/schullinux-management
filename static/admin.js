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
    head: ["Name", "Host", "MAC-Adresse", "Raum", "Status", "Agent", "Zertifikat"],
    rows: () => devices.map(d => ({ item: d, name: d.name, cells: [text(d.name), text(d.host), text(d.mac || "–"), text(d.room || "Ohne Raum"), stateOf(d)[1], agentText(d.id), agentCertCell(d.id)], mono: [1, 2] })),
    actions: d => agentsEnabled && $("#user-name").textContent.endsWith("administrator") ? [
      el("button", { type: "button", className: "quiet small", "aria-label": "Agent auf " + d.name + " registrieren", onclick: () => registerAgent(d) }, "Agent registrieren"),
      ...(agents.get(Number(d.id))?.state && agents.get(Number(d.id)).state !== "gesperrt" ? [el("button", { type: "button", className: "quiet small danger-text", "aria-label": "Agent auf " + d.name + " sperren", onclick: () => revokeAgent(d) }, "Agent sperren")] : [])
    ] : [],
    fields: item => [
      { name: "name", label: "Name", required: true, maxlength: 80 },
      { name: "host", label: "Hostname oder IP-Adresse", required: true, maxlength: 253, mono: true, hint: "Einsammeln und Verteilen von Dateien nutzen genau diese Adresse. Eine feste Adresse (DHCP-Reservierung) oder einen stabilen Namen eintragen; bekommt das Gerät eine neue Adresse, schlagen diese Übertragungen fehl, bis der Eintrag angepasst ist." },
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
// Zertifikatsstatus des Agenten (aus GET /api/agents): Zeichen und Text tragen den Zustand, die Farbe unterstützt nur.
const CERT_STATES = { ok: ["ok", "✓", "Gültig"], bald: ["warn", "▲", "Läuft bald ab"], abgelaufen: ["bad", "✕", "Abgelaufen"], ausstehend: ["info", "…", "Erneuerung ausstehend"], nicht_unterstuetzt: ["off", "–", "Nicht unterstützt"] };
function certDate(v) { const d = typeof v === "number" && v > 0 ? new Date(v > 1e11 ? v : v * 1000) : typeof v === "string" && v ? new Date(v) : null; return d && !isNaN(d) ? d.toLocaleDateString("de-DE") : null; }
function agentCertCell(id) {
  const agent = agents.get(Number(id)), c = agent && agent.certificate;
  if (!agent) return "–";
  if (!c || !c.state) return el("span", { className: "hint" }, "Keine Angabe");
  const [kind, mark, label] = CERT_STATES[c.state] || ["off", "?", text(c.state)], until = certDate(c.not_after), renewed = certDate(c.last_renewal);
  const cell = el("span", { className: "cert-cell" }, el("span", { className: "chip " + kind }, el("span", { "aria-hidden": "true" }, mark + " "), label));
  if (c.state === "nicht_unterstuetzt") cell.append(el("small", { className: "hint" }, "Erneuerung braucht Agent 0.8.0 oder neuer."));
  if (until) cell.append(el("small", { className: "hint" }, "Gültig bis " + until));
  if (renewed) cell.append(el("small", { className: "hint" }, "Zuletzt erneuert " + renewed));
  if (c.error) cell.append(el("small", { className: "cert-error" }, "Fehler: " + text(c.error)));
  else if (c.warn && typeof c.warn === "string") cell.append(el("small", { className: "hint" }, text(c.warn)));
  return cell;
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
// ---------- Steuerung: Betriebsart und Programmkatalog (nur Administratoren; PUT prüft die Rolle zusätzlich) ----------
const MODES = [
  ["agent-first", "Agent zuerst (Standard)", "Aufträge gehen an den Agenten auf dem Gerät. Ist kein Agent verbunden oder fehlt ihm die Fähigkeit, nutzt das Dashboard vor dem Anlegen des Auftrags Veyon."],
  ["agent-only", "Nur Agent", "Es werden nur Geräte mit verbundenem Agenten gesteuert. Ohne Agent meldet das Dashboard „Agent nicht verfügbar“, Veyon wird nicht benutzt."],
  ["legacy", "Nur Veyon (wie vor 0.12)", "Alle Aktionen laufen über Veyon, es werden keine Agent-Aufträge angelegt."]
];
let controlState = "idle", catalogDraft = [];
async function loadControlSettings() {
  controlState = "loading"; renderControlSettings();
  try {
    const [, catalog] = await Promise.all([loadControlMode(), loadAppCatalog()]);
    catalogDraft = catalog.map(a => ({ id: a.id, name: a.name, enabled: !!a.enabled })); controlState = "ready";
  } catch (e) { controlState = "error:" + e.message; }
  renderControlSettings();
}
function resetControlSettings() { controlState = "idle"; catalogDraft = []; $("#mode-box").replaceChildren(); $("#catalog-box").replaceChildren(); }
function renderControlSettings() {
  const modeBox = $("#mode-box"), catalogBox = $("#catalog-box");
  if (controlState === "loading") { stateLine(modeBox, "loading", "Betriebsart wird geladen …"); return stateLine(catalogBox, "loading", "Programmkatalog wird geladen …"); }
  if (controlState.startsWith("error:")) { stateLine(modeBox, "error", controlState.slice(6)); return stateLine(catalogBox, "error", controlState.slice(6)); }
  if (controlState !== "ready") return;
  const radios = MODES.map(([value, label, help], i) => el("label", { className: "choice" },
    el("input", { type: "radio", name: "control-mode", value, checked: value === controlMode, "aria-describedby": "mode-help-" + i }),
    el("span", {}, el("strong", {}, label), el("span", { id: "mode-help-" + i, className: "choice-help" }, help))));
  const result = el("output", { id: "mode-result", role: "status", className: "save-result" });
  const form = el("form", { id: "mode-form" }, el("fieldset", { className: "choices" }, el("legend", {}, "Betriebsart wählen"), ...radios),
    controlAgent === false ? el("p", { className: "hint" }, "Der Agentendienst ist auf diesem Server nicht eingerichtet; Aktionen laufen deshalb über Veyon.") : "",
    el("div", { className: "form-row" }, el("button", { id: "mode-save" }, "Betriebsart speichern"), result));
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const choice = form.querySelector("input:checked"), save = $("#mode-save"); if (!choice) return;
    save.disabled = true; result.textContent = ""; result.className = "save-result";
    try { const r = await api("/api/control-mode", { method: "PUT", body: JSON.stringify({ mode: choice.value }) }); controlMode = r.mode; controlAgent = r.agent_enabled; result.textContent = "Gespeichert: " + MODES.find(m => m[0] === r.mode)[1] + "."; message("Betriebsart gespeichert"); }
    catch (err) { result.textContent = "Nicht gespeichert: " + err.message; result.className = "save-result error"; }
    finally { save.disabled = false; }
  });
  modeBox.replaceChildren(form);
  renderCatalog(catalogBox);
}
function renderCatalog(box) {
  if (!catalogDraft.length) return stateLine(box, "empty", "Der Server meldet keine Programme.");
  const rows = catalogDraft.map((a, i) => el("li", { className: "catalog-row" },
    el("label", { className: "check-row" }, el("input", { type: "checkbox", checked: a.enabled, "aria-label": "Programm " + a.id + " aktiv", onchange: ev => { catalogDraft[i].enabled = ev.target.checked; } }), " Aktiv"),
    el("label", { className: "catalog-name" }, "Name", el("input", { value: a.name, required: true, maxLength: 60, pattern: "[\\w äöüÄÖÜß.\\(\\)+\\/\\-]{1,60}", title: "Buchstaben, Ziffern, Leerzeichen und . ( ) + / -", autocomplete: "off", oninput: ev => { catalogDraft[i].name = ev.target.value; } })),
    el("code", { className: "catalog-id" }, a.id)));
  const result = el("output", { id: "catalog-result", role: "status", className: "save-result" });
  const form = el("form", { id: "catalog-form" }, el("ul", { className: "catalog" }, ...rows),
    el("div", { className: "form-row" }, el("button", { id: "catalog-save" }, "Katalog speichern"), result));
  form.addEventListener("submit", async e => {
    e.preventDefault(); const save = $("#catalog-save"); save.disabled = true; result.textContent = ""; result.className = "save-result";
    try {
      const r = await api("/api/app-catalog", { method: "PUT", body: JSON.stringify({ apps: catalogDraft.map(a => ({ id: a.id, name: a.name.trim(), enabled: a.enabled })) }) });
      appCatalog = r.apps; catalogDraft = r.apps.map(a => ({ id: a.id, name: a.name, enabled: !!a.enabled }));
      result.textContent = "Gespeichert: " + appCatalog.filter(a => a.enabled).length + " von " + appCatalog.length + " Programmen aktiv."; message("Programmkatalog gespeichert");
    } catch (err) { result.textContent = "Nicht gespeichert: " + err.message; result.className = "save-result error"; }
    finally { save.disabled = false; }
  });
  box.replaceChildren(form);
}
function showAdmin(view, fresh) {
  if (view === "steuerung") { if (fresh && !$("#dashboard-view").classList.contains("hidden")) loadControlSettings(); return; } // der 20-s-Takt darf Eingaben nicht überschreiben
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
    if (f.hint) { const note = el("p", { className: "hint", id: "admin-hint-" + f.name }, f.hint); control.setAttribute("aria-describedby", note.id); holder.append(note); }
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
