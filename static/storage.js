"use strict";
// Speicher und Aufbewahrung (nur Administratoren; die API erzwingt die Rolle zusätzlich): Verbrauch, Fristen, Einstellungen, ablaufende und geschützte Dateien, Löschprotokoll, Bereinigung mit Trockenlauf.
let stState = "idle", stData = null, stRet = null, stDel = [], stSeq = 0, stPreview = null;
const ST_CATEGORIES = { uploads: "Hochgeladene Dateien", collections: "Eingesammelte Abgaben", exams: "Prüfungsabgaben", library: "Materialbibliothek", partial: "Unvollständige Uploads", upload_sessions: "Upload-Sitzungen", leftover: "Reste ohne Zuordnung" };
const ST_REASONS = { retention: "Aufbewahrungsfrist", user: "Benutzer", admin: "Administrator", expired: "Abgelaufen", orphan: "Ohne Zuordnung", abort: "Abgebrochen" };
// Einstellung → [Bezeichnung, Einheit]. Größen kommen in Byte vom Server und werden in MB (1024 × 1024 Byte) bearbeitet.
const ST_SETTINGS = {
  library_total: ["Gesamtgröße der Materialbibliothek", "MB"], library_per_owner: ["Platz je Lehrkraft in der Bibliothek", "MB"], uploads_open_max: ["Gleichzeitig offene Uploads je Benutzer", ""],
  lanes: ["Übertragungsplätze insgesamt", ""], lanes_exam_reserved: ["Davon für Prüfungen reserviert", ""], chunk: ["Größe eines Upload-Stücks", "MB"], file_max: ["Größte erlaubte Dateigröße", "MB"],
  reserve_pct: ["Freizuhaltender Speicher", "%"], reserve_min: ["Mindestens freizuhaltender Speicher", "MB"], upload_ttl: ["Offene Uploads verfallen nach", "Sekunden"]
};
const ST_MB = new Set(["library_total", "library_per_owner", "chunk", "file_max", "reserve_min"]);
const RET_LABELS = { uploads_days: "Hochgeladene Dateien", collections_days: "Eingesammelte Abgaben", exams_days: "Prüfungsabgaben" };
const stCat = c => ST_CATEGORIES[c] || text(c);

function stRender() {
  const root = $("#st-body"), status = $("#st-status");
  if (stState === "loading") { status.textContent = "Wird geladen …"; return stateLine(root, "loading", "Speicherdaten werden geladen …"); }
  if (stState.startsWith("error:")) { status.textContent = ""; return stateLine(root, "error", "Speicherdaten konnten nicht geladen werden: " + stState.slice(6)); }
  if (stState !== "ready") return;
  status.textContent = "";
  root.replaceChildren(stUsage(), stRetention(), stSettings(), stExpiring(), stProtected(), stDeletions(), stCleanup());
}
const stPanel = (id, title, ...kids) => el("article", { className: "panel st-panel", "aria-labelledby": "st-h-" + id }, el("h2", { id: "st-h-" + id }, title), ...kids);
function stUsage() {
  const u = (stData && stData.usage) || {}, total = u.total_bytes || 0;
  const rows = ["uploads", "collections", "exams", "library", "partial"].map(k => el("li", {}, el("span", {}, stCat(k)), total > 0 ? el("progress", { max: total, value: Math.min(u[k] || 0, total), "aria-label": stCat(k) + ": " + fbBytes(u[k]) }) : "", el("span", { className: "num" }, fbBytes(u[k]))));
  return stPanel("usage", "Speicherverbrauch nach Kategorie", el("ul", { className: "lib-usage-list" }, ...rows),
    el("dl", { className: "lib-facts" }, ...[["Frei", fbBytes(u.free_bytes)], ["Reserviert für laufende Aufträge", fbBytes(u.reserved_bytes)], ["Datenträger gesamt", fbBytes(u.total_bytes)]].map(([k, v]) => el("div", {}, el("dt", {}, k), el("dd", { className: "num" }, v)))));
}
function stNumberField(id, label, value, min, max, unit, help) {
  return el("label", { className: "st-field" }, el("span", {}, label + (unit ? " (" + unit + ")" : "")), el("input", { id, type: "number", min, max, value, className: "mono", required: true, "aria-describedby": id + "-h" }), el("small", { id: id + "-h", className: "hint" }, help));
}
function stRetention() {
  const r = stRet || {}, editable = r.editable !== false;
  const form = el("form", { id: "st-ret-form", className: "form-fields eg-form" }, el("p", { className: "hint" }, "Nach Ablauf der Frist werden Dateien dieser Kategorie bei der Bereinigung gelöscht. Zulässig sind " + r.min_days + " bis " + r.max_days + " Tage."),
    ...Object.keys(RET_LABELS).map(k => stNumberField("st-ret-" + k, RET_LABELS[k], r[k], r.min_days, r.max_days, "Tage", "Standard: " + (r.defaults ? r.defaults[k] : "–") + " Tage")),
    el("div", { className: "form-row" }, el("button", { id: "st-ret-save", disabled: !editable }, "Fristen speichern"), el("output", { id: "st-ret-msg", className: "save-result", role: "status" })),
    r.last_run ? el("p", { className: "hint" }, "Letzte automatische Bereinigung: " + fbTime(r.last_run)) : el("p", { className: "hint" }, "Noch keine automatische Bereinigung gelaufen."));
  form.addEventListener("submit", async e => {
    e.preventDefault(); const msg = $("#st-ret-msg"), b = $("#st-ret-save"); b.disabled = true; msg.className = "save-result"; msg.textContent = "";
    try { const body = {}; for (const k of Object.keys(RET_LABELS)) body[k] = Number($("#st-ret-" + k).value); stRet = Object.assign({}, stRet, await api("/api/retention", { method: "PUT", body: JSON.stringify(body) })); msg.textContent = "Fristen gespeichert."; fbSay("Fristen gespeichert."); }
    catch (err) { msg.className = "save-result error"; msg.textContent = "Nicht gespeichert: " + err.message; } finally { b.disabled = !editable; }
  });
  return stPanel("ret", "Aufbewahrungsfristen", form);
}
function stSettings() {
  const s = (stData && stData.settings) || {}, keys = Object.keys(s);
  const div = k => ST_MB.has(k) ? 1048576 : 1, label = k => (ST_SETTINGS[k] || [k, ""]), conv = (k, v) => Math.round(v / div(k) * 100) / 100;
  const form = el("form", { id: "st-set-form", className: "form-fields eg-form" }, el("p", { className: "hint" }, "Quoten und Grenzen für Uploads, Bibliothek und Übertragungsplätze. Jeder Wert hat einen zulässigen Bereich."),
    ...keys.map(k => stNumberField("st-set-" + k, label(k)[0], conv(k, s[k].value), conv(k, s[k].min), conv(k, s[k].max), label(k)[1], "Standard: " + conv(k, s[k].default) + " " + label(k)[1] + " · erlaubt " + conv(k, s[k].min) + " bis " + conv(k, s[k].max))),
    el("div", { className: "form-row" }, el("button", { id: "st-set-save" }, "Einstellungen speichern"), el("output", { id: "st-set-msg", className: "save-result", role: "status" })));
  form.addEventListener("submit", async e => {
    e.preventDefault(); const msg = $("#st-set-msg"), b = $("#st-set-save"); b.disabled = true; msg.className = "save-result"; msg.textContent = "";
    try {
      const changed = {}; for (const k of keys) { const v = Math.round(Number($("#st-set-" + k).value) * div(k)); if (v !== s[k].value) changed[k] = v; }
      if (!Object.keys(changed).length) { msg.textContent = "Keine Änderung."; return; }
      await api("/api/storage/settings", { method: "PUT", body: JSON.stringify({ settings: changed }) });
      msg.textContent = "Gespeichert."; fbSay("Einstellungen gespeichert."); stLoad();
    } catch (err) { msg.className = "save-result error"; msg.textContent = "Nicht gespeichert: " + err.message; } finally { b.disabled = false; }
  });
  return stPanel("set", "Quoten und Einstellungen", keys.length ? form : el("p", { className: "state empty" }, "Der Server meldet keine Einstellungen."));
}
function stTable(caption, heads, rows, empty) {
  if (!rows.length) return el("p", { className: "state empty" }, empty);
  return el("div", { className: "table-wrap" }, el("table", { className: "grid-table fb-table" }, el("caption", { className: "sr-only" }, caption), el("thead", {}, el("tr", {}, ...heads.map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...rows)));
}
function stExpiring() {
  const list = (stData && stData.expiring) || [], rows = list.map(x => el("tr", {},
    el("th", { scope: "row" }, text(x.exam_title || x.title || x.name || ""), el("span", { className: "mono fb-code" }, " " + String(x.id || "").slice(0, 12))), el("td", {}, stCat(x.category)), el("td", { className: "num" }, fbBytes(x.size)),
    el("td", {}, x.expired ? fbChip("bad", "✕", "Abgelaufen") : fbChip("warn", "▲", "Läuft ab"), " " + fbTime(x.expires_at)),
    el("td", {}, x.blocked_until_downloaded ? "Wird erst nach dem Herunterladen des Archivs gelöscht." : "")));
  return stPanel("exp", "Bald ablaufende Dateien", el("p", { className: "hint" }, "Dateien, deren Frist abgelaufen ist oder in den nächsten Tagen abläuft."),
    stTable("Bald ablaufende Dateien", ["Objekt", "Kategorie", "Größe", "Frist", "Hinweis"], rows, "Nichts läuft in den nächsten Tagen ab."),
    el("p", {}, el("a", { href: "/api/retention/expiring?format=csv", className: "fb-btn", download: "ablaufende-dateien.csv" }, "Liste als CSV exportieren")));
}
function stProtected() {
  const list = (stData && stData.protected_exams) || [], rows = list.map(x => el("tr", {}, el("th", { scope: "row" }, text(x.title || x.exam_title || x.name || x.id || x.exam || "–")), el("td", { className: "mono" }, String(x.archive_id || x.id || "–").slice(0, 16)), el("td", {}, text(x.reason || x.state || "Noch nicht heruntergeladen oder bestätigt"))));
  return stPanel("prot", "Geschützte Prüfungsabgaben", el("p", { className: "hint" }, "Diese Prüfungsabgaben werden trotz abgelaufener Frist nicht gelöscht, bis das Archiv gesichert ist."), stTable("Geschützte Prüfungsabgaben", ["Prüfung", "Archiv", "Grund"], rows, "Keine Prüfungsabgabe ist zurzeit geschützt."));
}
function stDeletions() {
  const rows = stDel.slice(0, 200).map(x => el("tr", {}, el("th", { scope: "row", className: "mono" }, fbTime(x.at)), el("td", {}, text(x.actor)), el("td", {}, stCat(x.category)), el("td", { className: "num" }, String(x.count == null ? "–" : x.count)), el("td", { className: "num" }, fbBytes(x.bytes)),
    el("td", {}, ST_REASONS[x.reason] || text(x.reason || "–")), el("td", {}, x.dry_run ? "Trockenlauf" : "Gelöscht")));
  return stPanel("del", "Löschprotokoll", stTable("Löschprotokoll", ["Zeitpunkt", "Ausgelöst von", "Kategorie", "Anzahl", "Datenmenge", "Grund", "Art"], rows, "Es wurde noch nichts gelöscht."));
}
function stSummary(r) {
  const dl = el("dl", { className: "lib-facts" });
  for (const [k, v] of Object.entries(r || {})) {
    if (v === null || typeof v === "object") continue;
    const label = ST_CATEGORIES[k] || ({ count: "Anzahl", bytes: "Datenmenge", dry_run: "Trockenlauf", deleted: "Gelöscht", files: "Dateien" }[k]) || k;
    dl.append(el("div", {}, el("dt", {}, label), el("dd", { className: "num" }, /bytes$/.test(k) ? fbBytes(v) : typeof v === "boolean" ? (v ? "ja" : "nein") : text(v))));
  }
  for (const [k, v] of Object.entries(r || {})) if (v && typeof v === "object") {
    const n = Array.isArray(v) ? v.length : Object.keys(v).length; dl.append(el("div", {}, el("dt", {}, ST_CATEGORIES[k] || k), el("dd", { className: "num" }, text(Array.isArray(v) ? n + " Einträge" : Object.entries(v).map(([a, b]) => a + ": " + b).join(", ")))));
  }
  return dl;
}
function stCleanup() {
  const out = el("div", { id: "st-clean-out", "aria-live": "polite" }), run = el("button", { type: "button", id: "st-clean-run", className: "danger", disabled: !stPreview }, "Bereinigung jetzt ausführen");
  if (stPreview) out.append(el("p", { className: "notice" }, "Trockenlauf: Es wurde nichts gelöscht. So sähe die Bereinigung jetzt aus:"), stSummary(stPreview));
  const dry = el("button", { type: "button", id: "st-clean-dry", className: "quiet" }, "Trockenlauf starten");
  dry.addEventListener("click", async () => {
    dry.disabled = true; out.replaceChildren(el("p", { className: "state loading", role: "status" }, "Trockenlauf läuft …"));
    try { stPreview = await api("/api/storage/cleanup", { method: "POST", body: JSON.stringify({ dry_run: true }) }); fbSay("Trockenlauf abgeschlossen."); stRender(); }
    catch (e) { stPreview = null; out.replaceChildren(el("p", { className: "state error", role: "alert" }, "Trockenlauf fehlgeschlagen: " + e.message)); } finally { dry.disabled = false; }
  });
  run.addEventListener("click", async () => {
    if (!await fbConfirm("Bereinigung ausführen?", "Abgelaufene Dateien werden endgültig gelöscht. Geschützte Prüfungsabgaben bleiben erhalten. Das lässt sich nicht rückgängig machen. Der Trockenlauf zeigt, was betroffen ist.", "Jetzt löschen", stSummary(stPreview))) return;
    run.disabled = true;
    try { const r = await api("/api/storage/cleanup", { method: "POST", body: JSON.stringify({ dry_run: false }) }); stPreview = null; await stLoad(); const o = $("#st-clean-out"); o.replaceChildren(el("p", { className: "success" }, "Bereinigung ausgeführt."), stSummary(r)); fbSay("Bereinigung ausgeführt."); }
    catch (e) { out.replaceChildren(el("p", { className: "state error", role: "alert" }, "Bereinigung fehlgeschlagen: " + e.message)); run.disabled = false; }
  });
  return stPanel("clean", "Manuelle Bereinigung", el("p", { className: "hint" }, "Erst den Trockenlauf starten: Er löscht nichts und zeigt, was die Bereinigung entfernen würde. Danach lässt sich die Bereinigung bestätigen."), el("div", { className: "form-row" }, dry, run), out);
}
async function stLoad() {
  const seq = ++stSeq; if (!stData) { stState = "loading"; stRender(); }
  try {
    const [s, r, d] = await Promise.all([api("/api/storage"), api("/api/retention"), api("/api/storage/deletions")]);
    if (seq !== stSeq) return;
    stData = s; stRet = r; stDel = Array.isArray(d) ? d : d.deletions || d.entries || d.items || []; stState = "ready";
  } catch (e) { if (seq !== stSeq) return; if (e.status === 403) { switchView("dashboard"); return message("Speicher und Aufbewahrung sind nur für Administratoren sichtbar.", true); } stState = "error:" + e.message; }
  stRender();
}
function showStorage(view) { if (view === "storage" && $("#dashboard-view") && !$("#dashboard-view").classList.contains("hidden")) stLoad(); else if (view !== "storage") stSeq++; }
function resetStorage() { stSeq++; stState = "idle"; stData = null; stRet = null; stDel = []; stPreview = null; $("#st-body").replaceChildren(); }
$("#st-reload").addEventListener("click", () => { stPreview = null; stLoad(); });
