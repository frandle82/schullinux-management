"use strict";
// Einschalten (Wake-on-LAN), angemeldete Benutzer, Protokoll (nur Administratoren) und eigenes Passwort.
let userInfo = new Map(), auditState = "idle", auditEntries = [], auditSeq = 0;
const auditLabels = {
  sperren: "Bildschirm sperren", entsperren: "Bildschirm entsperren", eingaben_sperren: "Eingaben sperren", eingaben_entsperren: "Eingaben freigeben",
  nachricht: "Nachricht", programm: "Programm starten", webseite: "Webseite öffnen", abmelden: "Benutzer abmelden", neustarten: "Neustart", herunterfahren: "Herunterfahren",
  agent_token: "Agent-Token erzeugt", agent_registriert: "Agent registriert", agent_sperren: "Agent gesperrt",
  einschalten: "Einschalten", screenshots: "Screenshots", dateiverteilung: "Dateien verteilen", dateien_einsammeln: "Dateien einsammeln",
  praesentation_start: "Präsentation starten", praesentation_beenden: "Präsentation beenden", pruefung_start: "Prüfung starten", pruefung_ende: "Prüfung beenden",
  internet_sperren: "Internet sperren", internet_freigeben: "Internet freigeben", internet_whitelist: "Internet-Freigaben geändert", internet_netze: "Schulnetze geändert", live_start: "Live-Ansicht begonnen", live_ende: "Live-Ansicht beendet",
  betriebsart: "Betriebsart geändert", programmkatalog: "Programmkatalog geändert", benutzerinfo: "Benutzerinfo (Agent)", eigenes_passwort: "Eigenes Passwort geändert", benutzer_abfrage: "Angemeldete Benutzer abgefragt"
};
function auditActionLabel(a) {
  if (auditLabels[a]) return auditLabels[a];
  const m = /^verwaltung_(rooms|devices|users)_(post|put|delete)$/.exec(a);
  if (m) return { rooms: "Raum", devices: "Gerät", users: "Benutzer" }[m[1]] + " " + { post: "angelegt", put: "geändert", delete: "gelöscht" }[m[2]];
  if (a.startsWith("wartung_")) return "Wartung: " + a.slice(8);
  return a;
}
function auditSummary(entry) {
  const x = entry.summary; if (!x) return "";
  return x.devices + " Gerät(e)" + (x.errors ? ", " + x.errors + " Fehler" : "");
}
function auditTargets(entry) { return entry.target_count ? entry.target_count + (entry.target_count === 1 ? " Ziel" : " Ziele") : ""; }
function renderAudit() {
  const box = $("#audit-table");
  if (auditState === "loading") return stateLine(box, "loading", "Protokoll wird geladen …");
  if (auditState.startsWith("error:")) return stateLine(box, "error", auditState.slice(6));
  if (!auditEntries.length) return stateLine(box, "empty", "Keine Protokolleinträge für diese Auswahl.");
  const head = el("tr", {}, ...["Zeitpunkt", "Benutzer", "Aktion", "Ziele", "Ergebnis"].map(h => el("th", { scope: "col" }, h)));
  const rows = auditEntries.map(x => el("tr", {},
    el("td", { className: "mono" }, new Date(x.at).toLocaleString("de-DE")), el("td", {}, text(x.username)),
    el("td", {}, auditActionLabel(x.action)), el("td", { className: "mono" }, auditTargets(x)), el("td", {}, auditSummary(x))));
  box.replaceChildren(el("table", { className: "grid-table" }, el("thead", {}, head), el("tbody", {}, ...rows)));
  $("#audit-count").textContent = auditEntries.length + " Einträge";
}
async function loadAudit() {
  const seq = ++auditSeq, query = new URLSearchParams({ limit: $("#audit-limit").value });
  const filter = $("#audit-filter").value.trim(); if (filter) query.set("action", filter);
  auditState = "loading"; renderAudit();
  try {
    const data = await api("/api/audit?" + query);
    if (seq !== auditSeq) return;
    auditEntries = data.entries; auditState = "ready";
  } catch (e) { if (seq !== auditSeq) return; auditEntries = []; auditState = "error:" + e.message; }
  renderAudit();
}
function showAudit(view, entering) { if (view === "audit" && entering) loadAudit(); }
function resetAudit() { auditSeq++; auditEntries = []; auditState = "idle"; userInfo.clear(); $("#audit-table").replaceChildren(); $("#audit-count").textContent = ""; }

async function wakeSelected() {
  const ids = selected();
  if (!ids.length) return message("Bitte mindestens ein Gerät auswählen.", true);
  const button = $("#wake-selected"); button.disabled = true;
  try {
    const r = await api("/api/wake", { method: "POST", body: JSON.stringify({ device_ids: ids }) });
    const ok = r.results.filter(x => x.ok).length, bad = r.results.filter(x => !x.ok);
    message(ok + " Einschaltsignal(e) gesendet" + (bad.length ? ", " + bad.length + " ohne Signal: " + text(bad[0].error) : "") + ". Geräte brauchen einige Sekunden, bis sie online sind.", bad.length > 0 && !ok);
    setTimeout(loadStatus, 20000);
  } catch (e) { message(e.message, true); } finally { button.disabled = false; }
}
async function loadUserInfo() {
  const ids = selected();
  if (!ids.length) return message("Bitte mindestens ein Gerät auswählen.", true);
  const button = $("#user-info"); button.disabled = true; message("Angemeldete Benutzer werden abgefragt …");
  try {
    const r = await api("/api/devices/users", { method: "POST", body: JSON.stringify({ device_ids: ids }) });
    for (const x of r.results) userInfo.set(Number(x.id), x.ok ? (x.login ? (x.full_name ? x.full_name + " (" + x.login + ")" : x.login) : "Niemand angemeldet") : "Abfrage fehlgeschlagen");
    render();
    const bad = r.results.filter(x => !x.ok);
    message(r.results.length - bad.length + " Abfrage(n) erfolgreich" + (bad.length ? ", " + bad.length + " fehlgeschlagen: " + text(bad[0].error) : ""), bad.length > 0);
  } catch (e) { message(e.message, true); } finally { button.disabled = false; }
}

const passwordDialog = $("#password-dialog");
$("#change-password").addEventListener("click", () => { $("#password-form").reset(); $("#password-error").textContent = ""; passwordDialog.showModal(); $("#pw-current").focus(); });
$("#password-cancel").addEventListener("click", () => passwordDialog.close());
$("#password-form").addEventListener("submit", async e => {
  e.preventDefault(); const err = $("#password-error"), submit = $("#password-submit"); err.textContent = "";
  const current = $("#pw-current").value, next = $("#pw-new").value;
  if (next !== $("#pw-repeat").value) { err.textContent = "Die beiden neuen Passwörter stimmen nicht überein."; return; }
  submit.disabled = true;
  try {
    const r = await api("/api/me/password", { method: "POST", body: JSON.stringify({ current_password: current, new_password: next }) });
    csrf = r.csrf; passwordDialog.close(); message("Passwort geändert. Alle Sitzungen wurden erneuert, andere Anmeldungen dieses Kontos sind beendet.");
  } catch (x) { err.textContent = x.message; } finally { submit.disabled = false; $("#password-form").reset(); }
});
$("#wake-selected").addEventListener("click", wakeSelected);
$("#user-info").addEventListener("click", loadUserInfo);
$("#audit-reload").addEventListener("click", loadAudit);
$("#audit-limit").addEventListener("change", loadAudit);
$("#audit-filter").addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); loadAudit(); } });

// Gemeinsamer Verbindungsstatus der SSH-Kanäle (Wartung, Dateiübertragung). Dieselbe Prüfung und derselbe Hinweistext für alle Ansichten.
const connectionKinds = {
  maintenance: { name: "Die Wartung", file: "/etc/schullinux/maintenance.json" },
  transfer: { name: "Die Dateiübertragung", file: "/etc/schullinux/transfer.json" }
};
let connections = null;
function showConnectionNotice(box, kind, st) {
  const k = connectionKinds[kind], ok = !st || (st.configured && st.ready);
  box.classList.toggle("hidden", ok);
  if (ok) return box.replaceChildren();
  box.replaceChildren(...(st.configured
    ? [k.name + " ist eingerichtet, aber Schlüsseldatei oder known_hosts fehlt oder ist leer. Hostschlüssel der Clients prüfen und eintragen, siehe ", el("code", {}, "deployment/README.md"), "."]
    : [k.name + " ist auf dem Server nicht eingerichtet. Schlüssel und ", el("code", {}, k.file), " anlegen, siehe ", el("code", {}, "deployment/README.md"), "."]));
}
async function loadConnections() {
  try { connections = await api("/api/connections"); } catch (e) { connections = null; }
  showConnectionNotice($("#transfer-config"), "transfer", connections && connections.transfer);
}
function showConnections(view) { if (view === "files") loadConnections(); }
function resetConnections() { connections = null; $("#transfer-config").classList.add("hidden"); $("#transfer-config").replaceChildren(); }
