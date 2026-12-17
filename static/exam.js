"use strict";
// Prüfungsablauf: starten (Dateien, Dauer, Hinweis), beaufsichtigen (Live-Bilder), beenden (einsammeln, sperren).
let exams = [], examOffset = 0, examState = "idle", examTicker = null, superviseId = null, examEnding = null;
const examNames = ids => ids.map(id => text((devices.find(d => Number(d.id) === Number(id)) || { name: "Gerät " + id }).name)).join(", ");
const fmtTime = s => { s = Math.max(0, Math.floor(s)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), r = s % 60; return (h ? h + ":" + String(m).padStart(2, "0") : String(m)) + ":" + String(r).padStart(2, "0"); };
const nowSec = () => Date.now() / 1000 + examOffset;
function failedNames(results) { return (results || []).filter(x => !x.ok).map(x => text((devices.find(d => Number(d.id) === Number(x.id)) || {}).name || x.id)); }
async function loadExams() {
  examState = "loading"; renderExams();
  try { const r = await api("/api/exams"); exams = r.exams; examOffset = r.now - Date.now() / 1000; examState = "idle"; }
  catch (e) { examState = "error:" + e.message; }
  renderExams();
}
function renderExamForm() {
  const list = $("#exam-file-list"); list.replaceChildren();
  const ready = [...uploaded.values()].filter(x => x.id);
  if (!ready.length) list.append(el("p", { className: "hint" }, "Noch keine Dateien hochgeladen. Dateien werden unter „Dateien“ hochgeladen. Eine Prüfung ohne Dateien ist möglich."));
  for (const f of ready) list.append(el("label", { className: "check-row" }, el("input", { type: "checkbox", value: f.id, name: "exam-file" }), " " + f.name));
  renderSelection();
}
function examCard(x) {
  const running = x.status === "running", end = x.results && x.results.end && x.results.end.collection;
  const card = el("article", { className: "exam-card " + x.status });
  const head = el("div", { className: "exam-head" }, el("h3", {}, x.title), running ? el("strong", { className: "mono countdown", "data-ends": x.ends_at }, "") : el("span", { className: "mono" }, new Date(x.started_at * 1000).toLocaleString("de-DE")));
  card.append(head, el("p", { className: "hint" }, (running ? "Läuft seit " + new Date(x.started_at * 1000).toLocaleTimeString("de-DE") + " · " : "Beendet · ") + x.device_ids.length + " Gerät(e): " + examNames(x.device_ids) + " · Lehrkraft: " + text(x.username)));
  const warn = [...failedNames(x.results.start && x.results.start.file_results), ...failedNames(x.results.start && x.results.start.message_results)];
  if (warn.length) card.append(el("p", { className: "state error", role: "alert" }, "Beim Start nicht erreicht: " + [...new Set(warn)].join(", ")));
  const auto = x.results.start && x.results.start.auto_end;
  if (running && auto && (auto.collect || auto.lock)) {
    const what = [auto.collect && "einsammeln", auto.lock && "sperren"].filter(Boolean).join(" und ");
    card.append(el("p", { className: "hint", "data-auto": x.ends_at }, "Endet automatisch nach Ablauf (" + what + ")."));
  }
  if (running) {
    card.append(el("div", { className: "exam-actions" },
      el("button", { type: "button", className: "quiet small", onclick: () => { superviseId = superviseId === x.id ? null : x.id; renderExams(); } }, superviseId === x.id ? "Aufsicht ausblenden" : "Aufsicht"),
      el("button", { type: "button", className: "quiet small", onclick: () => openNote(x) }, "Hinweis senden"),
      el("button", { type: "button", className: "danger small", onclick: () => openEnd(x) }, "Prüfung beenden")));
    if (superviseId === x.id) {
      const grid = el("div", { className: "exam-grid" });
      for (const id of x.device_ids) { const d = devices.find(v => Number(v.id) === Number(id)); if (!d) continue; grid.append(el("figure", {}, previewFigure(d, 15), el("figcaption", {}, text(d.name)))); }
      card.append(grid);
    }
  } else if (end) {
    const problems = end.results.filter(incomplete);
    card.append(el("p", {}, el("a", { href: end.download, className: "download" }, "Abgaben herunterladen (ZIP)"), " · " + (end.results.length - problems.length) + " von " + end.results.length + " Geräten vollständig eingesammelt"));
    if (problems.length) { const lines = el("div", { className: "transfer-result" }); resultLines(lines, problems); card.append(lines); }
  }
  return card;
}
function renderExams() {
  renderExamForm();
  const run = $("#exam-running"), done = $("#exam-ended");
  if (examState === "loading") return stateLine(run, "loading", "Prüfungen werden geladen …");
  if (examState.startsWith("error:")) return stateLine(run, "error", examState.slice(6));
  const running = exams.filter(x => x.status === "running"), ended = exams.filter(x => x.status !== "running");
  run.replaceChildren(...(running.length ? running.map(examCard) : [el("p", { className: "state empty" }, "Keine laufende Prüfung.")]));
  done.replaceChildren(...(ended.length ? ended.map(examCard) : [el("p", { className: "state empty" }, "Noch keine beendete Prüfung.")]));
  tick();
}
function tick() {
  document.querySelectorAll("[data-ends]").forEach(n => { const left = Number(n.dataset.ends) - nowSec(); n.textContent = left >= 0 ? "Restzeit " + fmtTime(left) : "Zeit abgelaufen seit " + fmtTime(-left); n.classList.toggle("overdue", left < 0); });
  document.querySelectorAll("[data-auto]").forEach(n => {
    const late = nowSec() - Number(n.dataset.auto);
    if (late < 90 || n.dataset.checked) return;
    // Einmal nachsehen, ob der Server abgeschlossen hat; bleibt die Prüfung offen, sagt die Karte das.
    if (!autoChecked.has(n.dataset.auto)) { autoChecked.add(n.dataset.auto); loadExams(); return; }
    n.dataset.checked = "1"; n.className = "state error"; n.setAttribute("role", "alert"); n.textContent = "Das automatische Ende wurde nicht ausgeführt. Bitte die Prüfung von Hand beenden.";
  });
}
const autoChecked = new Set();
function showExam(view, fresh) {
  if (view !== "exam") { clearInterval(examTicker); return; }
  clearInterval(examTicker); examTicker = setInterval(tick, 1000);
  if (fresh) loadExams(); else renderExams();
}
function resetExam() { clearInterval(examTicker); exams = []; superviseId = null; examState = "idle"; $("#exam-running").replaceChildren(); $("#exam-ended").replaceChildren(); }
$("#exam-form").addEventListener("submit", async e => {
  e.preventDefault(); const form = e.target, button = $("#exam-start"); $("#exam-error").textContent = "";
  const ids = selectedActiveDevices().map(d => Number(d.id));
  if (!ids.length) return $("#exam-error").textContent = "Bitte in der Übersicht mindestens ein Gerät auswählen.";
  button.disabled = true;
  try {
    const r = await api("/api/exams", { method: "POST", body: JSON.stringify({ title: form.title.value.trim(), duration_minutes: Number(form.duration.value), device_ids: ids, file_ids: [...form.querySelectorAll("[name=exam-file]:checked")].map(c => c.value), auto_end: { collect: form.auto_collect.checked, lock: form.auto_lock.checked } }) });
    examOffset = r.now - Date.now() / 1000; form.reset(); message("Prüfung „" + r.exam.title + "“ gestartet"); await loadExams();
  } catch (err) { $("#exam-error").textContent = err.message; } finally { button.disabled = false; }
});
function openNote(x) { examEnding = x; $("#exam-note-error").textContent = ""; $("#exam-note-text").value = ""; $("#exam-note-dialog").showModal(); $("#exam-note-text").focus(); }
$("#exam-note-cancel").addEventListener("click", () => $("#exam-note-dialog").close());
$("#exam-note-form").addEventListener("submit", async e => {
  e.preventDefault(); const b = $("#exam-note-submit"); b.disabled = true;
  try { const r = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "nachricht", device_ids: examEnding.device_ids, text: $("#exam-note-text").value.trim() }) }); $("#exam-note-dialog").close(); message("Hinweis gesendet an " + r.results.filter(x => x.ok).length + " von " + r.results.length + " Geräten", r.results.some(x => !x.ok)); }
  catch (err) { $("#exam-note-error").textContent = err.message; } finally { b.disabled = false; }
});
function openEnd(x) { examEnding = x; $("#exam-end-title").textContent = "Prüfung „" + x.title + "“ beenden"; $("#exam-end-error").textContent = ""; $("#exam-end-dialog").showModal(); }
$("#exam-end-cancel").addEventListener("click", () => $("#exam-end-dialog").close());
$("#exam-end-form").addEventListener("submit", async e => {
  e.preventDefault(); const b = $("#exam-end-submit"); b.disabled = true; $("#exam-end-error").textContent = "";
  try {
    const r = await api("/api/exams/" + encodeURIComponent(examEnding.id) + "/end", { method: "POST", body: JSON.stringify({ collect: $("#exam-end-collect").checked, lock: $("#exam-end-lock").checked }) });
    $("#exam-end-dialog").close(); if (superviseId === examEnding.id) superviseId = null;
    const col = r.exam.results.end && r.exam.results.end.collection;
    const problems = col ? col.results.filter(incomplete).length : 0;
    await loadExams(); message("Prüfung beendet" + (col ? ": " + (col.results.length - problems) + " von " + col.results.length + " Abgaben vollständig eingesammelt" : ""), problems > 0);
  } catch (err) { $("#exam-end-error").textContent = err.message; } finally { b.disabled = false; }
});
