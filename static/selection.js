"use strict";
// Die eine Geräteauswahl aller Ansichten: Leiste, Speichern auf dem Server und Agent-Status.
const SELECTION_VIEWS = ["dashboard", "files", "exam", "internet", "maintenance", "devices"];
const AGENT_LABELS = { verbunden: "Agent verbunden", getrennt: "Agent getrennt", gesperrt: "Agent gesperrt" };
let agents = new Map(), agentsEnabled = false, internetStates = new Map(), selectionSave = Promise.resolve();

function selectedActiveDevices() { return devices.filter(d => d.enabled && selectedIds.has(Number(d.id))); }
function selectionRooms(list) { return [...new Set(list.map(d => d.room || "Ohne Raum"))].join(", "); }
function selectionText() {
  const list = selectedActiveDevices();
  return list.length ? list.length + (list.length === 1 ? " Gerät" : " Geräte") + " ausgewählt · " + selectionRooms(list) : "Keine Geräte ausgewählt";
}
// Für Rückfragen: Die Auswahl kann Räume enthalten, die gerade nicht angezeigt werden.
function selectionTarget() { const list = selectedActiveDevices(); return list.length + " Gerät(en) (" + selectionRooms(list) + ")"; }

function renderSelection() {
  const list = selectedActiveDevices(), n = list.length;
  $("#selection-bar").classList.toggle("hidden", !SELECTION_VIEWS.includes(currentView));
  $("#selection-bar").classList.toggle("has-selection", n > 0);
  $("#selection-summary").textContent = selectionText();
  $("#selection-change").classList.toggle("hidden", currentView === "dashboard");
  $("#selection-clear").disabled = !selectedIds.size;
  $("#metric-selected").textContent = n;
  const count = n ? "Ausgewählt: " + n + (n === 1 ? " Gerät" : " Geräte") : "Noch keine Geräte ausgewählt.";
  $("#internet-recipients").textContent = $("#exam-recipients").textContent = count;
}
// Speicheraufträge laufen nacheinander und senden immer den neuesten Stand.
function saveSelection() {
  selectionSave = selectionSave.then(() => csrf && api("/api/device-selection", { method: "PUT", body: JSON.stringify({ device_ids: [...selectedIds] }) }))
    .catch(e => message("Auswahl nicht gespeichert: " + e.message, true));
}
function selectionChanged() {
  renderSelection(); saveSelection();
  if (currentView === "maintenance") renderMaint();
}
async function loadSelection() {
  try {
    const known = new Set(devices.map(d => Number(d.id)));
    selectedIds = new Set((await api("/api/device-selection")).device_ids.filter(id => known.has(id)));
  } catch (e) { message("Gespeicherte Auswahl nicht geladen: " + e.message, true); }
  render(); renderSelection();
}
async function loadAgents() {
  try {
    const [r, locks] = await Promise.all([api("/api/agents"), api("/api/internet-lock/status")]);
    const states = new Map(locks.states.map(x => [x.device_id, x]));
    const shown = m => JSON.stringify([...m.keys()].map(id => [id, internetText(id, m)]));
    const internetChanged = shown(states) !== shown(internetStates);
    internetStates = states;
    const next = new Map(r.agents.map(a => [a.device_id, a]));
    // Der Meldungsinhalt gehört zum Schlüssel, damit Sperr- und Sitzungsangaben der Karten nachgeführt werden.
    const key = m => JSON.stringify([...m].map(([id, a]) => [id, a.state, a.report?.screen_lock, a.report?.input_lock, a.report?.lock_interrupted, a.report?.graphical, a.report?.user, a.certificate && a.certificate.state, a.last_seen_at > 0 && Date.now() / 1000 - a.last_seen_at > 600]));
    const changed = internetChanged || agentsEnabled !== r.enabled || key(next) !== key(agents);
    const lost = [...next.values()].filter(a => isInterrupted(a) && !isInterrupted(agents.get(a.device_id)));
    agents = next; agentsEnabled = r.enabled;
    if (lost.length) message("Sperre unterbrochen: " + lost.map(a => text(devices.find(d => Number(d.id) === a.device_id)?.name || "Gerät " + a.device_id)).join(", ") + ". Bitte am Gerät nachsehen.", true);
    return changed;
  } catch (e) { return false; } // Der Agent-Status ist Zusatzinformation; Fehler der Sitzung meldet die Statusabfrage.
}
// Der Agent meldet, dass eine laufende Sperre aufgehoben wurde, ohne dass die Lehrkraft sie beendet hat.
function isInterrupted(a) { return !!a && a.state === "verbunden" && a.report?.lock_interrupted === true; }
function lockWarning(id) {
  if (!isInterrupted(agents.get(Number(id)))) return "";
  const p = document.createElement("p"); p.className = "notice lock-warning";
  p.textContent = "Sperre wurde unterbrochen. Bitte am Gerät nachsehen.";
  return p;
}
function agentText(id) {
  const agent = agents.get(Number(id));
  return agent ? AGENT_LABELS[agent.state] : "Kein Agent";
}
// Zuletzt gemeldeter Sperrzustand für die Gerätekarte; ohne Meldung wird nichts behauptet.
function internetText(id, states = internetStates) {
  const s = states.get(Number(id));
  if (!s) return "";
  if (s.pending) return s.locked ? "Internetsperre ausstehend" : "Internetfreigabe ausstehend";
  return s.blocked ? "Internet gesperrt" : "";
}
// Einheitliche Angaben je Gerätekarte; fehlende Meldungen stehen ausdrücklich als „unbekannt“ da.
function agentCapable(id, cap) { const a = agents.get(Number(id)); return !!a && a.state === "verbunden" && (a.capabilities || []).includes(cap); }
function internetFact(id) {
  const s = internetStates.get(Number(id));
  if (!s) return "unbekannt";
  return s.pending ? (s.locked ? "Sperre ausstehend" : "Freigabe ausstehend") : s.blocked ? "gesperrt" : "frei";
}
function controlFact(id) {
  const a = agents.get(Number(id));
  if (!a || a.state !== "verbunden") return "unbekannt";
  return (a.capabilities || []).includes("control") ? "freigegeben" : "deaktiviert";
}
// Die Meldung des Agenten (report) gilt nur, solange er verbunden ist; sonst wäre sie veraltet. Fehlende Felder bleiben „unbekannt“.
function reportOf(id) {
  const a = agents.get(Number(id));
  return a && a.state === "verbunden" && a.report ? a.report : null;
}
function lockFact(id) {
  const r = reportOf(id);
  if (!r) return "unbekannt";
  const on = [r.screen_lock === true && "Bildschirm", r.input_lock === true && "Eingaben"].filter(Boolean);
  if (on.length) return on.join(" und ") + " gesperrt";
  return r.screen_lock === false && r.input_lock === false ? "keine" : "unbekannt";
}
function sessionFact(id) {
  const r = reportOf(id);
  if (!r || typeof r.graphical !== "boolean") return "unbekannt";
  return r.graphical ? "grafische Sitzung vorhanden" : "keine";
}
function standText(id) {
  const shot = typeof previewCache !== "undefined" ? previewCache.get(Number(id)) : null;
  if (!shot) return "unbekannt";
  const s = Math.max(0, Math.round((Date.now() - shot.at) / 1000));
  return s < 90 ? "vor " + s + (s === 1 ? " Sekunde" : " Sekunden") : "vor " + Math.round(s / 60) + " Minuten";
}
// Benutzeranzeige nur aus der Meldung des Agenten (0.13.0). Zustände wie in docs/AGENT_MANAGEMENT.md.
function userFact(d) {
  if (!d.enabled) return "Deaktiviert";
  const a = agents.get(Number(d.id));
  if (!agentsEnabled || !a || a.state === "gesperrt") return "Nicht registriert";
  if (a.state !== "verbunden") return !a.last_seen_at || Date.now() / 1000 - a.last_seen_at > 600 ? "Offline" : "Status unbekannt";
  const r = a.report;
  if (!r || typeof r.graphical !== "boolean") return "Agent-Update erforderlich";
  return r.graphical && r.user ? r.user : "Niemand angemeldet";
}
function deviceFacts(d) {
  const dl = document.createElement("dl"); dl.className = "facts";
  const rows = [["Raum", d.room || "Ohne Raum"], ["IP", d.host], ["Benutzer", userFact(d)],
    ["Agent", agentsEnabled ? agentText(d.id) : "nicht eingerichtet"], ["Internet", internetFact(d.id)], ["Steuerung", controlFact(d.id)], ["Sperre", lockFact(d.id)], ["Sitzung", sessionFact(d.id)], ["Bildstand", standText(d.id)]];
  for (const [k, v] of rows) {
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = k; dd.textContent = text(v); if (k === "Bildstand") dd.dataset.stand = d.id; if (v === "unbekannt") dd.className = "unknown";
    dl.append(dt, dd);
  }
  return dl;
}
function refreshStand() { for (const el of document.querySelectorAll("dd[data-stand]")) el.textContent = standText(el.dataset.stand); }
setInterval(() => { if (!document.hidden) refreshStand(); }, 5000);
function resetSelection() { agents.clear(); internetStates.clear(); agentsEnabled = false; }

async function registerAgent(device) {
  try {
    const r = await api("/api/agents/tokens", { method: "POST", body: JSON.stringify({ device_id: Number(device.id) }) });
    $("#agent-title").textContent = "Agent registrieren: " + text(device.name);
    $("#agent-token").value = r.token;
    $("#agent-expires").textContent = "Gültig bis " + new Date(r.expires_at * 1000).toLocaleString("de-DE") + ", nur einmal verwendbar.";
    $("#agent-command").textContent = "sudo bash client/install-agent-client.sh " + location.origin + " tls.crt";
    $("#agent-dialog").showModal(); $("#agent-token").select();
  } catch (e) { message(e.message, true); }
}
async function revokeAgent(device) {
  if (!confirm("Zertifikat des Agenten auf „" + device.name + "“ sperren? Er muss danach neu registriert werden.")) return;
  try {
    await api("/api/agents/revoke", { method: "POST", body: JSON.stringify({ device_id: Number(device.id) }) });
    await loadAgents(); renderAdmin("devices"); message("Agent gesperrt");
  } catch (e) { message(e.message, true); }
}
$("#agent-close").addEventListener("click", () => $("#agent-dialog").close());
$("#agent-dialog").addEventListener("close", () => { $("#agent-token").value = ""; });
$("#selection-change").addEventListener("click", () => switchView("dashboard"));
$("#selection-clear").addEventListener("click", () => {
  selectedIds.clear(); render(); selectionChanged();
});
