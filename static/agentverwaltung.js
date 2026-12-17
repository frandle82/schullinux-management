"use strict";
// Agent-Verwaltung und Registrierungen (nur Administratoren; die API erzwingt die Rolle zusätzlich). docs/AGENT_MANAGEMENT.md
let au = null, auState = "idle", auChosen = new Set(), auTimer = null, enrollments = [], enrollState = "idle", serverInfo = null;
const auStates = { current: "Aktuell", available: "Update verfügbar", scheduled: "Geplant", waiting: "Wartet", downloading: "Lädt herunter", verifying: "Prüft Signatur",
  backing_up: "Sichert", installing: "Installiert", restarting: "Startet neu", checking: "Prüft Funktion", success: "Erfolgreich", failed: "Fehlgeschlagen",
  rollback: "Setzt zurück", restored: "Zurückgesetzt", offline: "Offline (wartet)", revoked: "Gesperrt" };
const auRun = { pilot: "Pilotgerät läuft", pilot_ok: "Pilot erfolgreich, wartet auf Freigabe", running: "Läuft", stopped: "Angehalten", done: "Abgeschlossen", cancelled: "Abgebrochen" };
const auBusy = new Set(["downloading", "verifying", "backing_up", "installing", "restarting", "checking", "rollback"]);
const auTime = t => t ? new Date(t * 1000).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "–";
const auReasons = { exam: "Prüfung läuft", control: "Fernsteuerung läuft", live: "Präsentation oder Live-Ansicht läuft", transfer: "Dateiübertragung läuft", job: "Anderer Auftrag läuft", space: "Zu wenig Speicherplatz" };
function auBlocked(b) { return b ? "Zurückgestellt: " + (auReasons[b] || text(b)) : ""; }

function auRows() {
  const room = $("#au-room").value;
  return au.devices.filter(d => !room || d.room === room);
}
function auStateCell(d) {
  const j = d.job, label = auStates[d.state] || text(d.state), cell = el("span", {}, label);
  if (j && j.error) cell.append(el("br"), el("span", { className: "hint" }, text(j.error)));
  if (j && j.blocked) cell.append(el("br"), el("span", { className: "hint" }, auBlocked(j.blocked)));
  if (j && j.not_before && d.state === "scheduled") cell.append(el("br"), el("span", { className: "hint" }, "ab " + auTime(j.not_before)));
  cell.className = d.state === "failed" || d.state === "restored" ? "overdue" : auBusy.has(d.state) ? "maint-running" : "";
  return cell;
}
function renderAgentUpdates() {
  const box = $("#au-table");
  if (auState === "loading" && !au) return stateLine(box, "loading", "Agent-Daten werden geladen …");
  if (auState.startsWith("error:")) return stateLine(box, "error", auState.slice(6));
  if (!au) return;
  const s = au.summary;
  $("#au-metrics").replaceChildren(...[["Geräte", s.total], ["Aktuell", s.current], ["Veraltet", s.outdated], ["Offline", s.offline], ["Läuft", s.running], ["Fehlgeschlagen", s.failed]]
    .map(([k, v]) => el("article", {}, el("small", {}, k), el("strong", {}, String(v)))));
  const rooms_ = [...new Set(au.devices.map(d => d.room).filter(Boolean))].sort(), before = $("#au-room").value;
  $("#au-room").replaceChildren(new Option("Alle Räume", ""), ...rooms_.map(r => new Option(r, r))); $("#au-room").value = rooms_.includes(before) ? before : "";
  $("#au-version").textContent = au.available ? "Verfügbar: Agent " + au.available + " · Server " + au.server_version : "Es ist kein freigegebenes Agent-Paket vorhanden (Pakete prüfen und freigeben).";
  const pk = au.packages.map(p => el("tr", {}, el("td", { className: "mono" }, text(p.version)), el("td", {}, p.status === "approved" ? "freigegeben" : text(p.status)),
    el("td", { className: "mono" }, text(p.min_server) + " bis " + text(p.max_server)), el("td", { className: "mono" }, text(p.key_id)),
    el("td", { className: "actions-col" }, p.status === "approved" ? "" : el("button", { type: "button", className: "quiet small", onclick: () => auApprove(p.version) }, "Freigeben"))));
  $("#au-packages").replaceChildren(pk.length ? el("table", { className: "grid-table" }, el("thead", {}, el("tr", {}, ...["Version", "Status", "Serverversionen", "Signaturschlüssel", ""].map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...pk))
    : el("p", { className: "state empty" }, "Noch kein Paket eingelesen. „Pakete prüfen“ liest agent-packages/ auf dem Server."));
  const rows = auRows();
  if (!rows.length) { stateLine(box, "empty", au.devices.length ? "Keine Geräte in dieser Auswahl." : "Noch kein Gerät mit registriertem Agenten."); }
  else {
    const all = el("input", { type: "checkbox", "aria-label": "Alle angezeigten Geräte auswählen", onchange: e => { rows.forEach(d => e.target.checked ? auChosen.add(d.device_id) : auChosen.delete(d.device_id)); renderAgentUpdates(); } });
    all.checked = rows.every(d => auChosen.has(d.device_id));
    const head = el("tr", {}, el("th", { scope: "col" }, all), ...["Gerät", "Raum", "Agent", "Zustand", "Kompatibilität"].map(h => el("th", { scope: "col" }, h)));
    const body = rows.map(d => el("tr", { className: d.online ? "" : "muted" },
      el("td", {}, el("input", { type: "checkbox", "aria-label": text(d.name) + " auswählen", checked: auChosen.has(d.device_id), onchange: e => { e.target.checked ? auChosen.add(d.device_id) : auChosen.delete(d.device_id); auButtons(); } })),
      el("td", {}, text(d.name), el("br"), el("span", { className: "hint" }, d.online ? "online" : "offline")), el("td", {}, text(d.room || "Ohne Raum")),
      el("td", { className: "mono" }, text(d.installed || "?")), el("td", {}, auStateCell(d)),
      el("td", {}, d.compat === "ok" ? "kompatibel" : el("span", { className: "tag warn" }, text(d.compat)))));
    box.replaceChildren(el("div", { className: "table-wrap" }, el("table", { className: "grid-table" }, el("thead", {}, head), el("tbody", {}, ...body))));
  }
  const runs = au.runs.map(r => {
    const counts = Object.entries(r.counts || {}).map(([k, v]) => v + " " + (auStates[k] || k).toLowerCase()).join(", ");
    const waiting = ["pilot_ok", "stopped"].includes(r.state);
    return el("tr", {}, el("td", {}, auTime(r.created_at)), el("td", { className: "mono" }, text(r.version || "–")), el("td", {}, r.kind === "restore" ? "Wiederherstellung" : "Update"),
      el("td", {}, text(auRun[r.state] || r.state), el("br"), el("span", { className: "hint" }, [r.note, counts].filter(Boolean).join(" · "))),
      el("td", { className: "actions-col" }, ...(waiting ? [el("button", { type: "button", className: "quiet small", onclick: () => auRunAction("release", r.id) }, "Fortsetzen")] : []),
        ...(["pilot", "pilot_ok", "running", "stopped"].includes(r.state) ? [el("button", { type: "button", className: "quiet small danger-text", onclick: () => auRunAction("cancel", r.id) }, "Abbrechen")] : [])));
  });
  $("#au-runs").replaceChildren(runs.length ? el("table", { className: "grid-table" }, el("thead", {}, el("tr", {}, ...["Gestartet", "Version", "Art", "Stand", ""].map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...runs))
    : el("p", { className: "state empty" }, "Noch keine Verteilung gestartet."));
  auButtons();
}
function auButtons() {
  const n = [...auChosen].filter(id => au && au.devices.some(d => d.device_id === id)).length;
  $("#au-count").textContent = n + " ausgewählt";
  for (const b of document.querySelectorAll(".au-need-choice")) b.disabled = n === 0;
  $("#au-start-outdated").disabled = !au || !au.available || au.summary.outdated === 0;
  $("#au-restore").disabled = n === 0 || !au || !au.can_restore;
}
async function loadAgentUpdates(quiet) {
  if (!quiet) { auState = "loading"; renderAgentUpdates(); }
  try { au = await api("/api/agent-updates"); auState = "idle"; } catch (e) { auState = "error:" + e.message; }
  renderAgentUpdates(); auSchedule();
}
function auSchedule() {
  clearTimeout(auTimer);
  if (currentView === "agentverwaltung" && au && (au.summary.running || au.runs.some(r => ["running", "pilot", "pilot_ok"].includes(r.state)))) auTimer = setTimeout(() => loadAgentUpdates(true), 4000);
}
async function auPost(path, body, done) {
  try { const r = await api("/api/agent-updates/" + path, { method: "POST", body: JSON.stringify(body) }); message(done(r)); await loadAgentUpdates(true); }
  catch (e) { message(e.message, true); }
}
const auResult = r => (r.created ? r.created.length : 0) + " Gerät(e) vorgemerkt" + (r.skipped && r.skipped.length ? ", " + r.skipped.length + " übersprungen (" + r.skipped.map(s => text(s.reason || "")).filter(Boolean).slice(0, 2).join("; ") + ")" : "");
function auStart(body) {
  const when = $("#au-when").value, extra = { pilot: $("#au-pilot").checked, max_parallel: Number($("#au-parallel").value) || 4 };
  if (when) extra.not_before = Math.floor(new Date(when).getTime() / 1000);
  auPost("start", { ...body, ...extra }, auResult);
}
function auApprove(version) { if (confirm("Agent-Paket " + version + " für alle Geräte freigeben?")) auPost("approve", { version }, () => "Paket " + version + " freigegeben"); }
function auRunAction(kind, run) { auPost(kind, { run_id: run }, () => kind === "cancel" ? "Verteilung abgebrochen" : "Verteilung fortgesetzt"); }
$("#au-room").addEventListener("change", renderAgentUpdates);
$("#au-rescan").addEventListener("click", () => auPost("rescan", {}, () => "Pakete geprüft"));
$("#au-start-selected").addEventListener("click", () => auStart({ device_ids: [...auChosen] }));
$("#au-start-outdated").addEventListener("click", () => auStart({ all_outdated: true }));
$("#au-select-outdated").addEventListener("click", () => { au.devices.filter(d => d.state === "available").forEach(d => auChosen.add(d.device_id)); renderAgentUpdates(); });
$("#au-retry").addEventListener("click", () => auPost("retry", { device_ids: [...auChosen] }, r => (r.created || []).length + " Gerät(e) erneut vorgemerkt"));
$("#au-restore").addEventListener("click", () => { if (confirm("Auf " + auChosen.size + " Gerät(en) die zuletzt gesicherte Agent-Version wiederherstellen?")) auPost("restore", { device_ids: [...auChosen] }, auResult); });
$("#au-history-open").addEventListener("click", async () => {
  try {
    const r = await api("/api/agent-updates/history"), body = r.history.map(h => el("tr", {}, el("td", {}, auTime(h.created_at)), el("td", {}, text(h.name)), el("td", { className: "mono" }, text(h.from || "?") + " → " + text(h.target || "–")),
      el("td", {}, auStates[h.state] || text(h.state)), el("td", {}, text(h.error || ""))));
    $("#au-history").replaceChildren(body.length ? el("table", { className: "grid-table" }, el("thead", {}, el("tr", {}, ...["Zeit", "Gerät", "Version", "Ergebnis", "Fehler"].map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...body)) : el("p", { className: "state empty" }, "Noch kein Verlauf."));
    $("#au-history-dialog").showModal();
  } catch (e) { message(e.message, true); }
});
$("#au-history-close").addEventListener("click", () => $("#au-history-dialog").close());
function showAgentUpdates(view, fresh) { if (view !== "agentverwaltung") { clearTimeout(auTimer); return; } if (fresh) loadAgentUpdates(false); else renderAgentUpdates(); }
function resetAgentUpdates() { clearTimeout(auTimer); au = null; auChosen.clear(); auState = "idle"; enrollments = []; serverInfo = null; }

// Registrierungen: Neues Gerät registrieren
const featureList = [["screen", "Bildschirmübertragung", true], ["control", "Fernsteuerung (bleibt auf dem Client ausdrücklich zu bestätigen)", false], ["files", "Dateiverwaltung", true],
  ["internet", "Internetsperre", true], ["maintenance", "Zentrale Wartung", true], ["auto_update", "Automatische Agent-Aktualisierung", true]];
function renderEnrollments() {
  const box = $("#enroll-table");
  if (enrollState === "loading" && !enrollments.length) return stateLine(box, "loading", "Registrierungen werden geladen …");
  if (enrollState.startsWith("error:")) return stateLine(box, "error", enrollState.slice(6));
  if (!enrollments.length) return stateLine(box, "empty", "Keine offenen Registrierungscodes. „Neues Gerät registrieren“ erzeugt einen Code.");
  const body = enrollments.map(x => el("tr", {}, el("td", {}, text(x.name)), el("td", {}, text(x.created_by)), el("td", {}, auTime(x.expires_at)),
    el("td", { className: "actions-col" }, el("button", { type: "button", className: "quiet small danger-text", "aria-label": "Code für " + x.name + " widerrufen", onclick: () => revokeEnrollment(x) }, "Widerrufen"))));
  box.replaceChildren(el("table", { className: "grid-table" }, el("thead", {}, el("tr", {}, ...["Gerät", "Erstellt von", "Gültig bis", ""].map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...body)));
}
async function loadEnrollments(quiet) {
  if (!quiet) { enrollState = "loading"; renderEnrollments(); }
  try { enrollments = (await api("/api/enrollments")).enrollments; enrollState = "idle"; } catch (e) { enrollState = "error:" + e.message; }
  try { serverInfo = await api("/api/server-info"); } catch (e) { serverInfo = null; }
  renderEnrollments(); renderServerInfo();
}
function renderServerInfo() {
  const p = serverInfo && serverInfo.client_package, f = $("#enroll-fingerprint");
  f.textContent = serverInfo && serverInfo.tls_sha256 ? serverInfo.tls_sha256.match(/.{2}/g).join(":") : "nicht lesbar";
  $("#enroll-package").textContent = p ? "Installationspaket " + p.file + ", Download " + location.origin + p.url + ", SHA-256: " + p.sha256 : "Auf dem Server liegt noch kein Installationspaket (agent-packages/client/).";
}
function showEnrollments(view, fresh) { if (view === "registrierungen" && fresh) loadEnrollments(false); }
async function revokeEnrollment(x) {
  if (!confirm("Registrierungscode für „" + x.name + "“ widerrufen? Das Gerät wird entfernt, solange es nicht registriert ist.")) return;
  try { await api("/api/enrollments/revoke", { method: "POST", body: JSON.stringify({ device_id: x.device_id }) }); await load(); await loadEnrollments(true); message("Code widerrufen"); } catch (e) { message(e.message, true); }
}
function openEnroll() {
  $("#enroll-form").classList.remove("hidden"); $("#enroll-result").classList.add("hidden"); $("#enroll-error").textContent = ""; $("#enroll-name").value = "";
  $("#enroll-room").replaceChildren(new Option("Ohne Raum", ""), ...rooms.map(r => new Option(text(r.name), r.id)));
  $("#enroll-features").replaceChildren(...featureList.map(([k, label, on]) => el("label", { className: "check-row" }, el("input", { type: "checkbox", name: k, checked: on }), " " + label)));
  $("#enroll-dialog").showModal(); $("#enroll-name").focus();
}
$("#enroll-open").addEventListener("click", openEnroll);
$("#enroll-cancel").addEventListener("click", () => $("#enroll-dialog").close());
$("#enroll-close").addEventListener("click", () => $("#enroll-dialog").close());
$("#enroll-dialog").addEventListener("close", () => { $("#enroll-code").textContent = ""; });
$("#enroll-form").addEventListener("submit", async e => {
  e.preventDefault(); const submit = $("#enroll-submit"); submit.disabled = true; $("#enroll-error").textContent = "";
  try {
    const features = Object.fromEntries([...$("#enroll-features").querySelectorAll("input")].map(i => [i.name, i.checked]));
    const room = $("#enroll-room").value, r = await api("/api/enrollments", { method: "POST", body: JSON.stringify({ name: $("#enroll-name").value, room_id: room ? Number(room) : null, features }) });
    $("#enroll-code").textContent = r.code;
    $("#enroll-expires").textContent = "Gültig bis " + new Date(r.expires_at * 1000).toLocaleTimeString("de-DE") + ", nur einmal verwendbar.";
    $("#enroll-print").textContent = r.tls_sha256 ? r.tls_sha256.match(/.{2}/g).join(":") : "nicht lesbar";
    $("#enroll-command").textContent = "sudo schullinux-client-setup --server " + r.server + " --fingerprint " + r.tls_sha256;
    $("#enroll-form").classList.add("hidden"); $("#enroll-result").classList.remove("hidden"); $("#enroll-close").focus();
    await load(); loadEnrollments(true);
  } catch (err) { $("#enroll-error").textContent = err.message; } finally { submit.disabled = false; }
});
$("#enroll-reload").addEventListener("click", () => loadEnrollments(false));
