"use strict";
// Systemzustand (nur Administratoren): zeigt GET /api/system. Der Abruf läuft alle 5 s, solange die Ansicht offen und der Tab sichtbar ist.
// Alle Texte aus dem Server (Agentenversionen, Schnittstellen, Dienste) werden nur als Text eingesetzt, nie als HTML.
const SYS_REFRESH_MS = 5000, SYS_MAX_DELAY_MS = 30000, SYS_TIMEOUT_MS = 8000, SYS_HISTORY = 60;
// Grenzwerte für die Gesamtbewertung: Prozent bzw. Sekunden.
const SYS_LIMITS = { speicherplatz: 90, arbeitsspeicher: 90, cpu: 90, auftragAlterS: 120 };
const SYS_DASH = "–", SYS_NBSP = "\u00a0";
const SYS_SERVICES = { schullinux: "SchulLinux-Dienst", nginx: "Webserver (Nginx)", veyon: "Veyon-Dienst" };
// Zustand → [Klasse, Zeichen, Text]. Das Zeichen und der Text tragen den Zustand, die Farbe unterstützt nur.
const SYS_UNIT_STATES = {
  active: ["ok", "✓", "aktiv"], inactive: ["bad", "✕", "inaktiv"], failed: ["bad", "✕", "fehlgeschlagen"],
  activating: ["warn", "…", "wird gestartet"], deactivating: ["warn", "…", "wird beendet"], unbekannt: ["off", "?", "unbekannt"]
};
const SYS_JOB_STATES = { success: "erfolgreich", failed: "fehlgeschlagen", expired: "abgelaufen", cancelled: "abgebrochen", unknown: "Ergebnis unklar" };

let sysActive = false, sysTimer = null, sysRequest = null, sysSeq = 0, sysFails = 0, sysData = null, sysHistory = [], sysBannerKey = "", sysUpdated = null;

const sysIsNum = v => typeof v === "number" && Number.isFinite(v);
const sysFormats = new Map();
function sysNum(v, digits = 0) {
  if (!sysIsNum(v)) return SYS_DASH;
  if (!sysFormats.has(digits)) sysFormats.set(digits, new Intl.NumberFormat("de-DE", { minimumFractionDigits: digits, maximumFractionDigits: digits }));
  return sysFormats.get(digits).format(v);
}
// Zahl und Einheit getrennt, damit große Zahlen die Einheit klein setzen können. 1 KB = 1024 B.
function sysByteParts(v) {
  if (!sysIsNum(v) || v < 0) return [SYS_DASH, ""];
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let i = 0, x = v;
  while (x >= 1024 && i < units.length - 1) { x /= 1024; i++; }
  if (i > 0 && i < units.length - 1 && Number(x.toFixed(1)) >= 1024) { x /= 1024; i++; }
  return [sysNum(x, i === 0 ? 0 : 1), units[i]];
}
const sysBytes = v => { const [n, u] = sysByteParts(v); return u ? n + SYS_NBSP + u : n; };
const sysRate = v => { const [n, u] = sysByteParts(v); return u ? n + SYS_NBSP + u + "/s" : n; };
const sysPercent = v => sysIsNum(v) ? sysNum(v, 1) + SYS_NBSP + "%" : SYS_DASH;
const sysCount = v => sysNum(v, 0);
function sysDuration(s) {
  if (!sysIsNum(s) || s < 0) return SYS_DASH;
  s = Math.floor(s);
  const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60), r = s % 60;
  if (d) return d + (d === 1 ? " Tag" : " Tage") + (h ? " " + h + " Std." : "");
  if (h) return h + " Std." + (m ? " " + m + " Min." : "");
  if (m) return m + " Min." + (r ? " " + r + " Sek." : "");
  return r + " Sek.";
}
const sysServiceName = name => Object.prototype.hasOwnProperty.call(SYS_SERVICES, name) ? SYS_SERVICES[name] : String(name);
const sysUnit = state => Object.prototype.hasOwnProperty.call(SYS_UNIT_STATES, state) ? SYS_UNIT_STATES[state] : SYS_UNIT_STATES.unbekannt;
const sysObj = v => v && typeof v === "object" && !Array.isArray(v) ? v : {};

// ---- Bausteine ----
function sysChip(kind, mark, label) { return el("span", { className: "chip " + kind }, el("span", { "aria-hidden": "true" }, mark + " "), label); }
function sysRows(pairs) { return el("dl", { className: "sys-rows" }, ...pairs.map(([k, v, mono]) => el("div", {}, el("dt", {}, k), el("dd", { className: mono ? "mono" : "" }, v)))); }
function sysBig(text, unit, chip) { return el("p", { className: "sys-big" }, el("strong", { className: "sys-num" }, text, ...(unit ? [el("small", {}, SYS_NBSP + unit)] : [])), ...(chip ? [chip] : [])); }
function sysBar(percent, limit) {
  const fill = el("span", { className: "sys-fill" }), bar = el("span", { className: "sys-bar", "aria-hidden": "true" }, fill);
  if (!sysIsNum(percent)) { bar.classList.add("none"); return bar; }
  fill.style.width = Math.min(100, Math.max(0, percent)) + "%";
  if (limit != null) { bar.classList.add("limited"); bar.style.setProperty("--limit", limit + "%"); if (percent > limit) bar.classList.add("high"); }
  return bar;
}
function sysLevelChip(percent, limit) {
  if (!sysIsNum(percent)) return sysChip("off", "?", "unbekannt");
  return percent > limit ? sysChip("bad", "▲", "über " + sysNum(limit) + SYS_NBSP + "%") : null;
}
function sysMeter(title, sub, percent, limit, rows) {
  return el("section", { className: "sys-block" }, el("h3", {}, title, ...(sub ? [el("span", { className: "mono sys-sub" }, sub)] : [])),
    sysBig(sysIsNum(percent) ? sysNum(percent, 1) : SYS_DASH, sysIsNum(percent) ? "%" : "", sysLevelChip(percent, limit)), sysBar(percent, limit), sysRows(rows));
}
const sysFill = (id, ...nodes) => $("#" + id).replaceChildren(...nodes);
function sysEmpty(text) { return el("p", { className: "hint sys-none" }, text); }

// ---- Gesamtbewertung ----
function sysAssess(d) {
  const attention = [], unknown = [], checked = new Set();
  const percentCheck = (group, label, value, limit, message) => {
    if (!sysIsNum(value)) return void unknown.push(label);
    checked.add(group);
    if (value > limit) attention.push(message(sysPercent(value), sysNum(limit) + SYS_NBSP + "%"));
  };
  const services = Object.entries(sysObj(d.dienste));
  if (!services.length) unknown.push("Dienste");
  for (const [name, state] of services) {
    if (state === "active") { checked.add("Dienste"); continue; }
    if (!Object.prototype.hasOwnProperty.call(SYS_UNIT_STATES, state) || state === "unbekannt") { unknown.push("Dienst „" + sysServiceName(name) + "“"); continue; }
    checked.add("Dienste");
    attention.push("Dienst „" + sysServiceName(name) + "“ ist nicht aktiv (Zustand: " + sysUnit(state)[2] + ").");
  }
  percentCheck("CPU", "CPU-Auslastung", sysObj(d.cpu).percent, SYS_LIMITS.cpu, (v, l) => "Die CPU ist zu " + v + " ausgelastet (Grenze " + l + ").");
  percentCheck("Arbeitsspeicher", "Arbeitsspeicher", sysObj(d.arbeitsspeicher).percent, SYS_LIMITS.arbeitsspeicher, (v, l) => "Der Arbeitsspeicher ist zu " + v + " belegt (Grenze " + l + ").");
  const disks = sysObj(d.speicherplatz);
  for (const [key, name] of [["data", "Daten"], ["root", "System"]]) {
    percentCheck("Speicherplatz", "Speicherplatz „" + name + "“", sysObj(disks[key]).percent, SYS_LIMITS.speicherplatz, (v, l) => "Der Speicherplatz „" + name + "“ ist zu " + v + " belegt (Grenze " + l + ").");
  }
  const jobs = sysObj(d.auftraege);
  if (jobs.offen_gesamt === 0) checked.add("Auftragswarteschlange");
  else if (!sysIsNum(jobs.aeltester_offener_s)) unknown.push("Alter des ältesten offenen Auftrags");
  else {
    checked.add("Auftragswarteschlange");
    if (jobs.aeltester_offener_s > SYS_LIMITS.auftragAlterS) attention.push("Der älteste offene Auftrag wartet seit " + sysDuration(jobs.aeltester_offener_s) + " (Grenze " + sysDuration(SYS_LIMITS.auftragAlterS) + ").");
  }
  const certs = sysObj(d.zertifikate);
  if (sysIsNum(certs.abgelaufen) && certs.abgelaufen > 0) attention.push(sysCount(certs.abgelaufen) + (certs.abgelaufen === 1 ? " Agentenzertifikat ist" : " Agentenzertifikate sind") + " abgelaufen.");
  return { attention, unknown, checked: [...checked] };
}
function sysRenderBanner(a) {
  const key = JSON.stringify(a);
  if (key === sysBannerKey) return; // unveränderter Text wird nicht neu gesetzt, damit Screenreader nicht alle 5 s vorlesen
  sysBannerKey = key;
  const box = $("#sys-banner"), attn = a.attention.length > 0, none = !attn && !a.checked.some(g => g !== "Auftragswarteschlange");
  box.className = "sys-banner " + (attn ? "attn" : none ? "unk" : "ok");
  const title = attn ? "Aufmerksamkeit nötig" : none ? "Zustand nicht prüfbar" : "Alles in Ordnung";
  const mark = attn ? "▲" : none ? "?" : "✓";
  const limits = { "Dienste": "geprüfte Dienste aktiv", "CPU": "CPU bis " + sysNum(SYS_LIMITS.cpu) + SYS_NBSP + "%", "Arbeitsspeicher": "Arbeitsspeicher bis " + sysNum(SYS_LIMITS.arbeitsspeicher) + SYS_NBSP + "%",
    "Speicherplatz": "Speicherplatz bis " + sysNum(SYS_LIMITS.speicherplatz) + SYS_NBSP + "%", "Auftragswarteschlange": "ältester offener Auftrag bis " + sysDuration(SYS_LIMITS.auftragAlterS) };
  const lines = [];
  if (attn) lines.push(el("ul", {}, ...a.attention.map(t => el("li", {}, t))));
  else if (a.checked.length) lines.push(el("p", {}, "Geprüft und im Rahmen: " + a.checked.map(g => limits[g]).join(", ") + "."));
  if (a.unknown.length) lines.push(el("p", { className: "hint sys-unknown" }, "Nicht prüfbar, weil der Server keinen Wert liefert: " + a.unknown.join(", ") + "."));
  box.replaceChildren(el("div", { className: "sys-banner-head" }, el("span", { className: "sys-mark", "aria-hidden": "true" }, mark), el("h2", {}, title)), ...lines);
}

// ---- Gruppen ----
function sysRenderResources(d) {
  const cpu = sysObj(d.cpu), mem = sysObj(d.arbeitsspeicher), load = [0, 1, 2].map(i => Array.isArray(cpu.load) ? sysNum(cpu.load[i], 2) : SYS_DASH);
  const swap = mem.swap_total === 0 ? "kein Swap eingerichtet" : sysIsNum(mem.swap_used) && sysIsNum(mem.swap_total) ? sysBytes(mem.swap_used) + " von " + sysBytes(mem.swap_total) : SYS_DASH;
  sysFill("sys-res", el("div", { className: "sys-pair" },
    sysMeter("CPU", "", cpu.percent, SYS_LIMITS.cpu, [["Kerne", sysCount(cpu.cores)], ["Last 1 Min.", load[0]], ["Last 5 Min.", load[1]], ["Last 15 Min.", load[2]]]),
    sysMeter("Arbeitsspeicher", "", mem.percent, SYS_LIMITS.arbeitsspeicher, [["Belegt", sysIsNum(mem.used) && sysIsNum(mem.total) ? sysBytes(mem.used) + " von " + sysBytes(mem.total) : SYS_DASH], ["Verfügbar", sysBytes(mem.available)], ["Swap", swap]])));
}
function sysDiskBlock(title, entry) {
  const e = sysObj(entry);
  if (!entry) return el("section", { className: "sys-block" }, el("h3", {}, title), sysEmpty("Der Server liefert hierfür keinen Wert."));
  return sysMeter(title, e.path == null ? "" : String(e.path), e.percent, SYS_LIMITS.speicherplatz,
    [["Belegt", sysIsNum(e.used) && sysIsNum(e.total) ? sysBytes(e.used) + " von " + sysBytes(e.total) : SYS_DASH], ["Frei", sysBytes(e.free)]]);
}
function sysRenderDisk(d) {
  const disk = sysObj(d.speicherplatz), base = sysObj(disk.database);
  sysFill("sys-disk", sysDiskBlock("Daten", disk.data), sysDiskBlock("System", disk.root),
    el("section", { className: "sys-block" }, el("h3", {}, "Datenbank und Uploads"), sysRows([["Datenbankdatei", sysBytes(base.file)], ["WAL-Datei", sysBytes(base.wal)], ["Uploads", sysBytes(base.uploads)]])));
}
function sysSpark(points) {
  const ns = "http://www.w3.org/2000/svg", W = 240, H = 56, svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 " + W + " " + H); svg.setAttribute("preserveAspectRatio", "none"); svg.setAttribute("class", "sys-spark"); svg.setAttribute("role", "img");
  const peak = k => Math.max(0, ...points.map(p => sysIsNum(p[k]) ? p[k] : 0)), top = Math.max(1024, peak("rx"), peak("tx")), last = points[points.length - 1];
  svg.setAttribute("aria-label", "Datenrate der letzten " + sysDuration(last.t - points[0].t) + ". Empfang zuletzt " + sysRate(last.rx) + ", Spitze " + sysRate(peak("rx")) + ". Senden zuletzt " + sysRate(last.tx) + ", Spitze " + sysRate(peak("tx")) + ".");
  for (const k of ["rx", "tx"]) {
    const line = document.createElementNS(ns, "polyline");
    line.setAttribute("class", k);
    line.setAttribute("points", points.map((p, i) => sysIsNum(p[k]) ? (i * W / (points.length - 1)).toFixed(1) + "," + (H - 2 - p[k] / top * (H - 4)).toFixed(1) : null).filter(Boolean).join(" "));
    svg.append(line);
  }
  return svg;
}
function sysRenderNet(d) {
  const net = sysObj(d.netzwerk), points = sysHistory, ifaces = Array.isArray(net.interfaces) ? net.interfaces : [];
  const rate = (label, mark, value, cls) => el("div", { className: "sys-rate" }, el("h3", {}, el("span", { "aria-hidden": "true" }, mark + " "), label, el("span", { className: "sys-key " + cls, "aria-hidden": "true" })), (([n, u]) => sysBig(n, u ? u + "/s" : ""))(sysByteParts(value)));
  let chart;
  if (points.length < 2) chart = sysEmpty("Der Verlauf entsteht mit den nächsten Abrufen (alle 5 Sekunden).");
  else {
    const peak = k => Math.max(0, ...points.map(p => sysIsNum(p[k]) ? p[k] : 0));
    chart = el("div", {}, el("h3", {}, "Verlauf der Datenrate, letzte " + sysDuration(points[points.length - 1].t - points[0].t) + " (" + points.length + " Werte)"), sysSpark(points),
      sysRows([["Spitze Empfang (durchgezogen)", sysRate(peak("rx"))], ["Spitze Senden (gestrichelt)", sysRate(peak("tx"))]]));
  }
  sysFill("sys-net", el("div", { className: "sys-pair" }, rate("Empfang", "↓", net.rx_rate, "rx"), rate("Senden", "↑", net.tx_rate, "tx")), chart,
    sysRows([["Seit Systemstart empfangen", sysBytes(net.rx_bytes)], ["Seit Systemstart gesendet", sysBytes(net.tx_bytes)]]));
  const body = !ifaces.length ? sysEmpty("Keine Netzwerkschnittstellen gemeldet.") : el("div", { className: "table-wrap" }, el("table", { className: "grid-table sys-table" },
    el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Schnittstelle"), el("th", { scope: "col", className: "num" }, "Empfangen"), el("th", { scope: "col", className: "num" }, "Gesendet"))),
    el("tbody", {}, ...ifaces.map(i => el("tr", {}, el("th", { scope: "row", className: "mono" }, String(sysObj(i).name ?? SYS_DASH)), el("td", { className: "num" }, sysBytes(sysObj(i).rx_bytes)), el("td", { className: "num" }, sysBytes(sysObj(i).tx_bytes)))))));
  sysFill("sys-ifaces-body", body);
  $("#sys-ifaces-title").textContent = "Schnittstellen (" + ifaces.length + ")";
}
function sysRenderAgents(d) {
  const a = sysObj(d.agenten), versions = Object.entries(sysObj(a.versionen)).filter(([, n]) => sysIsNum(n)).sort((x, y) => y[1] - x[1] || x[0].localeCompare(y[0], "de"));
  const top = Math.max(1, ...versions.map(v => v[1]));
  const list = !versions.length ? sysEmpty(a.gesamt === 0 ? "Noch kein Agent registriert." : "Keine Versionsangaben.") : el("ul", { className: "sys-versions", "aria-label": "Agenten je Version" },
    ...versions.map(([v, n]) => { const fill = el("span", { className: "sys-fill" }); fill.style.width = (n / top * 100) + "%"; return el("li", {}, el("span", { className: "mono sys-version" }, v), el("span", { className: "sys-bar", "aria-hidden": "true" }, fill), el("span", { className: "sys-count" }, sysCount(n))); }));
  sysFill("sys-agents", sysBig(sysCount(a.verbunden), "von " + sysCount(a.gesamt) + " verbunden"),
    sysRows([["Verbunden", sysCount(a.verbunden)], ["Getrennt", sysCount(a.getrennt)], ["Gesperrt", sysCount(a.gesperrt)], ["Letzte Meldung eines Agenten", sysIsNum(a.letzte_meldung_vor_s) ? "vor " + sysDuration(a.letzte_meldung_vor_s) : SYS_DASH]]),
    el("h3", {}, "Versionen"), list);
}
function sysRenderJobs(d) {
  const j = sysObj(d.auftraege), open = sysObj(j.offen), recent = Object.entries(sysObj(j.letzte_stunde)).filter(([, n]) => sysIsNum(n));
  const slow = j.offen_gesamt > 0 && sysIsNum(j.aeltester_offener_s) && j.aeltester_offener_s > SYS_LIMITS.auftragAlterS;
  const oldest = j.offen_gesamt === 0 ? "keine offenen Aufträge" : sysDuration(j.aeltester_offener_s);
  sysFill("sys-jobs", sysBig(sysCount(j.offen_gesamt), "offen", slow ? sysChip("bad", "▲", "wartet über " + sysDuration(SYS_LIMITS.auftragAlterS)) : null),
    sysRows([["Wartend", sysCount(open.pending)], ["Zugestellt", sysCount(open.delivered)], ["In Ausführung", sysCount(open.running)], ["Ältester offener Auftrag", oldest], ["Agent-Updates offen", sysCount(j.agent_updates_offen)]]),
    el("h3", {}, "Abgeschlossen in der letzten Stunde"),
    recent.length ? sysRows(recent.map(([k, n]) => [Object.prototype.hasOwnProperty.call(SYS_JOB_STATES, k) ? SYS_JOB_STATES[k] : k, sysCount(n)])) : sysEmpty("Keine abgeschlossenen Aufträge in der letzten Stunde."));
}
function sysRenderLive(d) {
  const l = sysObj(d.live), files = sysObj(d.dateiuebertragungen), t = sysObj(files.aktiv);
  sysFill("sys-live", el("div", { className: "sys-trio" },
    el("section", { className: "sys-block" }, sysBig(sysCount(l.gesamt), "Live-Sitzungen"), sysRows([["Ansehen", sysCount(l.ansehen)], ["Vorschau", sysCount(l.vorschau)], ["Steuern", sysCount(l.steuern)]])),
    el("section", { className: "sys-block" }, el("h3", {}, "Dateiübertragungen"),
      sysRows([["Upload aktiv", sysCount(t.upload)], ["Download aktiv", sysCount(t.download)], ["ZIP wird erstellt", sysCount(t.zip)], ["Verteilen aktiv", sysCount(t.verteilen)], ["Übertragungen in 24 Std.", sysCount(files.letzte_24h)]])),
    el("section", { className: "sys-block" }, el("h3", {}, "Anfragen"), sysRows([["Gerade bearbeitet", sysCount(d.anfragen_aktiv)]]))));
}
// Persistente Verbindungen, Langabfrage und Verbindungsfehler: der Server liefert sie unter agenten. Fehlt ein Wert, steht das so da, statt eine Null zu behaupten.
function sysRenderConn(d) {
  const a = sysObj(d.agenten), shown = v => sysIsNum(v) ? sysCount(v) : SYS_DASH;
  const missing = ![a.persistent, a.langabfrage, a.verbindungsfehler].some(sysIsNum);
  sysFill("sys-conn", sysBig(shown(a.persistent), "persistent verbunden"), sysRows([["Persistente Verbindungen", shown(a.persistent)], ["Agenten mit Langabfrage", shown(a.langabfrage)], ["Verbindungsfehler", shown(a.verbindungsfehler)], ["Verbunden insgesamt", shown(a.verbunden)]]),
    ...(missing ? [sysEmpty("Der Server meldet diese Werte noch nicht.")] : []));
}
function sysRenderTransfers(d) {
  const t = sysObj(d.transfers), ok = Object.keys(t).length > 0, used = t.slots_used, total = t.slots_total;
  sysFill("sys-xfer", sysBig(sysCount(t.queued), "wartend"), sysRows([["Wartende Übertragungen", sysCount(t.queued)], ["Laufende Übertragungen", sysCount(t.running)], ["Aktive Plätze", sysIsNum(used) && sysIsNum(total) ? sysCount(used) + " von " + sysCount(total) : SYS_DASH]]),
    sysBar(sysIsNum(used) && sysIsNum(total) && total > 0 ? used / total * 100 : null), ...(ok ? [] : [sysEmpty("Der Server meldet noch keine Übertragungen.")]));
}
function sysRenderStore(d) {
  const s = sysObj(d.storage), ok = Object.keys(s).length > 0;
  sysFill("sys-store", sysBig(...sysByteParts(s.free_bytes), null), sysRows([["Frei", sysBytes(s.free_bytes)], ["Reserviert für Aufträge und Uploads", sysBytes(s.reserved_bytes)], ["Materialbibliothek", sysBytes(s.library_bytes)]]), ...(ok ? [] : [sysEmpty("Der Server meldet noch keinen Speicherverbrauch für Dateien.")]));
}
function sysRenderCerts(d) {
  const z = sysObj(d.zertifikate), ok = Object.keys(z).length > 0, pending = sysIsNum(z.ausstehend) ? z.ausstehend : null;
  sysFill("sys-cert", sysBig(sysCount(pending), pending === 1 ? "Erneuerung ausstehend" : "Erneuerungen ausstehend", sysIsNum(z.abgelaufen) && z.abgelaufen > 0 ? sysChip("bad", "✕", sysCount(z.abgelaufen) + " abgelaufen") : null),
    sysRows([["Gültig", sysCount(z.ok)], ["Läuft bald ab", sysCount(z.bald)], ["Abgelaufen", sysCount(z.abgelaufen)], ["Erneuerung ausstehend", sysCount(z.ausstehend)], ["Nicht unterstützt (Agent vor 0.8.0)", sysCount(z.nicht_unterstuetzt)]]), ...(ok ? [] : [sysEmpty("Der Server meldet noch keine Zertifikatsdaten.")]));
}
function sysRenderServices(d) {
  const order = Object.keys(SYS_SERVICES), entries = Object.entries(sysObj(d.dienste)).sort((a, b) => (order.indexOf(a[0]) + 1 || 99) - (order.indexOf(b[0]) + 1 || 99) || a[0].localeCompare(b[0]));
  sysFill("sys-svc", !entries.length ? sysEmpty("Der Server meldet keine Dienste.") : el("ul", { className: "sys-services" },
    ...entries.map(([name, state]) => { const [kind, mark, label] = sysUnit(state); return el("li", {}, el("span", {}, sysServiceName(name), el("span", { className: "mono sys-sub" }, name)), sysChip(kind, mark, label)); })));
}
function sysRenderInfo(d) {
  const v = sysObj(d.version), p = sysObj(d.prozess), db = sysObj(d.datenbank), size = sysIsNum(db.pages) && sysIsNum(db.page_size) ? db.pages * db.page_size : null;
  const text = x => x == null || x === "" ? SYS_DASH : String(x);
  sysFill("sys-info", el("div", { className: "sys-trio" },
    el("section", { className: "sys-block" }, el("h3", {}, "Server und System"), sysRows([["Server", text(v.server), true], ["Python", text(v.python), true], ["SQLite", text(v.sqlite), true], ["System", text(v.system)], ["Kernel", text(v.kernel), true], ["Architektur", text(v.architektur), true], ["Laufzeit des Systems", sysDuration(v.laufzeit_s)]])),
    el("section", { className: "sys-block" }, el("h3", {}, "Serverprozess"), sysRows([["Arbeitsspeicher (RSS)", sysBytes(p.rss)], ["Threads", sysCount(p.threads)], ["Offene Dateien", sysCount(p.open_files)]])),
    el("section", { className: "sys-block" }, el("h3", {}, "Datenbank"), sysRows([["Journal-Modus", text(db.journal_mode), true], ["Seiten", sysCount(db.pages) + (sysIsNum(db.page_size) ? " à " + sysBytes(db.page_size) : "")], ["Größe laut Seitenzahl", sysBytes(size)]]))));
}

// ---- Anzeige und Abruf ----
function sysShow(d) {
  sysData = sysObj(d);
  const net = sysObj(sysData.netzwerk);
  if (sysIsNum(net.rx_rate) || sysIsNum(net.tx_rate)) {
    sysHistory.push({ t: sysIsNum(sysData.zeit) ? sysData.zeit : Math.floor(Date.now() / 1000), rx: sysIsNum(net.rx_rate) ? net.rx_rate : null, tx: sysIsNum(net.tx_rate) ? net.tx_rate : null });
    if (sysHistory.length > SYS_HISTORY) sysHistory.splice(0, sysHistory.length - SYS_HISTORY);
  }
  sysRenderBanner(sysAssess(sysData));
  for (const render of [sysRenderResources, sysRenderDisk, sysRenderNet, sysRenderAgents, sysRenderJobs, sysRenderLive, sysRenderConn, sysRenderTransfers, sysRenderStore, sysRenderCerts, sysRenderServices, sysRenderInfo]) render(sysData);
  sysUpdated = new Date(sysIsNum(sysData.zeit) ? sysData.zeit * 1000 : Date.now());
  $("#sys-grid").classList.remove("hidden");
  sysShowError("");
  sysStand();
}
function sysStand(stale) {
  const box = $("#sys-stand"), time = sysUpdated ? sysUpdated.toLocaleTimeString("de-DE") : null;
  box.replaceChildren(...(stale ? [el("strong", { className: "tag warn" }, "Veraltet. "), "Letzter Stand: " + (time || SYS_DASH) + "."]
    : time ? ["Stand: " + time + " · Abruf alle " + (SYS_REFRESH_MS / 1000) + " Sekunden, solange diese Ansicht sichtbar ist."] : ["Daten werden abgerufen …"]));
}
function sysShowError(text) { const box = $("#sys-error"); box.textContent = text; box.classList.toggle("hidden", !text); }
function sysErrorText(e, timedOut) {
  if (timedOut) return "Zeitüberschreitung nach " + SYS_TIMEOUT_MS / 1000 + " Sekunden.";
  if (e instanceof TypeError) return "Der Server ist nicht erreichbar.";
  if (e instanceof SyntaxError) return "Die Antwort des Servers ist ungültig.";
  return e && e.message ? e.message : "Unbekannter Fehler";
}
function sysSchedule(delay) {
  clearTimeout(sysTimer); sysTimer = null;
  if (sysActive && !document.hidden) sysTimer = setTimeout(sysLoad, delay);
}
async function sysLoad() {
  if (!sysActive || document.hidden || !csrf) return;
  clearTimeout(sysTimer); sysTimer = null;
  sysRequest?.abort();
  const control = sysRequest = new AbortController(), seq = ++sysSeq;
  let timedOut = false;
  const cutoff = setTimeout(() => { timedOut = true; control.abort(); }, SYS_TIMEOUT_MS);
  try {
    const data = await api("/api/system", { signal: control.signal });
    if (seq !== sysSeq) return;
    sysFails = 0; sysShow(data);
  } catch (e) {
    if (seq !== sysSeq || (e.name === "AbortError" && !timedOut)) return;
    if (e.status === 403) { switchView("dashboard"); return message("Der Systemzustand ist nur für Administratoren sichtbar.", true); }
    sysFails++;
    sysShowError("Der Systemzustand konnte nicht abgerufen werden: " + sysErrorText(e, timedOut) + (e.status === 401 ? " Bitte erneut anmelden." : " Neuer Versuch folgt automatisch."));
    if (sysData) sysStand(true); else { sysStand(); $("#sys-banner").replaceChildren(el("p", { className: "state error" }, "Noch keine Daten vorhanden.")); sysBannerKey = ""; }
    if (e.status === 401) { sysActive = false; return; }
  } finally {
    clearTimeout(cutoff);
    if (sysRequest === control) sysRequest = null;
  }
  if (seq === sysSeq) sysSchedule(Math.min(SYS_MAX_DELAY_MS, SYS_REFRESH_MS * 2 ** Math.min(sysFails, 3)));
}
function sysStop() {
  sysActive = false; sysSeq++; clearTimeout(sysTimer); sysTimer = null;
  sysRequest?.abort(); sysRequest = null;
}
// Verlassen der Ansicht und Abmelden: Abruf beenden und alle Werte aus dem Speicher und der Seite entfernen.
function sysClear() {
  sysStop(); sysData = null; sysHistory = []; sysBannerKey = ""; sysUpdated = null; sysFails = 0;
  for (const id of ["sys-res", "sys-disk", "sys-net", "sys-agents", "sys-jobs", "sys-live", "sys-conn", "sys-xfer", "sys-store", "sys-cert", "sys-svc", "sys-info", "sys-ifaces-body"]) $("#" + id).replaceChildren();
  $("#sys-grid").classList.add("hidden"); sysShowError("");
  const banner = $("#sys-banner"); banner.className = "sys-banner"; banner.replaceChildren(el("p", { className: "state", role: "status" }, "Systemzustand wird geladen …"));
  $("#sys-stand").textContent = "Der Abruf beginnt, sobald diese Ansicht geöffnet ist.";
}
function resetSystem() {
  sysClear();
  if (currentView === "system") switchView("dashboard"); // nach dem Abmelden darf die Ansicht nicht für das nächste Konto offen bleiben
}
function showSystem(view) {
  if (view !== "system") { if (sysActive || sysData) sysClear(); return; }
  if (sysActive) return sysLoad();
  sysClear(); sysActive = true; sysStand(); sysLoad();
}
document.addEventListener("visibilitychange", () => {
  if (!sysActive) return;
  if (document.hidden) { sysSeq++; clearTimeout(sysTimer); sysTimer = null; sysRequest?.abort(); sysRequest = null; } else sysLoad();
});
$("#sys-refresh").addEventListener("click", () => { if (sysActive) sysLoad(); });
