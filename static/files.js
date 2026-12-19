"use strict";
// Dateiverwaltung 0.17: Reiter Übertragungen | Materialbibliothek | Abgaben, Upload in Stücken mit Wiederaufnahme, Auftragsliste mit begrenztem Abruf.
// Verteilen und Einsammeln sind asynchron (202): der Auftrag erscheint in der Liste. Alle Servertexte werden nur als Text eingesetzt.
const FB = { tab: "transfers", limit: 100 * 1048576, limitLoaded: false, retries: 5, pollMs: 2000, pollMaxMs: 30000, backoffMs: n => Math.min(30000, 1000 * Math.pow(2, n - 1)) };
const FB_PENDING = "slmc-fb-pending";
const TR_ACTIVE = new Set(["queued", "running", "cancelling"]);

// ---------- Bausteine ----------
function fbBytes(v) {
  if (typeof v !== "number" || !isFinite(v) || v < 0) return "–";
  const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0, x = v;
  while (x >= 1024 && i < u.length - 1) { x /= 1024; i++; }
  return (i ? x.toFixed(1).replace(".", ",") : String(Math.round(x))) + "\u00a0" + u[i];
}
function fbTime(v) {
  let d = null;
  if (typeof v === "number" && v > 0) d = new Date(v > 1e11 ? v : v * 1000); else if (typeof v === "string" && v) d = new Date(v);
  return d && !isNaN(d) ? d.toLocaleString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "–";
}
function fbSay(textValue) { const n = $("#fb-live"); n.textContent = ""; setTimeout(() => { n.textContent = textValue; }, 30); }
function fbSleep(ms, signal) {
  return new Promise((ok, no) => {
    const t = setTimeout(ok, ms);
    if (signal) signal.addEventListener("abort", () => { clearTimeout(t); no(Object.assign(new Error("Abgebrochen"), { name: "AbortError" })); }, { once: true });
  });
}
// Bestätigung als Dialog (Escape und „Abbrechen“ verwerfen). extra: optionaler Knoten mit Einzelheiten.
function fbConfirm(title, body, okLabel, extra) {
  const d = $("#fb-confirm");
  $("#fb-confirm-title").textContent = title; $("#fb-confirm-text").textContent = body; $("#fb-confirm-ok").textContent = okLabel || "Ausführen";
  $("#fb-confirm-extra").replaceChildren(...(extra ? [extra] : []));
  d.returnValue = "";
  return new Promise(ok => { d.addEventListener("close", () => ok(d.returnValue === "ok"), { once: true }); d.showModal(); });
}
function fbChip(kind, mark, label) { return el("span", { className: "chip " + kind }, el("span", { "aria-hidden": "true" }, mark + " "), label); }
// Fokus nach dem Neuaufbau einer Liste zurückgeben (Schaltflächen tragen data-fk).
function fbKeepFocus(build) {
  const key = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.fk : null;
  build();
  if (key) { const n = document.querySelector('[data-fk="' + key + '"]'); if (n && n !== document.activeElement) n.focus(); }
}

// ---------- Upload in Stücken ----------
function fbPendingRead() { try { const l = JSON.parse(localStorage.getItem(FB_PENDING) || "[]"); return Array.isArray(l) ? l.filter(x => x && Date.now() - x.at < 86400000) : []; } catch (e) { return []; } }
function fbPendingWrite(list) { try { list.length ? localStorage.setItem(FB_PENDING, JSON.stringify(list)) : localStorage.removeItem(FB_PENDING); } catch (e) { /* Speicher gesperrt: der Hinweis nach einem Neustart entfällt */ } }
function fbPendingAdd(entry) { fbPendingWrite([...fbPendingRead().filter(x => x.id !== entry.id && !(x.name === entry.name && x.size === entry.size)), entry]); }
function fbPendingRemove(id) { fbPendingWrite(fbPendingRead().filter(x => x.id !== id)); fbPendingRender(); }
function fbPendingRender() {
  const box = $("#fb-pending"), list = fbPendingRead().filter(x => !fbActiveUploads.has(x.id));
  box.classList.toggle("hidden", !list.length);
  box.replaceChildren(...list.map(x => el("p", { className: "notice" },
    "Ein Upload von „" + x.name + "“ (" + fbBytes(x.size) + ") wurde unterbrochen. Datei erneut auswählen, um ihn an der gleichen Stelle fortzusetzen. ",
    el("button", { type: "button", className: "quiet small", "aria-label": "Unterbrochenen Upload von " + x.name + " verwerfen", onclick: async () => { try { await fetch("/api/uploads/" + encodeURIComponent(x.id), { method: "DELETE", headers: { "X-CSRF-Token": csrf } }); } catch (e) { /* Der Server räumt offene Uploads selbst nach Ablauf auf. */ } fbPendingRemove(x.id); } }, "Verwerfen"))));
}
const fbActiveUploads = new Set();
async function fbStorageLimit() {
  if (FB.limitLoaded) return; FB.limitLoaded = true;
  try { const r = await api("/api/storage"), v = r.settings && r.settings.file_max && r.settings.file_max.value; if (typeof v === "number" && v > 0) FB.limit = v; } catch (e) { /* Lehrkräfte dürfen /api/storage nicht lesen; es gilt die Standardgrenze */ }
  $("#drop-limit").textContent = fbBytes(FB.limit);
}
async function fbOffset(id, signal) {
  const r = await fetch("/api/uploads/" + encodeURIComponent(id), { method: "HEAD", headers: { "X-CSRF-Token": csrf }, signal });
  const n = Number(r.headers.get("X-Upload-Offset"));
  return r.ok && isFinite(n) && r.headers.get("X-Upload-Offset") !== null ? n : null;
}
// purpose: "transfer" (liefert file_id zum Verteilen) oder "library" (liefert upload_id für die Bibliothek). onState({phase,pct,text}).
async function fbUpload(file, opt) {
  const purpose = opt.purpose || "transfer", on = opt.onState || (() => {}), signal = opt.signal;
  await fbStorageLimit();
  if (file.size === 0) throw Object.assign(Error("„" + file.name + "“ ist leer und wird nicht übertragen."), { fatal: true });
  if (file.size > FB.limit) throw Object.assign(Error("„" + file.name + "“ ist mit " + fbBytes(file.size) + " zu groß. Erlaubt sind höchstens " + fbBytes(FB.limit) + " je Datei. Bitte eine kleinere Datei wählen oder die Datei verkleinern."), { fatal: true });
  on({ phase: "hash", pct: 0, text: "Prüfsumme wird berechnet … 0 %" });
  const sha = await SLSha256.file(file, { signal, onProgress: f => on({ phase: "hash", pct: Math.round(f * 100), text: "Prüfsumme wird berechnet … " + Math.round(f * 100) + " %" }) });
  const init = await api("/api/uploads", { method: "POST", body: JSON.stringify({ filename: file.name, size: file.size, sha256: sha, purpose }), signal });
  const id = init.id; let received = Number(init.received) || 0; const chunk = Math.max(65536, Number(init.chunk) || 8 * 1048576);
  fbActiveUploads.add(id); fbPendingAdd({ id, name: file.name, size: file.size, sha256: sha, purpose, at: Date.now() }); fbPendingRender();
  const pct = () => Math.round(received / file.size * 100);
  try {
    if (init.resumed) on({ phase: "send", pct: pct(), text: "Der Upload wird bei " + fbBytes(received) + " fortgesetzt." });
    let fails = 0, conflicts = 0, final = null;
    while (received < file.size) {
      const end = Math.min(received + chunk, file.size);
      try {
        const r = await fetch("/api/uploads/" + encodeURIComponent(id), { method: "PUT", signal, headers: { "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream", "Content-Range": "bytes " + received + "-" + (end - 1) + "/" + file.size }, body: file.slice(received, end) });
        let j = {}; try { j = await r.json(); } catch (e) { /* leere oder ungültige Antwort */ }
        if (r.status === 409 && typeof j.received === "number") {
          if (++conflicts > FB.retries) throw Error("Server und Browser sind sich über den Stand des Uploads nicht einig.");
          received = j.received; continue;
        }
        if (!r.ok) throw Object.assign(Error(j.error || "Upload fehlgeschlagen (HTTP " + r.status + ")"), { status: r.status });
        received = typeof j.received === "number" ? j.received : end; final = j; fails = 0; conflicts = 0;
        on({ phase: "send", pct: pct(), text: "Wird hochgeladen … " + pct() + " % (" + fbBytes(received) + " von " + fbBytes(file.size) + ")" });
      } catch (e) {
        if (e.name === "AbortError") throw e;
        if (e.status && e.status >= 400 && e.status < 500 && e.status !== 408 && e.status !== 429) throw Object.assign(e, { fatal: true });
        if (++fails > FB.retries) throw Object.assign(Error("Die Verbindung blieb nach " + FB.retries + " Versuchen unterbrochen (" + (e.message || "kein Netz") + "). Zum Fortsetzen die Datei erneut auswählen."), { resumable: true });
        const wait = FB.backoffMs(fails);
        on({ phase: "retry", pct: pct(), text: "Verbindung unterbrochen. Neuer Versuch " + fails + " von " + FB.retries + " in " + Math.ceil(wait / 1000) + " s …" });
        await fbSleep(wait, signal);
        try { const off = await fbOffset(id, signal); if (off !== null) received = off; } catch (e2) { if (e2.name === "AbortError") throw e2; }
      }
    }
    if (!final || (purpose === "transfer" && !final.file_id)) { try { final = Object.assign({}, final, await api("/api/uploads/" + encodeURIComponent(id), { signal })); } catch (e) { if (e.name === "AbortError") throw e; } }
    if (purpose === "transfer" && !final.file_id) throw Error("Der Server hat den Upload nicht abgeschlossen.");
    fbPendingRemove(id);
    return { uploadId: id, fileId: final.file_id, sha256: sha };
  } catch (e) {
    if (e.name === "AbortError" || e.fatal) { try { await fetch("/api/uploads/" + encodeURIComponent(id), { method: "DELETE", headers: { "X-CSRF-Token": csrf } }); } catch (e2) { /* siehe oben */ } fbPendingRemove(id); }
    throw e;
  } finally { fbActiveUploads.delete(id); }
}
function fbUploadMessage(e) { return e.name === "AbortError" ? "Der Upload wurde abgebrochen." : e.message || "Upload fehlgeschlagen"; }

// Liste der hochzuladenden Dateien (Reiter Übertragungen). uploaded (app.js) bleibt die gemeinsame Quelle für exam.js.
function renderUploads() {
  const list = $("#upload-list"); list.replaceChildren();
  for (const item of uploaded.values()) {
    item.nodes = { status: el("span", { className: "hint" }, item.status), prog: el("progress", { max: 100, value: item.pct || 0, "aria-label": "Fortschritt " + item.name }) };
    const li = el("li", { className: "fb-upload" }, el("span", { className: "fb-upname" }, item.name), item.nodes.status);
    if (item.busy) li.append(item.nodes.prog, el("button", { type: "button", className: "quiet small", "aria-label": "Upload von " + item.name + " abbrechen", onclick: () => item.abort && item.abort.abort() }, "Abbrechen"));
    list.append(li);
  }
}
function fbPaint(item) { if (item.nodes) { item.nodes.status.textContent = item.status; item.nodes.prog.value = item.pct || 0; } }
async function receiveFiles(files) {
  for (const file of Array.from(files)) {
    const prev = uploaded.get(file.name); if (prev && prev.busy) continue;
    const item = { name: file.name, status: "wartet …", busy: true, pct: 0, abort: new AbortController() };
    uploaded.set(file.name, item); renderUploads();
    try {
      const r = await fbUpload(file, { purpose: "transfer", signal: item.abort.signal, onState: s => { item.status = s.text; if (s.pct != null) item.pct = s.pct; fbPaint(item); } });
      item.id = r.fileId; item.status = "bereit (" + fbBytes(file.size) + ")"; item.pct = 100; fbSay(file.name + " ist hochgeladen.");
    } catch (e) { item.status = "Fehler: " + fbUploadMessage(e); message(fbUploadMessage(e), true); fbSay(item.status); }
    item.busy = false; renderUploads();
  }
}

// ---------- Aufträge ----------
let trItems = [], trDetail = new Map(), trOpen = new Set(), trState = "idle", trError = "", trTimer = null, trFails = 0, trSeq = 0, trControl = null, trKnown = new Map(), trSig = new Map(), trBusy = new Set();
const TR_STATES = {
  queued: ["off", "…", "Wartend"], running: ["info", "▶", "In Bearbeitung"], cancelling: ["warn", "…", "Wird abgebrochen"], done: ["ok", "✓", "Erfolgreich"], partial: ["warn", "▲", "Teilweise erfolgreich"],
  failed: ["bad", "✕", "Fehlgeschlagen"], cancelled: ["off", "⊘", "Abgebrochen"], expired: ["off", "⊘", "Abgelaufen"], unknown: ["warn", "?", "Unbekannter Ausführungszustand"]
};
const TR_ITEM_STATES = { pending: ["off", "…", "Wartet"], running: ["info", "▶", "Läuft"], ok: ["ok", "✓", "Erfolgreich"], failed: ["bad", "✕", "Fehlgeschlagen"], mismatch: ["bad", "≠", "Prüfsumme weicht ab"], cancelled: ["off", "⊘", "Abgebrochen"], unknown: ["warn", "?", "Unklar"] };
const trKind = t => /collect/.test(t.kind || "") ? "Abgaben einsammeln" : /distribut|verteil/.test(t.kind || "") ? "Dateien verteilen" : "Übertragung";
function trStateInfo(t) {
  const s = TR_STATES[t.state] || ["off", "?", String(t.state || "unbekannt")];
  return t.state === "running" && !t.bytes_done && !t.items_done ? ["info", "▶", "In Vorbereitung"] : s;
}
function trPercent(t) { return t.bytes_total > 0 ? Math.min(100, Math.round(t.bytes_done / t.bytes_total * 100)) : t.items_total > 0 ? Math.round((t.items_done || 0) / t.items_total * 100) : (t.finished ? 100 : 0); }
const trActive = () => trItems.some(t => TR_ACTIVE.has(t.state));
// Abruf nur bei sichtbarer Ansicht, sichtbarem Tab und einem der beiden Reiter, die Aufträge zeigen.
const trWanted = () => !!csrf && currentView === "files" && !document.hidden && FB.tab !== "library";
function trStop() { clearTimeout(trTimer); trTimer = null; trSeq++; if (trControl) trControl.abort(); trControl = null; }
function trSchedule(ms) { clearTimeout(trTimer); trTimer = null; if (trWanted() && (trActive() || trState === "error")) trTimer = setTimeout(trLoad, ms); }
async function trFetchDetail(id, signal) { try { trDetail.set(id, await api("/api/transfers/" + encodeURIComponent(id), { signal })); return true; } catch (e) { if (e.name === "AbortError") throw e; return false; } }
async function trLoad() {
  if (!trWanted()) return;
  clearTimeout(trTimer); trTimer = null; if (trControl) trControl.abort();
  const control = trControl = new AbortController(), seq = ++trSeq;
  if (!trItems.length && trState !== "ready") { trState = "loading"; trRender(); }
  try {
    const list = (await api("/api/transfers", { signal: control.signal })).transfers || [];
    if (seq !== trSeq) return;
    let budget = 6;
    for (const t of list) {
      if (Array.isArray(t.results)) { trDetail.set(t.id, t); continue; }
      const cached = trDetail.get(t.id), stale = !cached || cached.state !== t.state || TR_ACTIVE.has(t.state);
      if (budget > 0 && stale && (TR_ACTIVE.has(t.state) || trOpen.has(t.id))) { budget--; await trFetchDetail(t.id, control.signal); if (seq !== trSeq) return; }
    }
    for (const t of list) { const was = trKnown.get(t.id); if (was && was !== t.state && !TR_ACTIVE.has(t.state)) fbSay(trKind(t) + ": " + (TR_STATES[t.state] || [0, 0, t.state])[2] + "."); trKnown.set(t.id, t.state); }
    trItems = list; trState = "ready"; trError = ""; trFails = 0;
    for (const id of [...trDetail.keys()]) if (!list.some(t => t.id === id)) trDetail.delete(id);
  } catch (e) {
    if (e.name === "AbortError" || seq !== trSeq) return;
    trFails++; trError = (e instanceof TypeError ? "Der Server ist nicht erreichbar." : e.message || "Unbekannter Fehler") + " Neuer Versuch folgt automatisch."; if (!trItems.length) trState = "error";
  } finally { if (trControl === control) trControl = null; }
  trRender();
  trSchedule(trFails ? Math.min(FB.pollMaxMs, FB.pollMs * Math.pow(2, Math.min(trFails, 4))) : FB.pollMs);
}
const trKick = () => { trFails = 0; return trLoad(); };

function trItemRow(r) {
  const [kind, mark, label] = TR_ITEM_STATES[r.state] || ["off", "?", String(r.state || "–")], size = r.size || 0;
  const cause = r.error || (r.state === "failed" || r.state === "mismatch" ? "Ursache nicht gemeldet" : "");
  return el("tr", {}, el("th", { scope: "row" }, text(r.name || "Gerät " + r.id)), el("td", { className: "mono fb-file" }, text(r.file || "–")), el("td", {}, fbChip(kind, mark, label)),
    el("td", { className: "num" }, el("progress", { max: Math.max(size, 1), value: Math.min(r.bytes_done || 0, Math.max(size, 1)), "aria-label": "Fortschritt " + text(r.name || r.id) }), " " + fbBytes(r.bytes_done || 0) + " von " + fbBytes(size)),
    el("td", {}, cause ? text(cause) : "", r.error_code ? el("span", { className: "mono fb-code" }, " (" + text(r.error_code) + ")") : "", r.verification ? el("span", { className: "hint" }, " Prüfung: " + text(r.verification)) : ""));
}
function trRetryable(t) { return ["partial", "failed", "cancelled", "unknown"].includes(t.state) && (!trDetail.has(t.id) || (trDetail.get(t.id).results || []).some(r => r.state !== "ok")); }
function trCard(t) {
  const d = trDetail.get(t.id) || {}, [kind, mark, label] = trStateInfo(t), open = trOpen.has(t.id), results = d.results || [], busy = trBusy.has(t.id);
  const head = el("div", { className: "tr-head" }, el("h3", {}, trKind(t), el("span", { className: "mono tr-id" }, " " + String(t.id).slice(0, 8))), fbChip(kind, mark, label));
  const pct = trPercent(t);
  const prog = el("p", { className: "tr-prog" }, el("progress", { max: 100, value: pct, "aria-label": trKind(t) + " Fortschritt" }),
    el("span", { className: "num" }, pct + " % · " + (t.items_done || 0) + " von " + (t.items_total || 0) + " Teilaufträgen" + (t.bytes_total ? " · " + fbBytes(t.bytes_done || 0) + " von " + fbBytes(t.bytes_total) : "")));
  const when = el("p", { className: "hint" }, "Erstellt " + fbTime(t.created_at) + (t.started_at ? " · gestartet " + fbTime(t.started_at) : "") + (t.finished_at ? " · beendet " + fbTime(t.finished_at) : "") + (t.owner ? " · Besitzer: " + text(t.owner) : "") + (t.retry_of ? " · Wiederholung von " + String(t.retry_of).slice(0, 8) : ""));
  const card = el("li", { className: "tr", "data-state": t.state }, head, prog, when);
  if (t.state === "unknown") card.append(el("p", { className: "notice", role: "note" }, "Der Server wurde während der Ausführung neu gestartet. Ob die Dateien angekommen sind, ist unklar. Der Auftrag wird nicht automatisch wiederholt. Prüfen Sie die Geräte und wiederholen Sie ihn bei Bedarf von Hand."));
  if (t.error || t.error_code) card.append(el("p", { className: "state error" }, text(t.error || "Fehlgeschlagen") + (t.error_code ? " (" + text(t.error_code) + ")" : "")));
  const actions = el("div", { className: "tr-actions" }, el("button", { type: "button", className: "quiet small", "aria-expanded": String(open), "data-fk": t.id + ":open", onclick: () => trToggle(t.id) }, open ? "Geräte ausblenden" : "Geräte anzeigen"));
  if (t.state === "queued" || t.state === "running") actions.append(el("button", { type: "button", className: "quiet small danger-text", "data-fk": t.id + ":cancel", disabled: busy, onclick: () => trCancel(t) }, "Abbrechen"));
  if (t.state === "cancelling") actions.append(el("button", { type: "button", className: "quiet small", disabled: true }, "Wird abgebrochen …"));
  if (trRetryable(t)) actions.append(el("button", { type: "button", className: "small", "data-fk": t.id + ":retry", disabled: busy, onclick: () => trRetry(t) }, "Fehlgeschlagene wiederholen"));
  if (t.download && ["done", "partial"].includes(t.state)) actions.append(el("a", { href: t.download, className: "fb-btn", "data-fk": t.id + ":dl" }, "ZIP-Archiv herunterladen"));
  card.append(actions);
  if (open) card.append(!results.length ? el("p", { className: "state " + (trDetail.has(t.id) ? "empty" : "loading"), role: "status" }, trDetail.has(t.id) ? "Keine Teilaufträge gemeldet." : "Teilaufträge werden geladen …")
    : el("div", { className: "table-wrap" }, el("table", { className: "grid-table fb-table" }, el("caption", { className: "sr-only" }, "Teilaufträge je Gerät"),
      el("thead", {}, el("tr", {}, ...["Gerät", "Datei", "Status", "Datenmenge", "Hinweis"].map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...results.map(trItemRow)))));
  return card;
}
function trToggle(id) { if (trOpen.has(id)) trOpen.delete(id); else { trOpen.add(id); if (!trDetail.has(id)) trFetchDetail(id).then(trRender); } trRender(); }
async function trCancel(t) {
  const ok = await fbConfirm("Auftrag abbrechen?", "Bereits übertragene Dateien bleiben auf den Geräten. Laufende Teilaufträge werden an der nächsten Grenze beendet.", "Auftrag abbrechen");
  if (!ok) return;
  trBusy.add(t.id); trRender();
  try { await api("/api/transfers/" + encodeURIComponent(t.id) + "/cancel", { method: "POST", body: "{}" }); fbSay("Der Auftrag wird abgebrochen."); }
  catch (e) { message(e.message, true); } finally { trBusy.delete(t.id); trKick(); }
}
async function trRetry(t) {
  trBusy.add(t.id); trRender();
  try { await api("/api/transfers/" + encodeURIComponent(t.id) + "/retry", { method: "POST", body: "{}" }); message("Offene Teilaufträge werden erneut eingereiht."); fbSay("Offene Teilaufträge werden erneut eingereiht."); }
  catch (e) { message(e.message, true); } finally { trBusy.delete(t.id); trKick(); }
}
function trRender() {
  fbKeepFocus(() => {
    const box = $("#tr-list"), stand = $("#tr-stand"), mine = trItems;
    stand.textContent = trState === "ready" ? (trActive() ? "Aktive Aufträge werden alle " + FB.pollMs / 1000 + " Sekunden aktualisiert." : "Keine aktiven Aufträge, der Abruf ruht.") : "";
    if (trError) { $("#tr-error").textContent = (trItems.length ? "Aktualisierung fehlgeschlagen: " : "") + trError; $("#tr-error").classList.remove("hidden"); } else $("#tr-error").classList.add("hidden");
    if (trState === "loading") stateLine(box, "loading", "Aufträge werden geladen …");
    else if (trState === "error" && !trItems.length) box.replaceChildren();
    else if (!mine.length) stateLine(box, "empty", "Noch keine Übertragung. Dateien oben hochladen, Geräte auswählen und „An ausgewählte Geräte verteilen“ wählen. Der Auftrag erscheint dann hier.");
    else {
      const ordered = [...mine].sort((a, b) => (TR_ACTIVE.has(b.state) - TR_ACTIVE.has(a.state)) || (b.created_at || 0) - (a.created_at || 0)).slice(0, 50);
      let ul = box.querySelector("ul.tr-list"); if (!ul) { ul = el("ul", { className: "tr-list", "aria-label": "Übertragungsaufträge" }); box.replaceChildren(ul); }
      const keep = new Map([...ul.children].map(n => [n.dataset.id, n]));
      const nodes = ordered.map(t => {
        const sig = JSON.stringify([t, trDetail.get(t.id), trOpen.has(t.id), trBusy.has(t.id)]);
        let n = keep.get(t.id);
        if (!n || trSig.get(t.id) !== sig) { n = trCard(t); n.dataset.id = t.id; trSig.set(t.id, sig); }
        return n;
      });
      ul.replaceChildren(...nodes);
    }
    fbRenderSubs();
  });
}
function fbRenderSubs() {
  const box = $("#sub-list"), subs = trItems.filter(t => /collect/.test(t.kind || ""));
  if (trState === "loading") return stateLine(box, "loading", "Archive werden geladen …");
  if (!subs.length) return stateLine(box, "empty", "Noch kein Archiv. Geräte auswählen und „Abgaben einsammeln“ wählen; das ZIP-Archiv erscheint hier, sobald der Auftrag fertig ist.");
  const rows = [...subs].sort((a, b) => (b.created_at || 0) - (a.created_at || 0)).slice(0, 30).map(t => {
    const [kind, mark, label] = trStateInfo(t);
    return el("tr", {}, el("th", { scope: "row", className: "mono" }, fbTime(t.created_at)), el("td", {}, fbChip(kind, mark, label)), el("td", { className: "num" }, (t.items_done || 0) + " von " + (t.items_total || 0)), el("td", { className: "num" }, fbBytes(t.bytes_total || t.bytes_done)),
      el("td", {}, t.download && ["done", "partial"].includes(t.state) ? el("a", { href: t.download, className: "fb-btn" }, "ZIP-Archiv herunterladen") : "", t.state === "unknown" ? "Nicht automatisch wiederholt" : ""));
  });
  box.replaceChildren(el("div", { className: "table-wrap" }, el("table", { className: "grid-table fb-table" }, el("caption", { className: "sr-only" }, "Eingesammelte Archive"),
    el("thead", {}, el("tr", {}, ...["Erstellt", "Status", "Geräte", "Datenmenge", "Archiv"].map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...rows))));
}

// ---------- Verteilen und Einsammeln ----------
async function distribute() {
  const ids = selected(), ready = [...uploaded.values()].filter(x => x.id);
  if (!ids.length) return message("Bitte mindestens ein Gerät auswählen.", true);
  if (!ready.length) return message("Bitte zuerst mindestens eine Datei hochladen.", true);
  const button = $("#distribute-files"); button.disabled = true; let queued = 0;
  try {
    for (const file of ready) { await api("/api/files/distribute", { method: "POST", body: JSON.stringify({ file_id: file.id, device_ids: ids }) }); file.status = "Auftrag eingereiht"; queued++; renderUploads(); }
    message(queued + (queued === 1 ? " Auftrag eingereiht" : " Aufträge eingereiht") + ". Der Fortschritt steht in der Liste.");
  } catch (e) { message(e.message, true); } finally { button.disabled = false; if (queued) { fbSay(queued + " Übertragungsaufträge eingereiht."); trKick(); } }
}
async function collect() {
  const ids = selected(); if (!ids.length) return message("Bitte mindestens ein Gerät auswählen.", true);
  const button = $("#collect-files"), box = $("#collection-result"); button.disabled = true; box.replaceChildren();
  try {
    const r = await api("/api/files/collect", { method: "POST", body: JSON.stringify({ device_ids: ids }) });
    box.replaceChildren(el("p", { className: "success" }, "Einsammeln eingereiht (Auftrag " + String(r.id).slice(0, 8) + "). Das Archiv erscheint unten, sobald der Auftrag fertig ist. Originale bleiben auf den Schülergeräten."));
    message("Einsammeln eingereiht"); fbSay("Einsammeln eingereiht."); trKick();
  } catch (e) { message(e.message, true); box.replaceChildren(el("p", { className: "error", role: "alert" }, e.message)); } finally { button.disabled = false; }
}

// ---------- Reiter ----------
function fbTab(name) {
  FB.tab = name;
  for (const n of ["transfers", "library", "submissions"]) { $("#fb-" + n).classList.toggle("hidden", n !== name); const b = document.querySelector('#fb-tabs [data-fbpane="' + n + '"]'); if (n === name) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); }
  if (name === "library") { trStop(); if (typeof libEnter === "function") libEnter(); } else { if (typeof libLeave === "function") libLeave(); trKick(); }
}
function showFiles(view) {
  if (view !== "files") { trStop(); return; }
  fbStorageLimit(); fbPendingRender(); fbTab(FB.tab);
}
function resetFiles() {
  trStop(); trItems = []; trDetail.clear(); trOpen.clear(); trKnown.clear(); trSig.clear(); trBusy.clear(); trState = "idle"; trError = ""; trFails = 0;
  FB.tab = "transfers"; FB.limitLoaded = false; FB.limit = 100 * 1048576; try { localStorage.removeItem(FB_PENDING); } catch (e) { /* ohne Speicher nichts zu entfernen */ }
  for (const id of ["tr-list", "sub-list", "upload-list", "collection-result", "fb-pending"]) $("#" + id).replaceChildren();
  if (typeof libReset === "function") libReset();
}
document.querySelectorAll("#fb-tabs [data-fbpane]").forEach(b => b.addEventListener("click", () => fbTab(b.dataset.fbpane)));
document.addEventListener("visibilitychange", () => { if (document.hidden) { clearTimeout(trTimer); trTimer = null; if (trControl) trControl.abort(); trControl = null; trSeq++; } else if (trWanted()) trKick(); });
$("#tr-reload").addEventListener("click", trKick);
$("#upload-files").addEventListener("change", e => { const files = Array.from(e.target.files); e.target.value = ""; receiveFiles(files); });
$("#distribute-files").addEventListener("click", distribute);
$("#collect-files").addEventListener("click", collect);
const fbZone = $("#drop-zone");
["dragenter", "dragover"].forEach(type => fbZone.addEventListener(type, e => { e.preventDefault(); fbZone.classList.add("dragging"); }));
["dragleave", "drop"].forEach(type => fbZone.addEventListener(type, e => { e.preventDefault(); fbZone.classList.remove("dragging"); }));
fbZone.addEventListener("drop", e => receiveFiles(e.dataTransfer.files));
