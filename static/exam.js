"use strict";
// Prüfungsablauf: starten (Dateien, Dauer, Hinweis), beaufsichtigen (Live-Bilder), beenden (einsammeln, sperren).
let exams = [], examOffset = 0, examState = "idle", examTicker = null, superviseId = null, examEnding = null;
const examNames = ids => ids.map(id => text((devices.find(d => Number(d.id) === Number(id)) || { name: "Gerät " + id }).name)).join(", ");
const fmtTime = s => { s = Math.max(0, Math.floor(s)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), r = s % 60; return (h ? h + ":" + String(m).padStart(2, "0") : String(m)) + ":" + String(r).padStart(2, "0"); };
const nowSec = () => Date.now() / 1000 + examOffset;
function failedNames(results) { return (results || []).filter(x => x.ok === false).map(x => text((devices.find(d => Number(d.id) === Number(x.id)) || {}).name || x.id)); }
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
// Nachrichtenaufträge, auf deren Ergebnis noch gewartet wird (ok ist null, C17-028).
function waitingIds(x) { return ((x.results.start && x.results.start.message_results) || []).filter(r => r.ok == null).map(r => r.id); }
// Sperre am Prüfungsende: nicht erreichte und noch nicht bestätigte Geräte gehören sichtbar an die Prüfung.
function lockState(x) { const locks = (x.results.end && x.results.end.lock_results) || []; return { failed: failedNames(locks), pending: locks.filter(r => r.ok == null).map(r => r.id) }; }
function startNotes(x) {
  const start = x.results.start || {}, notes = [];
  const warn = [...failedNames(start.file_results), ...failedNames(start.message_results)];
  if (warn.length) notes.push(el("p", { className: "state error", role: "alert" }, "Beim Start nicht erreicht: " + [...new Set(warn)].join(", ")));
  if (x.status === "running" && waitingIds(x).length) notes.push(el("p", { className: "hint", role: "status" }, "Rückmeldung zur Startnachricht steht noch aus: " + examNames(waitingIds(x))));
  const lock = lockState(x);
  if (lock.failed.length) notes.push(el("p", { className: "state error", role: "alert" }, "Am Ende nicht gesperrt: " + lock.failed.join(", ")));
  if (lock.pending.length) notes.push(el("p", { className: "hint", role: "status" }, "Sperre noch nicht bestätigt: " + examNames(lock.pending)));
  return notes;
}
// Nur die Hinweiszeilen nachladen, damit Fokus und geöffnete Bereiche der Karten erhalten bleiben.
let startTimer, startRun = 0;
function stopStartWatch() { startRun++; clearTimeout(startTimer); }
function watchStart() {
  stopStartWatch();
  if (!exams.some(x => (x.status === "running" && waitingIds(x).length) || lockState(x).pending.length)) return;
  const run = startRun;
  startTimer = setTimeout(async () => {
    let fresh = [];
    try { fresh = (await api("/api/exams")).exams; } catch { /* Zeile bleibt stehen, nächster Versuch folgt */ }
    if (run !== startRun) return;
    for (const x of exams) {
      const n = fresh.find(v => v.id === x.id), box = document.querySelector('[data-start="' + x.id + '"]');
      if (!n || !box) continue;
      x.results.start = n.results.start;
      x.results.end = n.results.end;
      const notes = startNotes(x);
      if (box.textContent !== notes.map(p => p.textContent).join("")) box.replaceChildren(...notes);
    }
    watchStart();
  }, 3000);
}
function examCard(x) {
  const running = x.status === "running", end = x.results && x.results.end && x.results.end.collection;
  const card = el("article", { className: "exam-card " + x.status });
  const head = el("div", { className: "exam-head" }, el("h3", {}, x.title), running ? el("strong", { className: "mono countdown", "data-ends": x.ends_at }, "") : el("span", { className: "mono" }, new Date(x.started_at * 1000).toLocaleString("de-DE")));
  card.append(head, el("p", { className: "hint" }, (running ? "Läuft seit " + new Date(x.started_at * 1000).toLocaleTimeString("de-DE") + " · " : "Beendet · ") + x.device_ids.length + " Gerät(e): " + examNames(x.device_ids) + " · Lehrkraft: " + text(x.username)));
  const notes = el("div", {}, ...startNotes(x)); notes.dataset.start = x.id; card.append(notes);
  const uncleared = failedNames(x.results.start && x.results.start.submission_results); // C17-026
  if (uncleared.length) card.append(el("p", { className: "state error", role: "alert" }, "Alte Abgaben nicht weggesichert, das Archiv kann Arbeiten von vorher enthalten: " + uncleared.join(", ")));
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
  if (!running) card.append(closureBlock(x));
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
  watchStart();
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
  if (view !== "exam") { clearInterval(examTicker); stopStartWatch(); return; }
  clearInterval(examTicker); examTicker = setInterval(tick, 1000);
  if (fresh) loadExams(); else renderExams();
}
function resetExam() { stopStartWatch(); closures.clear(); closureOpen.clear(); closureChosen.clear(); clearInterval(examTicker); exams = []; superviseId = null; examState = "idle"; $("#exam-running").replaceChildren(); $("#exam-ended").replaceChildren(); }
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
  try { const r = await api("/api/action", { method: "POST", body: JSON.stringify({ action: "nachricht", device_ids: examEnding.device_ids, text: $("#exam-note-text").value.trim() }) }); $("#exam-note-dialog").close(); const failed = r.results.filter(x => x.ok === false).length; const missed = failedNames(r.results); message("Hinweis an " + (r.results.length - failed) + " von " + r.results.length + " Geräten " + (r.results.some(x => x.ok == null) ? "übergeben" : "gesendet") + (missed.length ? ". Nicht erreicht: " + missed.join(", ") : ""), failed > 0); }  // C17-040: nicht erreichte Geräte beim Namen nennen
  catch (err) { $("#exam-note-error").textContent = err.message; } finally { b.disabled = false; }
});
function openEnd(x) { examEnding = x; $("#exam-end-title").textContent = "Prüfung „" + x.title + "“ beenden"; $("#exam-end-error").textContent = ""; $("#exam-end-dialog").showModal(); checkEndTransfer(); }
// C17-010: vor dem Beenden sagen, wenn der Server gar nicht einsammeln kann. Sperrt nichts, Beenden bleibt möglich.
let endTransfer = null;
function paintEndTransfer() {
  const note = $("#exam-end-transfer"), st = endTransfer;
  const warn = !$("#exam-end-collect").checked || !st ? ""
    : st === "error" ? "Ob Abgaben eingesammelt werden können, ließ sich nicht prüfen."
    : st.configured && st.ready ? ""
    : (st.configured ? "Der Server kann die SFTP-Schlüsseldatei oder known_hosts nicht nutzen." : "Die Dateiübertragung ist auf dem Server nicht eingerichtet.") + " Abgaben werden so nicht eingesammelt, die Prüfung bleibt dann offen. Bitte die Administration informieren.";
  note.textContent = warn; note.classList.toggle("hidden", !warn);
}
async function checkEndTransfer() {
  endTransfer = null; paintEndTransfer();
  try { endTransfer = (await api("/api/connections")).transfer; } catch (e) { endTransfer = "error"; }
  paintEndTransfer();
}
$("#exam-end-collect").addEventListener("change", paintEndTransfer);
$("#exam-end-cancel").addEventListener("click", () => $("#exam-end-dialog").close());
$("#exam-end-form").addEventListener("submit", async e => {
  e.preventDefault(); const b = $("#exam-end-submit"); b.disabled = true; $("#exam-end-error").textContent = "";
  try {
    const r = await api("/api/exams/" + encodeURIComponent(examEnding.id) + "/end", { method: "POST", body: JSON.stringify({ collect: $("#exam-end-collect").checked, lock: $("#exam-end-lock").checked }) });
    $("#exam-end-dialog").close(); if (superviseId === examEnding.id) superviseId = null;
    const col = r.exam.results.end && r.exam.results.end.collection;
    const problems = col ? col.results.filter(incomplete).length : 0;
    const lock = lockState(r.exam);
    await loadExams(); message("Prüfung beendet" + (col ? ": " + (col.results.length - problems) + " von " + col.results.length + " Abgaben vollständig eingesammelt" : "") + (lock.failed.length ? ". Nicht gesperrt: " + lock.failed.join(", ") : "") + (lock.pending.length ? ". Sperre noch nicht bestätigt: " + examNames(lock.pending) : ""), problems > 0 || lock.failed.length > 0);
  } catch (err) { $("#exam-end-error").textContent = err.message + (err.status === 502 ? " Häufige Ursache: Das Gerät ist unter der eingetragenen Adresse nicht erreichbar (Adresse geändert oder Gerät aus). Eintrag unter Verwaltung, Geräte prüfen und die Prüfung danach erneut beenden." : ""); } finally { b.disabled = false; }
});

// ---------- Abschluss einer Prüfung: Übersicht der Abgaben, erneutes Einsammeln, Bestätigung der Archivierung (0.17) ----------
const closures = new Map(), closureOpen = new Set(), closureChosen = new Map();
// Vier Kategorien plus „Fehlend“; jede trägt Zeichen und Wort, die Farbe unterstützt nur.
const CL_STATES = { ok: ["ok", "✓", "Vollständig"], unvollstaendig: ["warn", "◐", "Unvollständig"], unverifiziert: ["info", "?", "Unverifiziert"], fehler: ["bad", "✕", "Fehlerhaft"], fehlend: ["off", "–", "Fehlend"] };
const clKey = s => String(s || "").toLowerCase().replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss");
const clInfo = (state, label) => CL_STATES[clKey(state)] || ["off", "?", text(label || state || "Unbekannt")];
async function closureLoad(x, quiet) {
  if (!quiet) closures.set(x.id, { loading: true });
  try { closures.set(x.id, { data: await api("/api/exams/" + encodeURIComponent(x.id) + "/closure") }); }
  catch (e) { closures.set(x.id, { error: e.message }); }
  renderExams();
}
function closureToggle(x) {
  if (closureOpen.has(x.id)) closureOpen.delete(x.id); else { closureOpen.add(x.id); closureLoad(x); }
  renderExams();
}
function closureBlock(x) {
  const open = closureOpen.has(x.id), box = el("div", { className: "closure" });
  box.append(el("button", { type: "button", className: "quiet small", "aria-expanded": String(open), "data-fk": "cl:" + x.id, onclick: () => closureToggle(x) }, open ? "Abgabenübersicht ausblenden" : "Abgabenübersicht anzeigen"));
  if (!open) return box;
  const c = closures.get(x.id);
  if (!c || c.loading) box.append(el("p", { className: "state loading", role: "status" }, "Abgabenübersicht wird geladen …"));
  else if (c.error) box.append(el("p", { className: "state error", role: "alert" }, "Die Abgabenübersicht konnte nicht geladen werden: " + c.error + " "), el("button", { type: "button", className: "quiet small", onclick: () => closureLoad(x) }, "Erneut versuchen"));
  else box.append(closureView(x, c.data));
  return box;
}
function closureView(x, d) {
  const sum = d.summary || {}, devs = d.devices || [], chosen = closureChosen.get(x.id) || new Set(), view = el("div", { className: "closure-body" });
  view.append(el("h4", {}, "Abgaben (Durchlauf " + (d.attempt || 1) + ")"));
  view.append(el("ul", { className: "cl-summary", "aria-label": "Zusammenfassung der Abgaben" }, el("li", {}, el("span", { className: "chip off" }, "Erwartet"), el("strong", { className: "num" }, " " + (sum.expected == null ? "–" : sum.expected))),
    ...[["ok", sum.ok], ["unvollstaendig", sum.unvollstaendig], ["unverifiziert", sum.unverifiziert], ["fehler", sum.fehler], ["fehlend", sum.fehlend]].map(([k, n]) => { const [kind, mark, label] = CL_STATES[k]; return el("li", {}, fbChip(kind, mark, label), el("strong", { className: "num" }, " " + (n == null ? "–" : n))); })));
  view.append(el("p", { className: "hint" }, "Vollständig: alle Dateien angekommen und per Prüfsumme bestätigt. Unvollständig: Dateien fehlen. Unverifiziert: angekommen, aber nicht geprüft. Fehlerhaft: Übertragung oder Prüfung fehlgeschlagen. Fehlend: keine Abgabe eingegangen."));
  const confirmed = !!d.archive_confirmed;
  view.append(el("p", { className: "cl-archive" }, "Archivierung: ", confirmed ? fbChip("ok", "✓", "bestätigt" + (d.archive_confirmed_by ? " von " + text(d.archive_confirmed_by) : "")) : fbChip("warn", "▲", "noch nicht bestätigt"),
    d.archive_id ? el("span", { className: "mono" }, " Archiv " + String(d.archive_id).slice(0, 12)) : el("span", { className: "hint" }, " Noch kein Archiv vorhanden.")));
  if (!devs.length) view.append(el("p", { className: "state empty" }, "Für diese Prüfung liegen keine Geräteergebnisse vor."));
  else {
    const body = devs.map(v => { const [kind, mark, label] = clInfo(v.state, v.label), id = Number(v.device_id);
      return el("tr", {}, el("td", {}, el("input", { type: "checkbox", checked: chosen.has(id), "aria-label": text(v.name || "Gerät " + id) + " zum erneuten Einsammeln auswählen", onchange: e => { const set = closureChosen.get(x.id) || new Set(); e.target.checked ? set.add(id) : set.delete(id); closureChosen.set(x.id, set); renderExams(); } })),
        el("th", { scope: "row" }, text(v.name || "Gerät " + id)), el("td", {}, fbChip(kind, mark, label)), el("td", {}, text(v.verification || "–")), el("td", {}, text(v.error || ""))); });
    view.append(el("div", { className: "table-wrap" }, el("table", { className: "grid-table fb-table" }, el("caption", { className: "sr-only" }, "Ergebnis je Gerät"),
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, el("span", { className: "sr-only" }, "Auswahl")), ...["Gerät", "Ergebnis", "Prüfung", "Hinweis"].map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...body))));
  }
  const netDevs = devs.filter(v => clKey(v.state) === "fehler" && /connection (closed|refused|reset|timed out)|no route|zeitüberschreitung|nicht mehr abgerufen/i.test(String(v.error || "")));
  if (netDevs.length) view.append(el("p", { className: "hint cl-address-hint", role: "note" }, "Verbindungsfehler bei " + netDevs.map(v => text(v.name || "Gerät " + v.device_id)).join(", ") + ": Das Einsammeln nutzt die unter Verwaltung, Geräte eingetragene Adresse. Hat das Gerät eine neue Adresse bekommen, den Eintrag anpassen und danach erneut einsammeln. Die Abgaben liegen weiter auf dem Gerät."));
  const failedIds = devs.filter(v => clKey(v.state) !== "ok").map(v => Number(v.device_id)), chosenIds = [...chosen].filter(id => devs.some(v => Number(v.device_id) === id));
  view.append(el("div", { className: "tr-actions" },
    el("button", { type: "button", "data-fk": "cl-sel:" + x.id, disabled: !chosenIds.length, onclick: () => closureRecollect(x, chosenIds) }, "Ausgewählte erneut einsammeln" + (chosenIds.length ? " (" + chosenIds.length + ")" : "")),
    el("button", { type: "button", className: "quiet small", "data-fk": "cl-fail:" + x.id, disabled: !failedIds.length, onclick: () => closureRecollect(x, failedIds) }, "Fehlgeschlagene erneut einsammeln"),
    el("button", { type: "button", className: "quiet small", onclick: () => closureLoad(x, true) }, "↻ Aktualisieren")));
  view.append(el("div", { className: "notice cl-confirm" }, el("p", {}, el("strong", {}, "Archivierung bestätigen")), el("p", {}, "Das Herunterladen des ZIP-Archivs ist keine Bestätigung. Bestätigen Sie erst, wenn Sie das Archiv an einem sicheren Ort gespeichert und geöffnet haben. Die Bestätigung wird mit Ihrem Namen protokolliert."),
    el("button", { type: "button", "data-fk": "cl-confirm:" + x.id, disabled: confirmed || !d.archive_id, onclick: () => closureConfirm(x, d) }, confirmed ? "Archivierung bestätigt" : "Archivierung bestätigen")));
  return view;
}
async function closureRecollect(x, ids) {
  try {
    const r = await api("/api/exams/" + encodeURIComponent(x.id) + "/closure/recollect", { method: "POST", body: JSON.stringify(ids && ids.length ? { device_ids: ids } : {}) });
    message("Erneutes Einsammeln für " + ids.length + " Gerät(e) eingereiht (Auftrag " + String(r.id || "").slice(0, 8) + "). Fortschritt unter „Dateien“, Übertragungen."); fbSay("Erneutes Einsammeln eingereiht.");
    closureChosen.delete(x.id); await closureLoad(x, true);
  } catch (e) { message(e.message, true); }
}
async function closureConfirm(x, d) {
  if (!await fbConfirm("Archivierung bestätigen?", "Bestätigen Sie nur, wenn Sie das Archiv der Prüfung „" + text(x.title) + "“ gesichert und geprüft haben. Das bloße Herunterladen bestätigt nichts.", "Archivierung bestätigen")) return;
  try { await api("/api/exams/" + encodeURIComponent(x.id) + "/archive-confirm", { method: "POST", body: "{}" }); message("Archivierung bestätigt"); fbSay("Archivierung bestätigt."); await closureLoad(x, true); }
  catch (e) { message(e.message, true); }
}
