"use strict";
// Zentrale Wartung (nur Administratoren): Zustand abfragen, Updates prüfen, installieren, Neustart.
let maint = [], maintState = "idle", maintConfigured = true, maintChannel = { configured: true, ready: true }, maintOffset = 0, maintTimer = null, maintSelected = new Set();
const maintLabels = { status: "Status", check: "Updatesuche", upgrade: "Installation", reboot: "Neustart" };
const maintTime = t => t ? new Date(t * 1000).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";
const maintDur = s => s == null ? "?" : s >= 86400 ? Math.floor(s / 86400) + " d" : s >= 3600 ? Math.floor(s / 3600) + " h" : Math.floor(s / 60) + " min";
function runCell(run, ok) {
  if (!run) return el("span", { className: "hint" }, "Noch nicht ausgeführt");
  if (run.status === "running" && run.result.phase === "reboot") return el("span", { className: "maint-running", role: "status" }, "Neustart läuft, Client offline seit " + maintTime(run.result.since) + " …");
  if (run.status === "running") return el("span", { className: "maint-running" }, "läuft seit " + maintTime(run.started_at) + " …");
  if (run.status === "interrupted") return el("span", { className: "overdue" }, "Unterbrochen (Dienst neu gestartet)");
  if (run.status === "error") return el("span", { className: "overdue", role: "status" }, "Fehler: " + text(run.result.error || "unbekannt") + " · " + maintTime(run.finished_at));
  return ok(run);
}
function stateText(run) {
  const r = run.result, parts = [text(r.os), "Kernel " + text(r.kernel), "läuft " + maintDur(r.uptime_seconds)];
  if (r.disk_free_mb != null) parts.push((r.disk_free_mb / 1024).toFixed(1).replace(".", ",") + " GB frei");
  const out = el("span", {}, parts.filter(Boolean).join(" · ") + " · " + maintTime(run.finished_at));
  if (r.reboot_required) out.append(el("strong", { className: "tag warn" }, " Neustart nötig"));
  if (r.student_logged_in) out.append(el("strong", { className: "tag" }, " Schüler angemeldet"));
  return out;
}
function updatesText(run) {
  const r = run.result, node = el("span", {}, r.count ? r.count + " Updates ausstehend" : "Aktuell");
  if (r.count) { node.title = (r.upgradable || []).join(", "); node.append(el("span", { className: "hint" }, " · geprüft " + maintTime(run.finished_at))); } else node.append(el("span", { className: "hint" }, " · geprüft " + maintTime(run.finished_at)));
  return node;
}
function lastActionText(d) {
  const runs = [d.runs.upgrade, d.runs.reboot].filter(Boolean).sort((a, b) => b.started_at - a.started_at), run = runs[0];
  if (!run) return el("span", { className: "hint" }, "Keine");
  const label = maintLabels[Object.keys(d.runs).find(k => d.runs[k] === run)];
  return runCell(run, r => el("span", {}, label + " " + (r.result.ok ? "erfolgreich" : "fehlgeschlagen") + " · " + maintTime(r.finished_at) + (r.result.seconds ? " · wieder erreichbar nach " + r.result.seconds + " s" : "") + (r.result.reboot_required ? " · Neustart nötig" : "")));
}
function visibleMaint() { const f = $("#maint-room").value; return maint.filter(d => inRoom(d, f)); }
function renderMaint() {
  const box = $("#maint-table");
  const roomSel = $("#maint-room"), before = roomSel.value; roomSel.replaceChildren(new Option("Alle Räume", ""), new Option("Ohne Raum", "none"), ...rooms.map(r => new Option(text(r.name), r.id))); roomSel.value = before;
  showConnectionNotice($("#maint-config"), "maintenance", maintChannel);
  document.querySelectorAll(".maint-act").forEach(b => b.disabled = !maintConfigured);
  if (maintState === "loading" && !maint.length) return stateLine(box, "loading", "Wartungsdaten werden geladen …");
  if (maintState.startsWith("error:")) return stateLine(box, "error", maintState.slice(6));
  const rows = visibleMaint();
  if (!rows.length) return stateLine(box, "empty", maint.length ? "Keine Geräte in dieser Auswahl." : "Noch keine Geräte angelegt.");
  const head = el("tr", {}, el("th", { scope: "col" }, el("input", { type: "checkbox", id: "maint-all", "aria-label": "Alle sichtbaren Geräte auswählen", checked: rows.filter(d => d.enabled).every(d => maintSelected.has(d.id)) && rows.some(d => d.enabled), onchange: e => { rows.filter(d => d.enabled).forEach(d => e.target.checked ? maintSelected.add(d.id) : maintSelected.delete(d.id)); renderMaint(); } })), ...["Gerät", "Zustand", "Updates", "Letzte Aktion"].map(h => el("th", { scope: "col" }, h)));
  const body = rows.map(d => el("tr", { className: d.enabled ? "" : "muted" },
    el("td", {}, el("input", { type: "checkbox", disabled: !d.enabled, checked: maintSelected.has(d.id), "aria-label": text(d.name) + " auswählen", onchange: e => { e.target.checked ? maintSelected.add(d.id) : maintSelected.delete(d.id); $("#maint-count").textContent = maintSelected.size + " ausgewählt"; } })),
    el("td", {}, text(d.name), el("br"), el("span", { className: "mono hint" }, text(d.host) + (d.enabled ? "" : " (deaktiviert)"))),
    el("td", {}, runCell(d.runs.status, stateText)), el("td", {}, runCell(d.runs.check, updatesText)), el("td", {}, lastActionText(d))));
  box.replaceChildren(el("table", { className: "grid-table" }, el("thead", {}, head), el("tbody", {}, ...body)));
  $("#maint-count").textContent = maintSelected.size + " ausgewählt";
}
async function loadMaint(quiet) {
  if (!quiet) { maintState = "loading"; renderMaint(); }
  try { const r = await api("/api/maintenance"); maint = r.devices; maintChannel = { configured: r.configured, ready: r.ready }; maintConfigured = r.configured && r.ready; maintOffset = r.now - Date.now() / 1000; maintState = "idle"; for (const id of [...maintSelected]) if (!maint.some(d => d.id === id && d.enabled)) maintSelected.delete(id); }
  catch (e) { maintState = "error:" + e.message; }
  renderMaint(); schedulePoll();
}
function schedulePoll() {
  clearTimeout(maintTimer);
  if (currentView === "maintenance" && maint.some(d => Object.values(d.runs).some(r => r.status === "running"))) maintTimer = setTimeout(() => loadMaint(true), 4000);
}
function showMaintenance(view, fresh) { if (view !== "maintenance") { clearTimeout(maintTimer); return; } if (fresh) loadMaint(false); else renderMaint(); }
function resetMaintenance() { clearTimeout(maintTimer); maintChannel = { configured: true, ready: true }; maintConfigured = true; maint = []; maintSelected.clear(); maintState = "idle"; }
async function startMaint(action) {
  const ids = [...maintSelected]; if (!ids.length) return message("Bitte mindestens ein Gerät auswählen.", true);
  const warn = { upgrade: "Updates auf " + ids.length + " Gerät(en) installieren? Auf Geräten mit angemeldetem Schüler wird nichts installiert.", reboot: ids.length + " Gerät(e) neu starten? Der Neustart beginnt nach 10 Sekunden." }[action];
  if (warn && !confirm(warn)) return;
  document.querySelectorAll(".maint-act").forEach(b => b.disabled = true);
  try {
    const r = await api("/api/maintenance", { method: "POST", body: JSON.stringify({ action, device_ids: ids, confirm: action === "upgrade" || action === "reboot" ? true : undefined }) });
    message(maintLabels[action] + " gestartet auf " + r.started.length + " Gerät(en)" + (r.skipped.length ? ", " + r.skipped.length + " übersprungen: " + [...new Set(r.skipped.map(s => s.error))].join("; ") : ""), !!r.skipped.length);
    await loadMaint(true);
  } catch (e) { message(e.message, true); } finally { document.querySelectorAll(".maint-act").forEach(b => b.disabled = !maintConfigured); }
}
document.querySelectorAll("[data-maint]").forEach(b => b.addEventListener("click", () => startMaint(b.dataset.maint)));
$("#maint-room").addEventListener("change", renderMaint);
$("#maint-refresh").addEventListener("click", () => loadMaint(false));
