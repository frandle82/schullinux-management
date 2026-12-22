"use strict";
// Aktionen und Aufträge: Eingabedialoge, Bestätigung kritischer Aktionen, Ergebnisansicht mit Statusabfrage
// sowie Betriebsart und Programmkatalog (Verwaltung in admin.js). Vertrag: docs/AGENT_JOBS.md.
// Grundsatz: Ein angelegter Auftrag gilt nie als erfolgreich, bevor der Server "success" meldet.

// Abfrageabstand und Beobachtungsdauer in ms; als Objekt, damit der Browsertest sie verkürzen kann.
const JOBS = { interval: 1500, limit: 60000 };
const ACTION_TITLES = {
  sperren: "Bildschirmsperre", entsperren: "Entsperren", eingaben_sperren: "Eingabesperre", eingaben_entsperren: "Eingaben freigeben",
  nachricht: "Nachricht", programm: "Programmstart", webseite: "Webseite öffnen", abmelden: "Abmeldung", neustarten: "Neustart", herunterfahren: "Herunterfahren"
};
// Erfolgswort der Zusammenfassung. Gestartet heißt: Prozess erzeugt; ein Browser ist nicht die geladene Seite.
const DONE_WORDS = {
  sperren: "gesperrt", entsperren: "entsperrt", eingaben_sperren: "gesperrt", eingaben_entsperren: "freigegeben", programm: "gestartet",
  webseite: "an den Browser übergeben", abmelden: "abgemeldet", neustarten: "Neustart bestätigt", herunterfahren: "Herunterfahren bestätigt"
};
const STATUS_LABELS = {
  pending: "wartet", delivered: "zugestellt", running: "läuft", success: "bestätigt",
  failed: "fehlgeschlagen", expired: "abgelaufen", cancelled: "abgebrochen", unknown: "Ergebnis unklar"
};
// Die Zeichen sind Zusatz; der Zustand steht immer auch als Wort da.
const STATUS_MARKS = { pending: "…", delivered: "…", running: "…", success: "✓", failed: "✕", expired: "✕", cancelled: "–", unknown: "?", offline: "✕", agentless: "✕" };
const WAITING = new Set(["pending", "delivered", "running"]);
const PART_ORDER = ["success", "confirm", "unconfirmed", "processing", "offline", "agentless", "failed", "expired", "cancelled", "unknown"];
// Abschluss, ab dem die Beobachtung von Neustart und Herunterfahren endet (Lebenszeichen des Agenten, siehe AGENT_JOBS.md); "unknown" meldet der Server nach 10 Minuten.
const FINAL_COMPLETION = { neustarten: ["wieder erreichbar", "unknown"], herunterfahren: ["abgeschaltet", "unknown"] };
// Ablehnungen vor dem Anlegen eines Auftrags (kein Auftrag, kein Weg); der Servertext hat Vorrang.
const REJECT_TEXTS = {
  exam: "Abgelehnt: Das Gerät gehört zu einer laufenden Prüfung. Administratoren können in der Bestätigung „Trotzdem ausführen“ wählen.",
  "internet-locked": "Abgelehnt: Das Gerät hat eine Internetsperre, die Domain ist nicht freigegeben.",
  limit: "Abgelehnt: Zu viele offene Aufträge. Bitte kurz warten und erneut versuchen.",
  busy: "Abgelehnt: Das Gerät ist gerade beschäftigt oder hat noch einen offenen Auftrag derselben Art."
};
const CRITICAL = {
  abmelden: {
    title: "Benutzer abmelden?", submit: "Jetzt abmelden", admin: false,
    warning: "Angemeldete Schüler werden abgemeldet. Nicht gespeicherte Arbeit und noch nicht abgegebene Dateien können verloren gehen."
  },
  neustarten: {
    title: "Geräte neu starten?", submit: "Jetzt neu starten", admin: true,
    warning: "Die Geräte starten sofort neu. Nicht gespeicherte Arbeit und noch nicht gesicherte Abgaben können verloren gehen."
  },
  herunterfahren: {
    title: "Geräte herunterfahren?", submit: "Jetzt herunterfahren", admin: true,
    warning: "Die Geräte werden sofort heruntergefahren. Nicht gespeicherte Arbeit und noch nicht gesicherte Abgaben können verloren gehen. Wieder einschalten lassen sie sich mit „Einschalten“ (MAC-Adresse nötig) oder am Gerät."
  }
};
let controlMode = null, controlAgent = null, appCatalog = null, jobView = null, criticalCtx = null, sending = "";
const isAdmin = () => userRole === "administrator";
const setText = (node, value) => { if (node.textContent !== value) node.textContent = value; };
const plural = (n, one, many) => n + " " + (n === 1 ? one : many);

// ---------- Betriebsart und Programmkatalog ----------
async function loadControlMode() { const r = await api("/api/control-mode"); controlMode = r.mode; controlAgent = r.agent_enabled; return r; }
async function loadAppCatalog() { appCatalog = (await api("/api/app-catalog")).apps; return appCatalog; }
// Beim Anmelden im Hintergrund. Schlägt es fehl, fällt nur die Katalogauswahl weg, nicht das Dashboard.
async function loadControlConfig() {
  await Promise.all([loadControlMode().catch(() => { controlMode = null; }), loadAppCatalog().catch(() => { appCatalog = null; })]);
}

// ---------- Eingabedialog je Aktion ----------
function formDialog({ title, submit, fields, hint = "", blocked = "" }) {
  const dialog = $("#action-dialog"), form = $("#action-form"), ok = $("#dialog-ok"), note = $("#dialog-hint");
  setText($("#dialog-title"), title); setText(ok, submit); setText(note, blocked || hint);
  note.classList.toggle("blocked", !!blocked); ok.disabled = !!blocked;
  $("#dialog-fields").replaceChildren(...fields.map(f => f.check
    ? el("label", { className: "check-row" }, f.control, " " + f.label)
    : el("label", {}, f.label, f.control)));
  return new Promise(resolve => {
    const finish = value => {
      form.removeEventListener("submit", onSubmit); dialog.removeEventListener("close", onClose); $("#dialog-cancel").removeEventListener("click", onCancel);
      resolve(value);
    };
    const onSubmit = e => {
      e.preventDefault();
      const values = {};
      for (const f of fields) values[f.key] = f.check ? f.control.checked : f.control.value.trim();
      finish(values); dialog.close();
    };
    const onClose = () => finish(null); // Escape und Abbrechen
    const onCancel = () => dialog.close();
    form.addEventListener("submit", onSubmit); dialog.addEventListener("close", onClose); $("#dialog-cancel").addEventListener("click", onCancel);
    dialog.showModal();
    (fields[0] ? fields[0].control : $("#dialog-cancel")).focus();
  });
}
// Mit Agent: Auswahl aus dem Katalog. Ohne Agent in der Auswahl oder in der Betriebsart "legacy" bleibt der freie Veyon-Weg.
function programFields(targets) {
  const viaAgent = controlMode !== "legacy" && targets.some(d => agentCapable(d.id, "launch"));
  if (!viaAgent) return { fields: [{ key: "application", label: "Programm oder Pfad", control: el("input", { type: "text", required: true, maxLength: 260, autocomplete: "off", placeholder: "Programm oder Pfad" }) }] };
  const apps = (appCatalog || []).filter(a => a.enabled);
  if (!appCatalog) return { fields: [], blocked: "Der Programmkatalog konnte nicht geladen werden. Bitte später erneut versuchen." };
  if (!apps.length) return { fields: [], blocked: "Es ist kein Programm freigegeben. Administratoren aktivieren Programme unter „Steuerung“." };
  const select = el("select", { required: true });
  apps.forEach(a => select.add(new Option(text(a.name), a.id)));
  const mixed = targets.some(d => !agentCapable(d.id, "launch"));
  return { fields: [{ key: "app", label: "Programm", control: select }], hint: mixed ? "Geräte ohne verbundenen Agent starten das Programm über Veyon." : "" };
}
async function askAction(name, targets) {
  if (name === "nachricht") {
    const body = el("textarea", { rows: 4, maxLength: 1000, required: true, autocomplete: "off" });
    const needText = () => body.setCustomValidity(body.value.trim() ? "" : "Bitte eine Nachricht eingeben.");
    body.addEventListener("input", needText); needText();
    const v = await formDialog({
      title: "Nachricht senden", submit: "Nachricht senden", hint: "Die Nachricht erscheint als Fenster am Gerät, nur als Text.",
      fields: [{ key: "text", label: "Nachricht", control: body }, { key: "confirm_read", label: "Bestätigung der Schüler verlangen", control: el("input", { type: "checkbox" }), check: true }]
    });
    return v && { text: v.text, confirm_read: v.confirm_read };
  }
  if (name === "programm") {
    if (controlMode !== "legacy" && targets.some(d => agentCapable(d.id, "launch"))) await loadAppCatalog().catch(() => {}); // aktueller Stand, sonst der zuletzt geladene
    const form = programFields(targets), v = await formDialog({ title: "Programm starten", submit: "Programm starten", ...form });
    // Der Server prüft "app" gegen den Katalog und nutzt ihn beim Rückfall auf Veyon selbst; nur der freie Altweg sendet "application".
    return v && (v.app ? { app: v.app } : { application: v.application });
  }
  if (name === "webseite") {
    const url = el("input", { type: "url", required: true, maxLength: 2000, autocomplete: "off", placeholder: "https://…", pattern: "https?://\\S+", title: "Adresse mit http:// oder https://" });
    const v = await formDialog({ title: "Webseite öffnen", submit: "Seite öffnen", hint: "Bei aktiver Internetsperre öffnen sich nur freigegebene Seiten.", fields: [{ key: "url", label: "Adresse", control: url }] });
    return v && { url: v.url };
  }
  if (name === "sperren") { const note = $("#lock-text").value.trim(); return { seconds: Number($("#lock-seconds").value), ...(note ? { text: note } : {}) }; }
  if (name === "eingaben_sperren") return { seconds: Number($("#input-lock-seconds").value) };
  return {};
}

// ---------- Aktion senden ----------
function setBusy(name, on) {
  document.querySelectorAll('[data-action="' + name + '"]').forEach(b => { b.setAttribute("aria-disabled", String(on)); b.classList.toggle("busy", on); });
}
async function action(name) {
  const ids = selected();
  if (!ids.length) return message("Bitte mindestens ein Gerät auswählen.", true);
  const targets = selectedActiveDevices();
  if (CRITICAL[name]) return confirmCritical(name, targets);
  if (sending) return message("Die vorherige Aktion wird noch gesendet. Bitte kurz warten.", true);
  const params = await askAction(name, targets);
  if (!params) return;
  await sendAction({ action: name, device_ids: ids, ...params });
}
const postAction = data => api("/api/action", { method: "POST", body: JSON.stringify(data) });
async function sendAction(data) {
  if (sending) return message("Die vorherige Aktion wird noch gesendet. Bitte kurz warten.", true);
  sending = data.action; setBusy(sending, true);
  const view = showSending(data);
  try { acceptResponse(view, await postAction(data)); }
  catch (e) { if (jobView === view) { view.phase = "error"; view.error = e.message; renderJobView(); } message(e.message, true); }
  finally { setBusy(data.action, false); sending = ""; }
}

// ---------- Kritische Aktionen ----------
async function confirmCritical(name, targets, ctx = {}) {
  const cfg = CRITICAL[name];
  if (cfg.admin && !isAdmin()) return message("Neustart und Herunterfahren sind Administratoren vorbehalten.", true);
  if (sending) return message("Die vorherige Aktion wird noch gesendet. Bitte kurz warten.", true);
  const dialog = $("#critical-dialog"), token = {};
  criticalCtx = { name, targets, ctx, token };
  setText($("#critical-title"), cfg.title); setText($("#critical-warning"), cfg.warning);
  setText($("#critical-count"), "Betroffen: " + plural(targets.length, "Gerät", "Geräte"));
  $("#critical-list").replaceChildren(...targets.map(t => el("li", {}, text(t.name))));
  setText($("#critical-exam"), ""); $("#critical-exam").classList.add("hidden");
  $("#critical-force-row").classList.add("hidden"); $("#critical-force").checked = false;
  setText($("#critical-error"), ""); setText($("#critical-submit"), cfg.submit); $("#critical-submit").disabled = false;
  dialog.showModal();
  // Der Hinweis kommt nach dem Öffnen; die Entscheidung bleibt beim Server, der die Aktion bei laufender Prüfung ablehnt.
  try {
    const ids = new Set(targets.map(t => Number(t.id))), r = await api("/api/exams");
    if (criticalCtx && criticalCtx.token === token) {
      const hit = (r.exams || []).filter(x => x.status === "running" && (x.device_ids || []).some(id => ids.has(Number(id))));
      if (hit.length) examHint(hit.map(x => text(x.title)).join(", "));
    }
  } catch (e) { /* ohne Prüfungsliste bleibt nur die Serverablehnung */ }
}
function examHint(titles) {
  const note = $("#critical-exam");
  note.textContent = "Auf mindestens einem dieser Geräte läuft eine Prüfung (" + titles + "). " + (isAdmin()
    ? "Der Server lehnt die Aktion ab, solange Sie nicht „Trotzdem ausführen“ wählen."
    : "Der Server lehnt die Aktion ab, solange die Prüfung läuft. Nur Administratoren können das umgehen.");
  note.classList.remove("hidden");
  $("#critical-force-row").classList.toggle("hidden", !isAdmin());
}
$("#critical-cancel").addEventListener("click", () => $("#critical-dialog").close());
$("#critical-dialog").addEventListener("close", () => { criticalCtx = null; });
$("#critical-form").addEventListener("submit", async e => {
  e.preventDefault();
  const c = criticalCtx, dialog = $("#critical-dialog"), submit = $("#critical-submit");
  if (!c || sending) return;
  sending = c.name; submit.disabled = true; setText($("#critical-error"), "");
  const data = { action: c.name, device_ids: c.targets.map(t => Number(t.id)), confirm: true };
  if (isAdmin() && !$("#critical-force-row").classList.contains("hidden") && $("#critical-force").checked) data.force_exam = true;
  try {
    if (c.ctx.retries) {
      const view = c.ctx.view, failures = await sendRetries(view, c.ctx.retries, { confirm: true, ...(data.force_exam ? { force_exam: true } : {}) });
      if (failures.length) { view.notice = "Wiederholung über Veyon nicht möglich: " + failures.join("; "); if (failures.length === c.ctx.retries.length) throw Error(failures[0]); }
      dialog.close(); if (jobView === view) renderJobView();
    } else { const r = await postAction(data); dialog.close(); acceptResponse(showSending(data), r); }
  } catch (err) {
    if (!dialog.open) message(err.message, true);
    else {
      setText($("#critical-error"), err.message);
      if (isAdmin() && /Prüfung/i.test(err.message)) { $("#critical-force-row").classList.remove("hidden"); $("#critical-force").focus(); } else submit.focus();
    }
  } finally { sending = ""; submit.disabled = false; }
});

// ---------- Ergebnisansicht ----------
function deviceName(id) { const d = devices.find(v => Number(v.id) === Number(id)); return d ? text(d.name) : "Gerät " + id; }
function newView(data) {
  // Bestätigung und Prüfungsfreigabe gehören zur einzelnen Anfrage und werden bei einer Wiederholung neu abgefragt.
  const { action: name, device_ids: ids, via, retry_of, confirm, force_exam, ...params } = data;
  return { action: name, params, total: ids.length, phase: "sending", entries: new Map(), rows: new Map(), batches: new Set(), polling: false, paused: false, timedOut: false,
    error: "", notice: "", timer: null, controller: null, deadline: 0, hiddenAt: 0 };
}
function showSending(data) {
  stopJobs();
  jobView = newView(data); renderJobView();
  $("#job-panel").scrollIntoView({ block: "nearest" });
  return jobView;
}
// Der Server nennt bei Ablehnung vor dem Anlegen einen code (exam, internet-locked, agent-unsupported, limit, busy); offline erkennt das Dashboard am Gerätestatus.
function failureKind(e) {
  if (e.code === "agent-unsupported") return status.get(e.id) === false ? "offline" : "agentless";
  if (e.code) return "failed";
  return status.get(e.id) === false || /offline|nicht erreichbar/i.test(e.error) ? "offline" : "failed";
}
function makeEntry(x) {
  const e = { id: Number(x.id), name: deviceName(x.id), via: text(x.via), job: text(x.job), status: "", error: text(x.error), code: text(x.code), completion: null, executed: null, busy: false };
  if (e.via === "veyon") { e.job = ""; e.status = x.ok === true ? "success" : x.ok === false ? failureKind(e) : "unknown"; } // synchron: der Server hat den Veyon-Aufruf selbst bestätigt oder abgelehnt
  else if (e.job) e.status = STATUS_LABELS[x.status] ? x.status : "pending"; // ok:null heißt: Auftrag angelegt, Ergebnis offen
  else if (x.ok === true) e.status = "success";
  else e.status = x.ok === false ? failureKind(e) : "unknown";
  return e;
}
function acceptResponse(view, r) {
  if (!csrf || jobView !== view) return;
  view.phase = "results";
  for (const x of r.results || []) view.entries.set(Number(x.id), makeEntry(x));
  if (r.batch) view.batches.add(r.batch);
  startPolling(view);
}
function mergeResponse(view, r) {
  for (const x of r.results || []) view.entries.set(Number(x.id), makeEntry(x));
  if (r.batch) view.batches.add(r.batch);
  view.notice = "";
  startPolling(view);
}
const anyWaiting = view => [...view.entries.values()].some(e => WAITING.has(e.status));
// Nach success von Neustart/Herunterfahren meldet der Server erst später, ob das Gerät ausfiel und zurückkam; so lange weiterfragen.
const awaitingCompletion = view => [...view.entries.values()].some(e => e.job && e.status === "success" && FINAL_COMPLETION[view.action] && !FINAL_COMPLETION[view.action].includes(e.completion));
// Der Server erlaubt die Veyon-Wiederholung nur nach "nichts ausgeführt" (executed:false), Ablauf oder Abbruch, und nur einmal.
const canRetry = e => e.via === "agent" && !!e.job && (e.status === "expired" || e.status === "cancelled" || (e.status === "failed" && e.executed === false));
function startPolling(view) {
  clearTimeout(view.timer); view.controller && view.controller.abort();
  view.error = ""; view.timedOut = false; view.paused = false;
  if (!anyWaiting(view) && !awaitingCompletion(view)) { view.polling = false; return renderJobView(); }
  if (!view.batches.size) { for (const e of view.entries.values()) if (WAITING.has(e.status)) e.status = "unknown"; view.polling = false; return renderJobView(); }
  view.polling = true; view.deadline = Date.now() + JOBS.limit;
  renderJobView();
  if (document.hidden) { view.paused = true; view.hiddenAt = Date.now(); renderJobView(); } else scheduleJobs(view);
}
function scheduleJobs(view) { clearTimeout(view.timer); view.timer = setTimeout(() => pollJobs(view), JOBS.interval); }
function applyJobs(view, jobs) {
  const byId = new Map(jobs.map(j => [j.id, j]));
  for (const e of view.entries.values()) {
    const j = e.job && byId.get(e.job);
    if (!j) continue;
    e.status = STATUS_LABELS[j.status] ? j.status : "unknown";
    e.error = text(j.error); e.code = text(j.error_code); e.completion = j.completion || null; e.unconfirmed = j.unconfirmed === true; e.executed = typeof j.executed === "boolean" ? j.executed : null;
  }
}
async function pollJobs(view) {
  if (jobView !== view || !view.polling || !csrf) return;
  view.timer = null;
  if (document.hidden) { view.paused = true; view.hiddenAt = view.hiddenAt || Date.now(); return renderJobView(); }
  const control = view.controller = new AbortController();
  let allDone = true;
  try {
    for (const batch of view.batches) {
      const r = await api("/api/jobs?batch=" + encodeURIComponent(batch), { signal: control.signal });
      applyJobs(view, r.jobs || []); allDone = allDone && r.done === true;
    }
    view.error = "";
  } catch (e) {
    if (e.name === "AbortError" || jobView !== view) return;
    if (e.status === 401) { view.polling = false; view.error = "Die Sitzung ist abgelaufen. Bitte neu anmelden."; return renderJobView(); }
    view.error = "Status konnte nicht abgefragt werden: " + e.message + "."; allDone = false;
  }
  if (jobView !== view) return;
  if (allDone) for (const e of view.entries.values()) if (WAITING.has(e.status)) e.status = "unknown"; // der Server nennt den Auftrag abgeschlossen, meldet aber kein Ergebnis
  if (!view.error && (allDone || !anyWaiting(view)) && !awaitingCompletion(view)) view.polling = false;
  else if (Date.now() >= view.deadline) { view.polling = false; view.timedOut = true; }
  else scheduleJobs(view);
  renderJobView();
}
// Verstecktem Tab keine Anfragen schicken; die versteckte Zeit zählt nicht zur Beobachtungsdauer.
document.addEventListener("visibilitychange", () => {
  const view = jobView;
  if (!view || !view.polling) return;
  if (document.hidden) { clearTimeout(view.timer); view.controller && view.controller.abort(); view.paused = true; view.hiddenAt = Date.now(); }
  else if (view.paused) { view.paused = false; view.deadline += Date.now() - view.hiddenAt; view.hiddenAt = 0; pollJobs(view); }
  renderJobView();
});
function stopJobs() {
  if (!jobView) return;
  clearTimeout(jobView.timer); jobView.controller && jobView.controller.abort(); jobView.polling = false;
}
function resetJobs() {
  stopJobs(); jobView = null; criticalCtx = null; sending = ""; controlMode = controlAgent = appCatalog = null;
  if ($("#critical-dialog").open) $("#critical-dialog").close();
  $("#job-list").replaceChildren(); $("#job-panel").classList.add("hidden");
  if (typeof resetControlSettings === "function") resetControlSettings();
}

async function cancelJob(view, e) {
  if (e.busy) return;
  e.busy = true; renderJobView();
  try { await api("/api/jobs/" + encodeURIComponent(e.job) + "/cancel", { method: "POST", body: "{}" }); e.status = "cancelled"; e.error = ""; }
  catch (err) { e.error = "Abbrechen nicht möglich: " + err.message; }
  finally { e.busy = false; }
  if (jobView === view) { renderJobView(); startPolling(view); }
}
// Der Server nimmt die Wiederholung über Veyon nur für ein Gerät und einen Auftrag je Aufruf (retry_of); mehrere Geräte laufen nacheinander.
async function sendRetries(view, list, extra = {}) {
  const failures = [];
  for (const e of list) {
    try { mergeResponse(view, await postAction({ ...view.params, ...extra, action: view.action, device_ids: [e.id], via: "veyon", retry_of: e.job })); }
    catch (err) { failures.push(e.name + ": " + err.message); }
  }
  return failures;
}
async function retryViaVeyon(view, ids) {
  const list = ids.map(id => view.entries.get(id)).filter(e => e && !e.busy && canRetry(e));
  if (!list.length) return;
  if (CRITICAL[view.action]) return confirmCritical(view.action, list.map(e => ({ id: e.id, name: e.name })), { view, retries: list }); // erneut bestätigen, auch bei Wiederholung
  if (sending) return message("Die vorherige Aktion wird noch gesendet. Bitte kurz warten.", true);
  sending = view.action; list.forEach(e => { e.busy = true; }); renderJobView();
  try {
    const failures = await sendRetries(view, list);
    view.notice = failures.length ? "Wiederholung über Veyon nicht möglich: " + failures.join("; ") : "";
  } finally { list.forEach(e => { e.busy = false; }); sending = ""; if (jobView === view) { renderJobView(); } }
}

function categoryOf(view, e) {
  if (e.status === "running" && view.action === "nachricht" && view.params.confirm_read) return "confirm";
  if (e.status === "success" && e.unconfirmed) return "unconfirmed"; // C17-039: angezeigt, aber nach 10 Minuten nicht bestätigt
  return WAITING.has(e.status) ? "processing" : e.status;
}
function doneWord(view) { return view.action === "nachricht" ? (view.params.confirm_read ? "bestätigt" : "erfolgreich angezeigt") : DONE_WORDS[view.action] || "erfolgreich"; }
function summaryLine(view) {
  const n = view.entries.size, count = {};
  for (const e of view.entries.values()) { const k = categoryOf(view, e); count[k] = (count[k] || 0) + 1; }
  const part = {
    success: c => c + " " + doneWord(view), confirm: c => c + " angezeigt, " + (c === 1 ? "wartet" : "warten") + " auf Bestätigung",
    unconfirmed: c => c + " angezeigt, nicht bestätigt",
    processing: c => c + (c === 1 ? " wird" : " werden") + " verarbeitet", offline: c => plural(c, "Gerät", "Geräte") + " offline",
    agentless: c => plural(c, "Agent", "Agents") + " nicht verfügbar", failed: c => c + " fehlgeschlagen", expired: c => c + " abgelaufen",
    cancelled: c => c + " abgebrochen", unknown: c => c + " Ergebnis unklar"
  };
  const parts = PART_ORDER.filter(k => count[k]).map(k => part[k](count[k]));
  return ACTION_TITLES[view.action] + " an " + plural(n, "Gerät", "Geräte") + ": " + (parts.join(", ") || "keine Antwort des Servers");
}
function statusLabel(view, e) {
  const c = categoryOf(view, e);
  if (c === "confirm") return "angezeigt, wartet auf Bestätigung";
  if (c === "unconfirmed") return "angezeigt, nicht bestätigt";
  if (c === "offline") return "Gerät offline";
  if (c === "agentless") return "Agent nicht verfügbar";
  return e.status === "success" && !e.job ? "ausgeführt" : STATUS_LABELS[e.status]; // ohne Auftrag: der Server hat den Veyon-Aufruf selbst bestätigt
}
function completionText(view, e) {
  if (e.status !== "success" || !e.job) return "";
  const word = { neustarten: ["Neustart", "wird neu gestartet, offline", "neu gestartet, wieder erreichbar"], herunterfahren: ["Herunterfahren", "wird heruntergefahren, offline", "heruntergefahren, abgeschaltet"] }[view.action];
  if (!word) return e.completion ? text(e.completion) : "";
  if (e.completion === "offline") return word[1];
  if (e.completion === "unknown") return word[0] + " bestätigt, Verbleib des Geräts unklar";
  if (e.completion === "wieder erreichbar" || e.completion === "abgeschaltet") return word[2];
  return e.completion ? text(e.completion) : word[0] + " bestätigt, das Gerät wird beobachtet";
}
function detailText(view, e) {
  const own = e.status === "agentless" ? "" : e.error || REJECT_TEXTS[e.code] || "";
  const fallback = {
    pending: "Wartet darauf, dass der Agent den Auftrag abholt.",
    expired: "Nicht ausgeführt: Das Gerät hat den Auftrag nicht rechtzeitig abgeholt.",
    cancelled: "Nicht ausgeführt: abgebrochen, bevor das Gerät den Auftrag abholte.",
    unknown: "Zugestellt, aber ohne eindeutiges Ergebnis. Bitte am Gerät prüfen. Der Auftrag wird nicht automatisch wiederholt.",
    failed: e.executed === true ? "Der Agent meldet einen Fehler; die Aktion wurde möglicherweise teilweise ausgeführt. Keine Wiederholung über Veyon." : "Der Agent meldet einen Fehler.",
    offline: "Das Gerät ist nicht erreichbar.",
    agentless: "Der Agent ist nicht verbunden oder unterstützt die Aktion nicht. In der Betriebsart „Nur Agent“ wird Veyon nicht benutzt."
  }[e.status];
  return [own || fallback || "", completionText(view, e)].filter(Boolean).join(" · ");
}
function makeRow(view, e) {
  const name = el("strong", { className: "job-name" }), mark = el("span", { "aria-hidden": "true", className: "job-mark" }), label = el("span", { className: "job-label" });
  const via = el("span", { className: "job-via" }), detail = el("span", { className: "job-detail" });
  const cancel = el("button", { type: "button", className: "quiet small", onclick: () => cancelJob(view, view.entries.get(e.id)) }, "Abbrechen");
  const retry = el("button", { type: "button", className: "quiet small", onclick: () => retryViaVeyon(view, [e.id]) }, "Mit Veyon wiederholen");
  const li = el("li", { className: "job" }, name, el("span", { className: "job-status" }, mark, " ", label, " ", via), el("span", { className: "job-actions" }, cancel, retry), detail);
  return { li, name, mark, label, via, detail, cancel, retry };
}
function syncRows(view) {
  const list = $("#job-list");
  for (const [id, row] of view.rows) if (!view.entries.has(id)) { row.li.remove(); view.rows.delete(id); }
  for (const e of view.entries.values()) {
    let row = view.rows.get(e.id);
    if (!row) { row = makeRow(view, e); view.rows.set(e.id, row); list.append(row.li); }
    row.li.dataset.state = e.status; row.li.dataset.id = e.id;
    setText(row.name, e.name); setText(row.mark, STATUS_MARKS[e.status] || ""); setText(row.label, statusLabel(view, e));
    setText(row.via, e.via === "agent" ? "über Agent" : e.via === "veyon" ? "über Veyon" : "");
    setText(row.detail, detailText(view, e));
    row.cancel.classList.toggle("hidden", !(e.status === "pending" && e.job)); row.cancel.disabled = e.busy;
    row.cancel.setAttribute("aria-label", "Auftrag für " + e.name + " abbrechen");
    row.retry.classList.toggle("hidden", !canRetry(e)); row.retry.disabled = e.busy;
    row.retry.setAttribute("aria-label", "Auftrag für " + e.name + " mit Veyon wiederholen");
  }
}
function jobNote(view) {
  const parts = [];
  if (view.error) parts.push(view.error + (view.polling ? " Neuer Versuch folgt." : ""));
  if (view.notice) parts.push(view.notice);
  if (view.timedOut) parts.push("Ergebnis noch offen. Die Aufträge laufen weiter, Sie können später erneut nachsehen.");
  else if (view.paused) parts.push("Die Abfrage ruht, solange dieser Tab nicht sichtbar ist.");
  else if (view.polling && !view.error) parts.push("Der Status wird laufend abgefragt, höchstens " + Math.round(JOBS.limit / 1000) + " Sekunden lang.");
  return parts.join(" ");
}
function renderJobView() {
  const view = jobView, panel = $("#job-panel");
  panel.classList.toggle("hidden", !view);
  if (!view) return;
  const title = ACTION_TITLES[view.action], summary = $("#job-summary");
  summary.classList.toggle("error", view.phase === "error");
  setText(summary, view.phase === "sending" ? title + " an " + plural(view.total, "Gerät", "Geräte") + " wird gesendet …"
    : view.phase === "error" ? title + " konnte nicht gesendet werden: " + view.error : summaryLine(view));
  summary.setAttribute("aria-busy", String(view.phase === "sending"));
  setText($("#job-note"), view.phase === "results" ? jobNote(view) : "");
  const retryable = [...view.entries.values()].filter(e => canRetry(e) && !e.busy);
  $("#job-recheck").classList.toggle("hidden", view.phase !== "results" || view.polling || !(view.timedOut || view.error));
  $("#job-retry-all").classList.toggle("hidden", retryable.length < 2);
  $("#job-list").classList.toggle("hidden", view.phase !== "results" || !view.entries.size);
  if (view.phase === "results") syncRows(view); else { $("#job-list").replaceChildren(); view.rows.clear(); }
}
$("#job-close").addEventListener("click", () => { stopJobs(); jobView = null; renderJobView(); });
$("#job-recheck").addEventListener("click", () => { if (jobView) { jobView.notice = ""; startPolling(jobView); } });
$("#job-retry-all").addEventListener("click", () => {
  const view = jobView;
  if (view) retryViaVeyon(view, [...view.entries.values()].filter(canRetry).map(e => e.id));
});
