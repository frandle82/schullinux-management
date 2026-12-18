"use strict";
// Einrichtungsassistent (fünf Schritte) und Serienanlage. Registrierungscodes liegen nur im Arbeitsspeicher dieser Seite:
// nicht in der Adresse, nicht im Speicher des Browsers, nicht im Protokoll. Nach einem Neuladen werden sie nie wiederhergestellt.
const WIZ_STEPS = ["Voraussetzungen", "Gerät festlegen", "Paket bereitstellen", "Code eingeben", "Funktionen prüfen"];
let wiz = null, wizTick = null, bulk = null;
function wizFresh() { return { step: 1, pre: null, catalog: null, form: { name: "", room: "", newRoom: "", features: null }, device: null, detail: null, code: null, dom: {}, busy: false }; }
wiz = wizFresh();
function wizReset() { clearInterval(wizTick); wiz = wizFresh(); }
function wizNew() { sessionStorage.removeItem("egDevice"); wizReset(); egSet("new"); }
function wizOpen(id) { clearInterval(wizTick); wiz = wizFresh(); wiz.device = Number(id); sessionStorage.setItem("egDevice", String(id)); egSet("new"); }
async function wizEnter() {
  if (!wiz.device) { const saved = Number(sessionStorage.getItem("egDevice")); if (saved) wiz.device = saved; }
  if (wiz.device && !wiz.detail) {
    stateLine($("#eg-stage"), "loading", "Gerät wird geladen …");
    try { await wizLoadDevice(); wiz.step = wizStepFor(wiz.detail); } catch (e) { sessionStorage.removeItem("egDevice"); wiz.device = null; wiz.step = 1; }
  }
  wizRender();
}
function wizStepFor(d) { return ["eingerichtet", "einrichtung", "fehler", "gesperrt"].includes(d.state) ? 5 : ["code_aktiv", "code_abgelaufen"].includes(d.state) ? 4 : 3; }
async function wizLoadDevice() { wiz.detail = await api("/api/onboarding/device?id=" + encodeURIComponent(wiz.device)); }

// Funktionsauswahl, gemeinsam für Einzelassistent, Serienanlage und nachträgliche Änderung
async function egCatalog() { if (!wiz.catalog) wiz.catalog = await api("/api/onboarding/features"); return wiz.catalog; }
function egFeatureBox(container, catalog, chosen) {
  const boxes = new Map(), groups = [...new Set(catalog.features.map(f => f.group))];
  const sync = () => { for (const f of catalog.features) for (const need of f.requires || []) { const dep = boxes.get(f.id), base = boxes.get(need); if (!dep || !f.available) continue; dep.disabled = !base.checked; if (!base.checked) dep.checked = false; } };
  container.replaceChildren(...groups.map(g => el("fieldset", { className: "choices" }, el("legend", {}, g), ...catalog.features.filter(f => f.group === g).map(f => {
    const input = el("input", { type: "checkbox", name: f.id, checked: f.available && (chosen ? chosen[f.id] === true : f.default), disabled: !f.available }); boxes.set(f.id, input);
    input.addEventListener("change", sync);
    return el("label", { className: "choice" }, input, el("span", {}, el("strong", {}, f.label), el("span", { className: "choice-help" }, f.help),
      !f.available ? el("span", { className: "choice-help blocked" }, "Nicht verfügbar: " + f.unavailable_reason) : "", f.requires ? el("span", { className: "choice-help" }, "Benötigt: " + f.requires.map(r => (catalog.features.find(x => x.id === r) || {}).label).join(", ")) : ""));
  }))), el("p", { className: "hint" }, "Immer enthalten: " + catalog.always.map(a => a.label).join(", ") + ". Die Auswahl lässt sich später ändern."));
  sync(); return () => Object.fromEntries([...boxes].map(([k, i]) => [k, i.checked && !i.disabled]));
}
function egRoomFields(select, newRow, newInput, rooms, value) {
  select.replaceChildren(new Option("Ohne Raum", ""), ...rooms.map(r => new Option(text(r.name), r.id)), new Option("Neuen Raum anlegen …", "__new__")); select.value = value || "";
  const toggle = () => { newRow.classList.toggle("hidden", select.value !== "__new__"); if (select.value === "__new__") newInput.focus(); };
  select.onchange = toggle; toggle();
}
function egRoomBody(select, newInput) { return select.value === "__new__" ? { new_room: newInput.value.trim() } : { room_id: select.value ? Number(select.value) : null }; }

function wizRender() {
  $("#eg-steps").replaceChildren(...WIZ_STEPS.map((label, i) => { const n = i + 1, li = el("li", { className: n < wiz.step ? "done" : n === wiz.step ? "current" : "" }, el("span", { className: "num", "aria-hidden": "true" }, n < wiz.step ? "✓" : String(n)), el("span", {}, label));
    if (n === wiz.step) li.setAttribute("aria-current", "step"); return li; }));
  clearInterval(wizTick); wiz.dom = {};
  const stage = $("#eg-stage"); stage.replaceChildren();
  ([null, wizStep1, wizStep2, wizStep3, wizStep4, wizStep5][wiz.step])(stage);
}
const wizNav = (back, next, nextLabel, nextDisabled) => el("div", { className: "eg-actions" }, back ? el("button", { type: "button", className: "quiet", onclick: back }, "Zurück") : "", next ? el("button", { type: "button", disabled: !!nextDisabled, onclick: next }, nextLabel || "Weiter") : "");
function wizGo(step) { wiz.step = step; wizRender(); }

// Schritt 1: Voraussetzungen, echte Prüfungen des Servers
async function wizStep1(stage) {
  stage.append(el("h2", {}, "1. Voraussetzungen prüfen"), el("p", { className: "hint" }, "Der Server prüft, ob Registrierung und Paketbereitstellung jetzt möglich sind. Pflichtpunkte müssen erfüllt sein, optionale Punkte schränken nur einzelne Funktionen ein."), egHelp("neu"));
  const list = el("div", {}); stage.append(list); stateLine(list, "loading", "Voraussetzungen werden geprüft …");
  try {
    wiz.pre = await api("/api/onboarding/preflight"); egInfo = egInfo || await api("/api/onboarding/info");
    const row = c => el("li", { className: "eg-check " + c.state }, egChip(...({ ok: ["ok", "In Ordnung"], needs: ["warn", c.blocking ? "Pflicht offen" : "Optional offen"], error: ["bad", "Fehler"] }[c.state] || ["off", c.state])),
      el("div", {}, el("strong", {}, c.label, c.blocking ? "" : " (optional)"), el("p", { className: "hint" }, text(c.detail)), c.solution ? el("p", { className: "solution" }, "Lösung: " + c.solution) : ""));
    list.replaceChildren(el("ul", { className: "eg-checks" }, ...wiz.pre.checks.map(row)),
      el("p", { className: wiz.pre.ready ? "state" : "state error", role: wiz.pre.ready ? "status" : "alert" }, wiz.pre.ready ? "Alle Pflichtvoraussetzungen sind erfüllt." : "Mindestens eine Pflichtvoraussetzung fehlt. Bitte die genannte Lösung ausführen und erneut prüfen."),
      el("div", { className: "eg-actions" }, el("button", { type: "button", className: "quiet", onclick: () => wizGo(1) }, "Erneut prüfen"), el("button", { type: "button", disabled: !wiz.pre.ready, onclick: () => wizGo(2) }, "Weiter")));
  } catch (e) { egErr(list, e); list.append(el("button", { type: "button", className: "quiet", onclick: () => wizGo(1) }, "Erneut prüfen")); }
}

// Schritt 2: Gerät festlegen
async function wizStep2(stage) {
  stage.append(el("h2", {}, "2. Gerät festlegen"));
  if (wiz.device) { stage.append(el("p", { className: "state" }, "Dieses Gerät ist bereits vorbereitet."), wizNav(null, () => wizGo(3))); return; }
  let rooms, catalog;
  try { catalog = await egCatalog(); egInfo = egInfo || await api("/api/onboarding/info"); rooms = (await api("/api/onboarding/info")).rooms; } catch (e) { return egErr(stage, e); }
  const name = el("input", { id: "wiz-name", required: true, maxLength: 80, autocomplete: "off", value: wiz.form.name }), room = el("select", { id: "wiz-room" }), newRoom = el("input", { id: "wiz-newroom", maxLength: 80, autocomplete: "off", value: wiz.form.newRoom });
  const newRow = el("label", { className: "hidden" }, "Name des neuen Raums", newRoom), features = el("div", {}), error = el("output", { className: "error", role: "alert" });
  egRoomFields(room, newRow, newRoom, rooms, wiz.form.room); const read = egFeatureBox(features, catalog, wiz.form.features);
  const body = () => ({ name: name.value.trim(), ...egRoomBody(room, newRoom), features: read() });
  const save = () => { wiz.form = { name: name.value, room: room.value, newRoom: newRoom.value, features: read() }; };
  const go = el("button", { type: "submit" }, "Weiter");
  const form = el("form", { className: "form-fields eg-form" }, el("label", {}, "Gerätename", name), el("p", { className: "hint" }, "Eindeutig im ganzen System, auch ohne Beachtung der Groß- und Kleinschreibung."), el("label", {}, "Raum", room), newRow, features, error,
    el("div", { className: "eg-actions" }, el("button", { type: "button", className: "quiet", onclick: () => { save(); wizGo(1); } }, "Zurück"), go));
  form.addEventListener("submit", async e => {
    e.preventDefault(); error.textContent = ""; go.disabled = true; save();
    try {
      const b = body(); if (!b.name) throw Error("Bitte einen Gerätenamen eingeben."); if (b.new_room === "") throw Error("Bitte den Namen des neuen Raums eingeben.");
      const dry = await api("/api/onboarding/prepare", { method: "POST", body: JSON.stringify({ ...b, dry_run: true }) });
      if (dry.conflicts.length) throw Error("Der Name „" + dry.conflicts[0] + "“ ist bereits vergeben.");
      const r = await api("/api/onboarding/prepare", { method: "POST", body: JSON.stringify(b) });
      wiz.device = r.devices[0].device_id; sessionStorage.setItem("egDevice", String(wiz.device)); wiz.detail = null; await wizLoadDevice(); wizGo(3);
    } catch (err) { error.textContent = err.message; go.disabled = false; }
  });
  stage.append(el("p", { className: "hint" }, "Das Gerät wird jetzt noch nicht registriert: Es entsteht ein vorbereiteter Eintrag ohne Adresse und ohne Code."), form);
}

// Schritt 3: Paket am Computer bereitstellen
function wizStep3(stage) {
  const url = location.origin + "/setup", p = egInfo && egInfo.package, copy = el("button", { type: "button", className: "quiet", onclick: () => egCopy(url, copy) }, "Adresse kopieren");
  const qr = el("figure", { className: "eg-qr" }); try { qr.append(qrSvg(url, "QR-Code der Einrichtungsadresse")); } catch (e) { qr.append(el("p", { className: "state error" }, "QR-Code nicht möglich")); } qr.append(el("figcaption", {}, "Zum Abtippen am Computer"));
  stage.append(el("h2", {}, "3. Installationspaket bereitstellen"), el("p", {}, "Am Schülercomputer im Browser diese Adresse öffnen und das Paket herunterladen, danach per Doppelklick installieren:"),
    el("div", { className: "eg-pkg" }, el("div", {}, el("p", { className: "eg-url mono" }, url), el("div", { className: "eg-actions" }, copy, p ? el("a", { className: "button quiet", href: p.url, download: p.file }, "Paket hier herunterladen (für USB-Stick)") : ""),
      p ? el("p", { className: "hint" }, "Paket: " + p.file) : el("p", { className: "state error", role: "alert" }, "Auf dem Server liegt kein Installationspaket.")), qr),
    el("p", { className: "hint" }, "Öffnet der Browser die Adresse mit einer Zertifikatswarnung, nicht fortfahren. Dann stattdessen die Schulkonfiguration vom Datenträger verwenden (Installationspakete)."), egHelp("download"), egHelp("install"), wizNav(wiz.device ? null : () => wizGo(2), () => wizGo(4), "Das Paket ist installiert", !p));
}

// Schritt 4: Code erzeugen, anzeigen, Fortschritt beobachten
async function wizMint(replace) {
  if (replace) await api("/api/onboarding/revoke-code", { method: "POST", body: JSON.stringify({ device_id: wiz.device }) });
  const r = await api("/api/onboarding/code", { method: "POST", body: JSON.stringify({ device_id: wiz.device }) });
  wiz.code = { code: r.codes[0].code, expires_at: r.codes[0].expires_at, server: r.server }; await wizLoadDevice();
}
function wizStep4(stage) {
  const revoked = wiz.detail && wiz.detail.state === "gesperrt";
  stage.append(el("h2", {}, "4. Registrierungscode eingeben"), el("p", { className: "hint" }, "Der Code gilt 15 Minuten und nur einmal. Er wird erst jetzt erzeugt, auf Wunsch von Ihnen, und kann später nicht erneut angezeigt werden."));
  const ready = el("input", { type: "checkbox", id: "wiz-ready" }), go = el("button", { type: "button", disabled: true }, revoked ? "Registrierung ersetzen und Code erzeugen" : "Code erzeugen"), error = el("output", { className: "error", role: "alert" });
  ready.addEventListener("change", () => { go.disabled = !ready.checked; });
  const area = el("div", {}); wiz.dom.area = area; stage.append(area, error);
  wiz.dom.progress = el("div", {}); stage.append(el("h3", {}, "Fortschritt am Computer"), wiz.dom.progress, egHelp("code"), egHelp("zertifikat"), wizNav(() => wizGo(3), null));
  const show = () => {
    const state = wiz.expired ? "code_abgelaufen" : wiz.detail ? wiz.detail.state : "vorbereitet";
    if (wiz.code && wiz.code.expires_at > Math.floor(Date.now() / 1000)) {
      const code = el("p", { className: "eg-code mono", "aria-label": "Registrierungscode " + wiz.code.code.split("").join(" ") }, wiz.code.code), left = el("span", { className: "mono", role: "timer" }, egLeft(wiz.code.expires_at)); wiz.dom.left = left;
      const copy = el("button", { type: "button", className: "quiet", onclick: () => egCopy(wiz.code.code, copy) }, "Code kopieren");
      area.replaceChildren(code, el("p", { className: "hint" }, "Noch gültig: ", left, " Minuten. Am Computer im Programm „SchulLinux Einrichtung“ eingeben. Server: " + wiz.code.server), el("div", { className: "eg-actions" }, copy,
        el("button", { type: "button", className: "quiet", onclick: () => act(true) }, "Neuen Code erzeugen"), el("button", { type: "button", className: "quiet danger-text", onclick: cancel }, "Abbrechen und Code widerrufen")));
      wizTick = setInterval(() => { if (!wiz.code || wiz.code.expires_at <= Math.floor(Date.now() / 1000)) { wiz.code = null; wiz.expired = true; clearInterval(wizTick); show(); } else left.textContent = egLeft(wiz.code.expires_at); }, 1000);
    } else if (state === "code_aktiv" || state === "code_abgelaufen" || wiz.expired) {
      area.replaceChildren(el("p", { className: "state " + (state === "code_aktiv" ? "" : "error"), role: "status" }, state === "code_aktiv" ? "Ein Code ist aktiv. Aus Sicherheitsgründen wird er nicht erneut angezeigt. Erzeugen Sie bei Bedarf einen neuen." : "Der Code ist abgelaufen."),
        el("button", { type: "button", onclick: () => act(true) }, "Neuen Code erzeugen"));
    } else area.replaceChildren(el("label", { className: "check-row" }, ready, " Das Paket ist installiert und das Programm „SchulLinux Einrichtung“ ist geöffnet."), revoked ? el("p", { className: "notice" }, "Die bisherige Registrierung dieses Geräts ist gesperrt. Beim Erzeugen des Codes wird sie durch eine neue ersetzt.") : "", go);
  };
  const act = async replace => { error.textContent = ""; try { await wizMint(replace); wiz.expired = false; show(); wizProgress(); } catch (e) { error.textContent = e.message; } };
  const cancel = async () => { if (!confirm("Code widerrufen? Das Gerät bleibt vorbereitet.")) return; try { await api("/api/onboarding/revoke-code", { method: "POST", body: JSON.stringify({ device_id: wiz.device }) }); wiz.code = null; await wizLoadDevice(); wizGo(3); } catch (e) { error.textContent = e.message; } };
  go.addEventListener("click", () => act(revoked));
  show(); wizProgress();
}
function wizProgress() {
  const box = wiz.dom.progress; if (!box || !wiz.detail) return;
  box.replaceChildren(el("ul", { className: "eg-checks compact" }, ...wiz.detail.steps.map(s => el("li", { className: "eg-check " + s.state }, egChip(...egStepState[s.state]), el("div", {}, el("strong", {}, s.label), s.detail ? el("p", { className: "hint" }, text(s.detail)) : "")))),
    wiz.detail.steps.some(s => s.id === "mtls" && s.state === "ok") ? el("div", { className: "eg-actions" }, el("button", { type: "button", onclick: () => { wiz.code = null; wizGo(5); } }, "Weiter zur Funktionsprüfung")) : "");
}
async function wizPoll() {
  if (!wiz.device || wiz.step < 4) return;
  try {
    await wizLoadDevice();
    if (wiz.step === 4) { wizProgress(); if (wiz.detail.steps.some(s => s.id === "mtls" && s.state === "ok")) { wiz.code = null; return wizGo(5); } }
    else if (wiz.step === 5) wizChecks();
  } catch (e) { /* nächster Takt */ }
}

// Schritt 5: Funktionsprüfung mit fünf Zuständen und fünf Stufen
function wizStep5(stage) {
  const d = wiz.detail;
  stage.append(el("h2", {}, "5. Funktionen prüfen"), el("p", { className: "hint" }, "Dies sind gemeldete und vom Server beobachtete Zustände. Eine Prüfung ohne Meldung bleibt „ungeprüft“ und wird nie grün angezeigt. Aktive Tests (zum Beispiel eine Nachricht senden) führen Sie bewusst in den jeweiligen Bereichen des Dashboards aus."));
  wiz.dom.checks = el("div", {}); wiz.dom.problems = el("div", {}); stage.append(wiz.dom.checks, wiz.dom.problems, wizFeaturePanel(), egHelp("anmeldung"), egHelp("sitzung"), egHelp("dateiverteilung"), egHelp("einsammeln"), egHelp("internet"), egHelp("update"),
    el("div", { className: "eg-actions" }, el("button", { type: "button", className: "quiet", onclick: async () => { await wizLoadDevice(); wizChecks(); } }, "Erneut prüfen"),
      el("button", { type: "button", className: "quiet", onclick: () => wiz.dom.problems.scrollIntoView({ block: "nearest" }) }, "Fehler beheben"),
      el("button", { type: "button", className: "quiet", onclick: wizNew }, "Weiteren Computer einrichten"), el("button", { type: "button", onclick: () => { sessionStorage.removeItem("egDevice"); wizReset(); egSet("overview"); } }, "Fertigstellen")));
  wizChecks(d);
}
function wizChecks() {
  const d = wiz.detail, box = wiz.dom.checks; if (!box || !d) return;
  const [kind, label] = egStates[d.state] || ["off", d.state], counts = { ok: 0, needs: 0, error: 0, off: 0 }; d.checks.forEach(c => { counts[c.state]++; });
  const groups = Object.keys(egGroups).map(g => [g, d.checks.filter(c => c.group === g)]).filter(([, l]) => l.length);
  box.replaceChildren(el("p", { className: "eg-summary" }, el("strong", {}, text(d.device.name)), " ", egChip(kind, label), " ", el("span", { className: "hint" }, counts.ok + " in Ordnung, " + counts.needs + " mit Hinweis, " + counts.error + " Fehler, " + counts.off + " nicht aktiviert")),
    ...groups.map(([g, list]) => el("section", { className: "eg-group" }, el("h3", {}, egGroups[g]), el("ul", { className: "eg-checks" }, ...list.map(c => el("li", { className: "eg-check " + c.state }, egChip(...egCheckState[c.state]),
      el("div", {}, el("strong", {}, c.label), " ", el("span", { className: "level" }, "Stufe: " + (egLevels[c.level] || c.level)), c.detail ? el("p", { className: "hint" }, text(c.detail)) : "")))))));
  const problems = d.diagnosis.problems;
  wiz.dom.problems.replaceChildren(el("h3", {}, "Hinweise zur Reparatur"), problems.length ? el("ul", { className: "eg-problems" }, ...problems.map(p => el("li", {}, egChip(p.level === "error" ? "bad" : "warn", p.level === "error" ? "Fehler" : "Hinweis"), " ", text(p.text), " ", wizRepair(p)))) : el("p", { className: "state empty" }, "Keine bekannten Probleme."),
    problems.some(p => p.repair === "client_repair") ? egHelp("reparatur") : "", problems.some(p => p.repair === "reenroll" || p.repair === "code") ? egHelp("neuregistrieren") : "");
}
function wizRepair(p) {
  if (p.repair === "update") return el("button", { type: "button", className: "quiet small", onclick: () => egUpdateOne({ device_id: wiz.device, name: wiz.detail.device.name }) }, egRepairs.update);
  if (p.repair === "reenroll" || p.repair === "code") return el("button", { type: "button", className: "quiet small", onclick: async () => {
    if (!confirm("Die bisherige Registrierung von „" + wiz.detail.device.name + "“ wird ersetzt. Das Gerät verbindet sich erst nach Eingabe des neuen Codes wieder. Fortfahren?")) return;
    try { if (p.repair === "reenroll") await api("/api/agents/revoke", { method: "POST", body: JSON.stringify({ device_id: wiz.device }) }); wiz.code = null; await wizLoadDevice(); wizGo(4); } catch (e) { message(e.message, true); } } }, p.repair === "code" ? egRepairs.code : "Registrierung ersetzen");
  return el("span", { className: "hint" }, p.repair === "client_repair" ? "Am Computer reparieren (Befehl unten)." : "Später erneut prüfen.");
}
function wizFeaturePanel() {
  const holder = el("div", {}), out = el("output", { className: "save-result", role: "status" }), open = el("details", { className: "eg-help" }, el("summary", {}, "Funktionen dieses Geräts ändern"), holder, out);
  open.addEventListener("toggle", async () => { if (!open.open || holder.childElementCount) return; try {
    const read = egFeatureBox(holder, await egCatalog(), wiz.detail.features), save = el("button", { type: "button", onclick: async () => { try { await api("/api/onboarding/features", { method: "POST", body: JSON.stringify({ device_id: wiz.device, features: read() }) }); out.className = "save-result"; out.textContent = "Gespeichert. Der Agent übernimmt die Auswahl bei der nächsten Meldung."; } catch (e) { out.className = "save-result error"; out.textContent = e.message; } } }, "Auswahl speichern");
    holder.append(save); } catch (e) { out.className = "save-result error"; out.textContent = e.message; } });
  return open;
}

// Serienanlage
function bulkFresh() { return { ids: [], names: new Map(), codes: new Map(), catalog: null }; }
bulk = bulkFresh();
function bulkReset() { bulk = bulkFresh(); const r = $("#bulk-result"); if (r) { r.classList.add("hidden"); r.replaceChildren(); } }
async function bulkEnter() {
  try {
    const [catalog, info] = await Promise.all([egCatalog(), api("/api/onboarding/info")]); egInfo = egInfo || info; bulk.catalog = catalog;
    egRoomFields($("#bulk-room"), $("#bulk-newroom-row"), $("#bulk-newroom"), info.rooms, $("#bulk-room").value === "__new__" ? "__new__" : $("#bulk-room").value);
    if (!$("#bulk-features").childElementCount) bulk.read = egFeatureBox($("#bulk-features"), catalog, null);
    if (!bulk.ids.length) { const saved = JSON.parse(sessionStorage.getItem("egBulk") || "[]"); if (Array.isArray(saved) && saved.length) { bulk.ids = saved.map(Number); await bulkPoll(); } }
  } catch (e) { $("#bulk-error").textContent = e.message; }
}
function bulkBody() {
  const b = { pattern: $("#bulk-pattern").value.trim(), start: Number($("#bulk-start").value), count: Number($("#bulk-count").value), digits: Number($("#bulk-digits").value), features: bulk.read ? bulk.read() : {}, ...egRoomBody($("#bulk-room"), $("#bulk-newroom")) };
  if (b.new_room === "") throw Error("Bitte den Namen des neuen Raums eingeben."); return b;
}
$("#bulk-check").addEventListener("click", async () => {
  const out = $("#bulk-preview"), error = $("#bulk-error"); error.textContent = ""; out.textContent = "";
  try {
    const r = await api("/api/onboarding/prepare", { method: "POST", body: JSON.stringify({ ...bulkBody(), dry_run: true }) });
    if (r.conflicts.length) throw Error(r.conflicts.length + " Name(n) bereits vergeben, zum Beispiel „" + r.conflicts[0] + "“.");
    out.textContent = r.names.length + " Geräte: " + (r.names.length > 3 ? r.names[0] + ", " + r.names[1] + " … " + r.names[r.names.length - 1] : r.names.join(", ")) + (r.room ? ". Raum: " + r.room : ". Ohne Raum") + ".";
  } catch (e) { error.textContent = e.message; }
});
$("#bulk-form").addEventListener("submit", async e => {
  e.preventDefault(); const error = $("#bulk-error"), go = $("#bulk-create"); error.textContent = ""; go.disabled = true;
  try {
    const r = await api("/api/onboarding/prepare", { method: "POST", body: JSON.stringify(bulkBody()) });
    bulk.ids = r.devices.map(d => d.device_id); bulk.names = new Map(r.devices.map(d => [d.device_id, d.name])); bulk.codes.clear(); sessionStorage.setItem("egBulk", JSON.stringify(bulk.ids)); $("#bulk-preview").textContent = "";
    await bulkPoll(); $("#bulk-result").scrollIntoView({ block: "nearest" });
  } catch (err) { error.textContent = err.message; } finally { go.disabled = false; }
});
async function bulkPoll() {
  if (!bulk.ids.length) return;
  const r = await api("/api/onboarding/overview"), mine = r.devices.filter(d => bulk.ids.includes(d.device_id)); mine.forEach(d => bulk.names.set(d.device_id, d.name));
  bulkRender(mine);
}
async function bulkCodes(ids) {
  if (!confirm(ids.length + " Code(s) erzeugen? Jeder Code gilt 15 Minuten und nur einmal. Erzeugen Sie Codes erst, wenn die Computer bereit sind.")) return;
  try { const r = await api("/api/onboarding/code", { method: "POST", body: JSON.stringify({ device_ids: ids }) }); r.codes.forEach(c => bulk.codes.set(c.device_id, { code: c.code, expires_at: c.expires_at })); await bulkPoll(); } catch (e) { message(e.message, true); }
}
function bulkRender(items) {
  const box = $("#bulk-result"), now = Math.floor(Date.now() / 1000); box.classList.remove("hidden");
  for (const [id, c] of bulk.codes) if (c.expires_at <= now) bulk.codes.delete(id);
  const open = items.filter(d => !["eingerichtet", "einrichtung", "fehler", "gesperrt"].includes(d.state)), live = items.filter(d => bulk.codes.has(d.device_id));
  const rows = items.map(d => { const c = bulk.codes.get(d.device_id);
    return el("tr", {}, el("th", { scope: "row" }, text(d.name)), el("td", {}, egChip(...(egStates[d.state] || ["off", d.state]))), el("td", {}, egProgress(d)),
      el("td", { className: "mono eg-codecell" }, c ? c.code + " (noch " + egLeft(c.expires_at) + ")" : d.state === "code_aktiv" ? "aktiv, nicht anzeigbar" : "–"),
      el("td", { className: "actions-col no-print" }, !["eingerichtet", "einrichtung", "fehler", "gesperrt"].includes(d.state) ? el("button", { type: "button", className: "quiet small", "aria-label": "Code für " + text(d.name) + " erzeugen", onclick: () => bulkCodes([d.device_id]) }, d.state === "vorbereitet" ? "Code erzeugen" : "Neuer Code") : "",
        ["code_aktiv", "code_abgelaufen"].includes(d.state) ? el("button", { type: "button", className: "quiet small danger-text", "aria-label": "Code für " + text(d.name) + " widerrufen", onclick: () => egRevoke(d).then(() => { bulk.codes.delete(d.device_id); bulkPoll(); }) }, "Widerrufen") : "")); });
  box.replaceChildren(el("div", { className: "panel-head" }, el("h2", {}, "Angelegte Geräte (" + items.length + ")"), el("div", { className: "eg-actions no-print" },
    el("button", { type: "button", disabled: !open.length, onclick: () => bulkCodes(open.map(d => d.device_id)) }, "Alle Codes erzeugen"), el("button", { type: "button", className: "quiet", disabled: !live.length, onclick: () => window.print() }, "Liste drucken"),
    el("button", { type: "button", className: "quiet", onclick: () => { bulkReset(); sessionStorage.removeItem("egBulk"); } }, "Neue Serie"))),
    el("p", { className: "notice" }, "Codes gelten nur 15 Minuten und nur einmal. Gedruckte Listen sofort verwenden und danach vernichten. Nach dem Neuladen der Seite können Codes nicht erneut angezeigt werden."),
    el("div", { className: "table-wrap" }, el("table", { className: "grid-table" }, el("thead", {}, el("tr", {}, ...["Gerät", "Zustand", "Stand", "Code", ""].map(h => el("th", { scope: "col", className: h ? "" : "no-print" }, h)))), el("tbody", {}, ...rows))));
}
window.addEventListener("beforeprint", () => document.body.classList.toggle("printing-codes", !!$("#bulk-result") && !$("#bulk-result").classList.contains("hidden")));
window.addEventListener("afterprint", () => document.body.classList.remove("printing-codes"));
