"use strict";
// Materialbibliothek (Reiter in „Dateien“): Suche mit Verzögerung, Kategorien, Versionen, Upload mit Wiederaufnahme, Prüfen, Verteilen, Löschen, Speicherverbrauch.
let libState = "idle", libData = { total: 0, items: [] }, libUsage = null, libUsageError = "", libPage = 0, libSeq = 0, libOpen = new Set(), libCats = new Set(), libTimer = null, libMsg = new Map(), libUp = null, libEdit = null, libWorking = new Set();
const LIB_PAGE = 20;
const libCurrent = it => (it.versions || []).find(v => v.version === it.current_version) || {};
function libEnter() { libLoad(); }
function libLeave() { clearTimeout(libTimer); }
function libReset() {
  libSeq++; clearTimeout(libTimer); libState = "idle"; libData = { total: 0, items: [] }; libUsage = null; libUsageError = ""; libPage = 0; libOpen.clear(); libCats.clear(); libMsg.clear(); libWorking.clear();
  if (libUp) libUp.abort.abort(); libUp = null;
  $("#lib-list").replaceChildren(); $("#lib-usage").replaceChildren(); $("#lib-pager").replaceChildren(); $("#lib-search").value = ""; $("#lib-cat-filter").replaceChildren(new Option("Alle Kategorien", "")); $("#lib-cats").replaceChildren(); $("#lib-form").reset(); $("#lib-upload-state").replaceChildren();
}
async function libLoad() {
  const seq = ++libSeq, q = $("#lib-search").value.trim(), cat = $("#lib-cat-filter").value, params = new URLSearchParams({ limit: LIB_PAGE, offset: libPage * LIB_PAGE });
  if (q) params.set("q", q); if (cat) params.set("category", cat);
  if (!libData.items.length) libState = "loading"; $("#lib-list").setAttribute("aria-busy", "true"); libRender();
  try {
    libUsageError = "";
    const [data, usage] = await Promise.all([api("/api/library?" + params), api("/api/library/usage").catch(e => { libUsageError = e.message; return null; })]);
    if (seq !== libSeq) return;
    libData = { total: data.total || 0, items: data.items || [] }; libUsage = usage; libState = "ready";
    for (const it of libData.items) if (it.category) libCats.add(it.category);
    const before = $("#lib-cat-filter").value;
    $("#lib-cat-filter").replaceChildren(new Option("Alle Kategorien", ""), ...[...libCats].sort((a, b) => a.localeCompare(b, "de")).map(c => new Option(text(c), c))); $("#lib-cat-filter").value = before;
    $("#lib-cats").replaceChildren(...[...libCats].map(c => new Option(text(c), c)));
  } catch (e) { if (seq !== libSeq) return; libState = "error:" + e.message; }
  $("#lib-list").removeAttribute("aria-busy"); libRender(); libRenderUsage();
}
function libDebounced() { libPage = 0; clearTimeout(libTimer); libTimer = setTimeout(libLoad, 300); }
function libRenderUsage() {
  const box = $("#lib-usage");
  if (!libUsage) return stateLine(box, libUsageError ? "error" : "loading", libUsageError ? "Speicherverbrauch nicht verfügbar: " + libUsageError : "Speicherverbrauch wird geladen …");
  const row = (label, bytes, quota) => el("li", {}, el("span", { className: "lib-owner" }, label),
    quota > 0 ? el("progress", { max: quota, value: Math.min(bytes, quota), "aria-label": label + ": " + fbBytes(bytes) + " von " + fbBytes(quota) }) : "",
    el("span", { className: "num" }, fbBytes(bytes) + (quota > 0 ? " von " + fbBytes(quota) + " (" + Math.round(bytes / quota * 100) + " %)" : "")));
  const owners = libUsage.by_owner || [];
  box.replaceChildren(el("ul", { className: "lib-usage-list", "aria-label": "Speicherverbrauch der Bibliothek" }, row("Gesamt", libUsage.total_bytes || 0, libUsage.quota_total || 0), ...owners.map(o => row(text(o.owner), o.bytes || 0, o.quota || 0))));
}
function libRender() {
  const box = $("#lib-list"), pager = $("#lib-pager");
  if (libState === "loading") { pager.replaceChildren(); return stateLine(box, "loading", "Material wird geladen …"); }
  if (libState.startsWith("error:")) { pager.replaceChildren(); return stateLine(box, "error", "Die Bibliothek konnte nicht geladen werden: " + libState.slice(6)); }
  if (libState !== "ready") return;
  const filtered = !!($("#lib-search").value.trim() || $("#lib-cat-filter").value);
  if (!libData.items.length) { pager.replaceChildren(); return stateLine(box, "empty", filtered ? "Kein Material passt zu dieser Suche. Suchbegriff oder Kategorie ändern." : "Die Bibliothek ist leer. Mit „Material hochladen“ eine erste Datei anlegen."); }
  fbKeepFocus(() => box.replaceChildren(el("ul", { className: "lib-items", "aria-label": "Material" }, ...libData.items.map(libCard))));
  const pages = Math.max(1, Math.ceil(libData.total / LIB_PAGE));
  pager.replaceChildren(el("span", { className: "num", role: "status" }, libData.total + (libData.total === 1 ? " Eintrag" : " Einträge") + " · Seite " + (libPage + 1) + " von " + pages),
    el("button", { type: "button", className: "quiet small", disabled: libPage === 0, onclick: () => { libPage--; libLoad(); } }, "Zurück"),
    el("button", { type: "button", className: "quiet small", disabled: libPage + 1 >= pages, onclick: () => { libPage++; libLoad(); } }, "Weiter"));
}
function libCard(it) {
  const cur = libCurrent(it), busy = libWorking.has(it.id), fk = a => it.id + ":" + a, versions = it.versions || [];
  const facts = el("dl", { className: "lib-facts" });
  for (const [k, v, mono] of [["Kategorie", it.category || "–"], ["Version", "v" + it.current_version + " von " + versions.length], ["Größe", fbBytes(it.size)], ["Besitzer", it.owner || "–"], ["Geändert", fbTime(it.updated_at)], ["SHA-256", String(it.sha256 || "").slice(0, 16) + (it.sha256 ? " …" : "–"), true]])
    facts.append(el("div", {}, el("dt", {}, k), el("dd", { className: mono ? "mono" : "", title: mono ? text(it.sha256) : "" }, text(v))));
  const dl = v => "/api/library/" + encodeURIComponent(it.id) + "/download?version=" + encodeURIComponent(v);
  const card = el("li", { className: "lib-item" }, el("h3", {}, text(it.title)), it.description ? el("p", { className: "lib-desc" }, text(it.description)) : "", facts);
  card.append(el("div", { className: "tr-actions" },
    el("a", { href: dl(it.current_version), className: "fb-btn", "data-fk": fk("dl"), download: text(cur.filename || "") }, "Herunterladen"),
    el("button", { type: "button", className: "quiet small", "data-fk": fk("verify"), disabled: busy, onclick: () => libVerify(it) }, "Integrität prüfen"),
    el("button", { type: "button", className: "small", "data-fk": fk("dist"), disabled: busy, onclick: () => libDistribute(it) }, "An ausgewählte Geräte verteilen"),
    el("button", { type: "button", className: "quiet small", "data-fk": fk("ver"), disabled: busy || !!libUp, onclick: () => libNewVersion(it) }, "Neue Version hochladen"),
    el("button", { type: "button", className: "quiet small", "data-fk": fk("edit"), disabled: busy, onclick: () => libOpenEdit(it) }, "Bearbeiten"),
    el("button", { type: "button", className: "quiet small danger-text", "data-fk": fk("del"), disabled: busy, onclick: () => libDelete(it) }, "Löschen")));
  const msg = libMsg.get(it.id); if (msg) card.append(el("p", { className: "lib-msg " + msg.kind, role: msg.kind === "error" ? "alert" : "status" }, msg.text));
  const det = el("details", { className: "lib-versions" }, el("summary", {}, "Versionen (" + versions.length + ")"));
  det.open = libOpen.has(it.id); det.addEventListener("toggle", () => { if (det.open) libOpen.add(it.id); else libOpen.delete(it.id); });
  det.append(el("div", { className: "table-wrap" }, el("table", { className: "grid-table fb-table" }, el("caption", { className: "sr-only" }, "Versionen von " + text(it.title)),
    el("thead", {}, el("tr", {}, ...["Version", "Datei", "Größe", "SHA-256", "Angelegt", "Von", ""].map(h => el("th", { scope: "col" }, h)))),
    el("tbody", {}, ...[...versions].sort((a, b) => b.version - a.version).map(v => el("tr", {},
      el("th", { scope: "row", className: "num" }, "v" + v.version + (v.version === it.current_version ? " (aktuell)" : "")), el("td", { className: "mono fb-file" }, text(v.filename)), el("td", { className: "num" }, fbBytes(v.size)),
      el("td", { className: "mono", title: text(v.sha256) }, String(v.sha256 || "").slice(0, 12) + " …"), el("td", {}, fbTime(v.created_at)), el("td", {}, text(v.created_by || "–")),
      el("td", { className: "actions-col" }, el("a", { href: dl(v.version), className: "fb-btn", "aria-label": "Version " + v.version + " von " + text(it.title) + " herunterladen" }, "Herunterladen"),
        el("button", { type: "button", className: "quiet small danger-text", disabled: busy || versions.length < 2, "aria-label": "Version " + v.version + " von " + text(it.title) + " löschen", title: versions.length < 2 ? "Die einzige Version lässt sich nur mit dem ganzen Material löschen." : "", onclick: () => libDeleteVersion(it, v) }, "Löschen"))))))));
  card.append(det);
  return card;
}
function libSay(it, kind, textValue) { libMsg.set(it.id, { kind, text: textValue }); fbSay(text(it.title) + ": " + textValue); libRender(); }
async function libRun(it, fn) { libWorking.add(it.id); libRender(); try { await fn(); } finally { libWorking.delete(it.id); libRender(); } }
function libVerify(it) {
  return libRun(it, async () => {
    try {
      const r = await api("/api/library/" + encodeURIComponent(it.id) + "/verify", { method: "POST", body: "{}" });
      const good = typeof r.ok === "boolean" ? r.ok : !/mismatch|failed|fehl/.test(String(r.state || ""));
      libSay(it, good ? "success" : "error", good ? "Integrität geprüft: Größe und Prüfsumme stimmen mit dem Eintrag überein." : "Integrität verletzt: " + text(r.error || "Die Datei weicht vom gespeicherten Stand ab.") + " Bitte die Datei neu hochladen.");
    } catch (e) { libSay(it, "error", "Prüfung fehlgeschlagen: " + e.message); }
  });
}
function libDistribute(it) {
  const ids = selected();
  if (!ids.length) return libSay(it, "error", "Bitte zuerst in der Übersicht mindestens ein Gerät auswählen.");
  return libRun(it, async () => {
    try {
      const r = await api("/api/library/" + encodeURIComponent(it.id) + "/distribute", { method: "POST", body: JSON.stringify({ device_ids: ids, version: it.current_version }) });
      message("Verteilauftrag " + String(r.id).slice(0, 8) + " eingereiht"); fbTab("transfers"); fbSay("Verteilauftrag eingereiht. Der Fortschritt steht unter Übertragungen.");
    } catch (e) { libSay(it, "error", "Verteilen fehlgeschlagen: " + e.message); }
  });
}
async function libDelete(it) {
  const n = (it.versions || []).length;
  if (!await fbConfirm("Material löschen?", "„" + text(it.title) + "“ wird mit " + (n === 1 ? "der einen Version" : "allen " + n + " Versionen") + " gelöscht. Das lässt sich nicht rückgängig machen.", "Material löschen")) return;
  await libRun(it, async () => { try { await api("/api/library/" + encodeURIComponent(it.id), { method: "DELETE", body: "{}" }); message("Material gelöscht"); fbSay("Material gelöscht."); libOpen.delete(it.id); libMsg.delete(it.id); await libLoad(); } catch (e) { libSay(it, "error", "Löschen fehlgeschlagen: " + e.message); } });
}
async function libDeleteVersion(it, v) {
  if (!await fbConfirm("Version löschen?", "Version " + v.version + " (" + text(v.filename) + ") von „" + text(it.title) + "“ wird gelöscht. Das lässt sich nicht rückgängig machen.", "Version löschen")) return;
  await libRun(it, async () => { try { await api("/api/library/" + encodeURIComponent(it.id) + "/versions/" + encodeURIComponent(v.version), { method: "DELETE", body: "{}" }); await libLoad(); libSay(it, "success", "Version " + v.version + " gelöscht."); } catch (e) { libSay(it, "error", "Löschen fehlgeschlagen: " + e.message); } });
}
function libOpenEdit(it) { libEdit = it; $("#lib-edit-title").value = it.title || ""; $("#lib-edit-desc").value = it.description || ""; $("#lib-edit-cat").value = it.category || ""; $("#lib-edit-error").textContent = ""; $("#lib-edit").showModal(); $("#lib-edit-title").focus(); }
$("#lib-edit-cancel").addEventListener("click", () => $("#lib-edit").close());
$("#lib-edit-form").addEventListener("submit", async e => {
  e.preventDefault(); const b = $("#lib-edit-submit"); b.disabled = true; $("#lib-edit-error").textContent = "";
  try { await api("/api/library/" + encodeURIComponent(libEdit.id), { method: "PATCH", body: JSON.stringify({ title: $("#lib-edit-title").value.trim(), description: $("#lib-edit-desc").value.trim(), category: $("#lib-edit-cat").value.trim() }) }); $("#lib-edit").close(); message("Material gespeichert"); await libLoad(); }
  catch (err) { $("#lib-edit-error").textContent = err.message; } finally { b.disabled = false; }
});

// Upload (neues Material oder neue Version): ein Upload zugleich, Fortschritt und Abbruch in #lib-upload-state.
async function libUpload(file) {
  if (libUp) throw Error("Es läuft bereits ein Upload. Bitte warten oder ihn abbrechen.");
  const ctl = new AbortController(), box = $("#lib-upload-state"), status = el("span", { role: "status" }, "wartet …"), prog = el("progress", { max: 100, value: 0, "aria-label": "Upload-Fortschritt" });
  libUp = { abort: ctl, name: file.name };
  box.replaceChildren(el("p", { className: "fb-upload" }, el("span", { className: "fb-upname" }, file.name), prog, status, el("button", { type: "button", className: "quiet small", onclick: () => ctl.abort() }, "Abbrechen")));
  try { return await fbUpload(file, { purpose: "library", signal: ctl.signal, onState: s => { if (s.pct != null) prog.value = s.pct; status.textContent = s.text; } }); }
  finally { libUp = null; box.replaceChildren(); }
}
$("#lib-form").addEventListener("submit", async e => {
  e.preventDefault(); const file = $("#lib-file").files[0], msg = $("#lib-form-msg"), b = $("#lib-submit"); msg.textContent = ""; msg.className = "save-result";
  if (!file) { msg.className = "save-result error"; msg.textContent = "Bitte eine Datei auswählen."; return; }
  b.disabled = true;
  try {
    const up = await libUpload(file);
    await api("/api/library", { method: "POST", body: JSON.stringify({ upload_id: up.uploadId, title: $("#lib-title").value.trim() || file.name, description: $("#lib-desc").value.trim(), category: $("#lib-cat").value.trim() }) });
    $("#lib-form").reset(); msg.textContent = "„" + file.name + "“ ist in der Bibliothek."; fbSay(msg.textContent); libPage = 0; await libLoad();
  } catch (err) { msg.className = "save-result error"; msg.textContent = fbUploadMessage(err); } finally { b.disabled = false; }
});
$("#lib-file").addEventListener("change", e => { const f = e.target.files[0]; if (f && !$("#lib-title").value) $("#lib-title").value = f.name.replace(/\.[^.]+$/, ""); });
function libNewVersion(it) {
  const input = el("input", { type: "file" });
  input.addEventListener("change", async () => {
    const file = input.files[0]; if (!file) return;
    libWorking.add(it.id); libRender();
    try { const up = await libUpload(file); await api("/api/library/" + encodeURIComponent(it.id) + "/versions", { method: "POST", body: JSON.stringify({ upload_id: up.uploadId }) }); libOpen.add(it.id); await libLoad(); libSay(it, "success", "Neue Version hochgeladen."); }
    catch (err) { libSay(it, "error", fbUploadMessage(err)); } finally { libWorking.delete(it.id); libRender(); }
  });
  input.click();
}
$("#lib-search").addEventListener("input", libDebounced);
$("#lib-cat-filter").addEventListener("change", () => { libPage = 0; libLoad(); });
$("#lib-reload").addEventListener("click", libLoad);
