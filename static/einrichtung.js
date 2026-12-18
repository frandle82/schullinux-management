"use strict";
// Geräteeinrichtung (nur Administratoren; die API erzwingt die Rolle zusätzlich). Bereiche: Übersicht, Einzelassistent, Serienanlage,
// laufende Registrierungen, Agenten und Updates, Installationspaket, Diagnose. Alle Werte aus dem Server werden als Text gesetzt.
let egPane = "overview", egTimer = null, egBusy = false, egOverview = null, egInfo = null, egDiag = null;
const EG_PANES = ["overview", "new", "bulk", "running", "agents", "packages", "diag"];
const egStates = { vorbereitet: ["info", "Vorbereitet"], code_aktiv: ["info", "Code aktiv"], code_abgelaufen: ["warn", "Code abgelaufen"], einrichtung: ["info", "Einrichtung läuft"],
  fehler: ["bad", "Fehler"], eingerichtet: ["ok", "Eingerichtet"], gesperrt: ["bad", "Gesperrt"] };
const egStepState = { pending: ["off", "Offen"], running: ["info", "Läuft"], ok: ["ok", "Erledigt"], error: ["bad", "Fehler"], skipped: ["off", "Übersprungen"] };
const egCheckState = { ok: ["ok", "Funktioniert"], needs: ["warn", "Braucht Aufmerksamkeit"], error: ["bad", "Fehler"], off: ["off", "Nicht aktiviert"] };
const egLevels = { installed: "installiert", configured: "konfiguriert", reachable: "erreichbar", functional: "funktionsfähig", untested: "ungeprüft" };
const egGroups = { system: "System", teaching: "Unterricht", files: "Dateien", admin: "Verwaltung" };

function egChip(kind, label) { return el("span", { className: "chip " + kind }, el("span", { "aria-hidden": "true" }, { ok: "✓ ", warn: "! ", bad: "✕ ", off: "– ", info: "… " }[kind] || ""), label); }
function egClock(t) { return t ? new Date(t * 1000).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" }) : "–"; }
function egLeft(t) { const s = Math.max(0, t - Math.floor(Date.now() / 1000)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); }
function egCopy(value, button) {
  const done = ok => { const old = button.dataset.label || button.textContent; button.dataset.label = old; button.textContent = ok ? "Kopiert" : "Nicht kopiert, bitte markieren"; setTimeout(() => { button.textContent = old; }, 1800); };
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(value).then(() => done(true), () => done(false)); else done(false);
}
function egErr(box, e) { box.replaceChildren(el("p", { className: "state error", role: "alert" }, e.message || "Unbekannter Fehler")); }

// Hilfeblöcke: jeder Befehl nennt Ausführungsort, Benutzer und Berechtigung. Es gibt keinen Weg, Befehle aus dem Dashboard auszuführen.
const EG_CLIENT = "Xubuntu-Schülercomputer", EG_SERVER = "Managementserver";
const egRow = (where, user, perm, cmd) => ({ where, user, perm, cmd });
function egCmd(r) {
  const copy = el("button", { type: "button", className: "quiet small", onclick: () => egCopy(r.cmd, copy) }, "Befehl kopieren");
  return el("div", { className: "eg-cmd" }, el("dl", {}, el("dt", {}, "Ausführungsort"), el("dd", {}, r.where), el("dt", {}, "Benutzer"), el("dd", {}, r.user), el("dt", {}, "Berechtigung"), el("dd", {}, r.perm), el("dt", {}, "Befehl")),
    el("pre", { className: "command mono", tabIndex: 0 }, r.cmd), copy);
}
function egHelp(id) {
  const h = EG_HELP[id], file = (egInfo && egInfo.package && egInfo.package.file) || "schullinux-client_<Version>_all.deb";
  return el("details", { className: "eg-help" }, el("summary", {}, h.title), el("p", {}, h.text), ...(h.rows ? h.rows(file) : []).map(egCmd));
}
const EG_HELP = {
  neu: { title: "Neuen Computer einrichten", text: "Der Assistent führt in fünf Schritten: Voraussetzungen prüfen, Gerät festlegen, Installationspaket am Computer bereitstellen, Registrierungscode eingeben, Funktionen prüfen. Am Schülercomputer wird nichts in einer Konfigurationsdatei bearbeitet." },
  download: { title: "Installationspaket herunterladen", text: "Am Schülercomputer im Browser die Einrichtungsadresse dieses Servers öffnen und das Paket herunterladen. Die Adresse muss mit https:// beginnen und darf keine Zertifikatswarnung zeigen. Bei einer Warnung abbrechen und die Schulkonfiguration vom Datenträger verwenden." },
  install: { title: "Installationspaket installieren", text: "Die heruntergeladene Datei per Doppelklick öffnen und die Installation bestätigen. Funktioniert das nicht, im Terminal installieren.",
    rows: f => [egRow(EG_CLIENT, "Administrator des Computers", "Administratorrechte erforderlich (sudo)", 'cd "$(xdg-user-dir DOWNLOAD 2>/dev/null || echo "$HOME/Downloads")"\nsudo apt install ./' + f)] },
  code: { title: "Registrierungscode eingeben", text: "Im Menü Anwendungen, System, SchulLinux Einrichtung öffnen und den Code eintragen. Der Code gilt 15 Minuten und nur einmal. Er wird verdeckt abgefragt und nicht gespeichert.",
    rows: () => [egRow(EG_CLIENT, "Administrator des Computers", "Administratorrechte erforderlich (sudo)", "sudo schullinux-client-setup")] },
  zertifikat: { title: "Zertifikatsprüfung erklären", text: "Der Computer sendet den Code erst, nachdem er den Server erkannt hat: entweder über eine gesicherte HTTPS-Verbindung mit gültigem Zertifikat oder anhand der Schulkonfiguration vom Datenträger. Meldet die Einrichtung „Serveridentität nicht bestätigt“, wurde das Serverzertifikat geändert. Der Code wird dann nicht gesendet. Eine neue Schulkonfiguration unter Installationspakete exportieren." },
  anmeldung: { title: "Schüler erstmals anmelden", text: "Der Sitzungsdienst (Benutzererkennung, Bildschirmübertragung) startet erst mit der Anmeldung des Schülerkontos. Bis dahin zeigt die Funktionsprüfung „Der Sitzungsdienst wird nach der nächsten Anmeldung des Schülers verfügbar“. Das ist kein Fehler." },
  sitzung: { title: "Sitzung neu starten", text: "Zeigt ein Gerät nach der Anmeldung keine Benutzererkennung, meldet sich der Schüler ab und wieder an. Es wird nichts automatisch neu gestartet und kein Schüler wird ohne Ankündigung abgemeldet." },
  dateiverteilung: { title: "Dateiverteilung prüfen", text: "Im Dashboard unter Dateien eine kleine Testdatei an dieses Gerät senden. Sie erscheint im Ordner Unterricht des Schülerkontos. Die Funktionsprüfung zeigt, ob die SFTP-Verbindung und die Verzeichnisse eingerichtet sind.",
    rows: () => [egRow(EG_CLIENT, "Administrator des Computers", "Administratorrechte erforderlich (sudo)", "sudo schullinux-client-setup --diagnose")] },
  einsammeln: { title: "Dateien einsammeln", text: "Im Dashboard unter Dateien Geräte auswählen und „Einsammeln“ starten. Abgaben werden nie stillschweigend gelöscht; die Dateien kommen als ZIP-Archiv." },
  internet: { title: "Internetsperre prüfen", text: "Im Dashboard unter Internet das Gerät auswählen und „Status aktualisieren“ wählen. Die Anzeige stammt vom Gerät selbst. Ohne hinterlegtes Schulnetz kann die Sperre nicht eingerichtet werden." },
  update: { title: "Agent aktualisieren", text: "Agenten werden zentral unter „Agenten und Updates“ aktualisiert: zuerst ein Pilotgerät, danach raumweise, höchstens vier gleichzeitig (einstellbar). Ein fehlgeschlagener Start setzt den Agenten automatisch auf die gesicherte Version zurück. Am einzelnen Computer ist nichts zu tun." },
  reparatur: { title: "Fehlerhafte Installation reparieren", text: "Die Reparatur behält die Geräteidentität und ergänzt nur, was fehlt. Zertifikate und Schlüssel werden nicht gelöscht.",
    rows: () => [egRow(EG_CLIENT, "Administrator des Computers", "Administratorrechte erforderlich (sudo)", "sudo schullinux-client-setup --repair")] },
  neuregistrieren: { title: "Gerät erneut registrieren", text: "Nur bei Identitätsproblemen (gesperrte Registrierung, doppelte Geräteidentität, geklontes Image). Zuerst im Dashboard einen neuen Code für das Gerät erzeugen, danach am Computer die Einrichtung mit Neuregistrierung starten. Die alte Registrierung wird dabei ersetzt.",
    rows: () => [egRow(EG_CLIENT, "Administrator des Computers", "Administratorrechte erforderlich (sudo)", "sudo schullinux-client-setup --reenroll")] },
  ausser: { title: "Gerät sicher außer Betrieb nehmen", text: "Erst im Dashboard unter Geräte die Registrierung des Geräts widerrufen, damit es sich nicht mehr verbinden kann. Danach am Computer den Agenten beenden und das Paket entfernen. Schülerdateien und Abgaben bleiben unberührt.",
    rows: () => [egRow(EG_CLIENT, "Administrator des Computers", "Administratorrechte erforderlich (sudo)", "sudo systemctl disable --now schullinux-agent\nsudo apt remove schullinux-client")] }
};

// Bereichswechsel
function egSet(pane, quiet) {
  egPane = pane;
  EG_PANES.forEach(p => $("#eg-" + p).classList.toggle("hidden", p !== pane));
  document.querySelectorAll(".eg-tab").forEach(b => { if (b.dataset.pane === pane) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
  clearTimeout(egTimer);
  if (typeof showAgentUpdates === "function") showAgentUpdates("einrichtung", true);
  if (pane === "overview") egLoadOverview(false);
  if (pane === "running") egLoadRunning(false);
  if (pane === "packages") egLoadPackages();
  if (pane === "diag") egLoadDiag();
  if (pane === "new" && typeof wizEnter === "function") wizEnter();
  if (pane === "bulk" && typeof bulkEnter === "function") bulkEnter();
  egSchedule();
  if (!quiet) $("#eg-tabs").scrollIntoView({ block: "nearest" });
}
function showEinrichtung(view, fresh) { if (view !== "einrichtung") { clearTimeout(egTimer); return; } if (fresh) egSet(egPane, true); }
function resetEinrichtung() { clearTimeout(egTimer); egBusy = false; egOverview = egInfo = egDiag = null; sessionStorage.removeItem("egDevice"); if (typeof wizReset === "function") wizReset(); if (typeof bulkReset === "function") bulkReset(); }
document.querySelectorAll(".eg-tab").forEach(b => b.addEventListener("click", () => egSet(b.dataset.pane)));

// Abfrage im festen Takt: höchstens eine Anfrage gleichzeitig, nur bei sichtbarer Seite und Ansicht.
function egSchedule() {
  clearTimeout(egTimer);
  if (currentView !== "einrichtung" || !["overview", "running", "new", "bulk"].includes(egPane)) return;
  egTimer = setTimeout(async () => {
    if (!document.hidden && !egBusy) {
      egBusy = true;
      try {
        if (egPane === "overview") await egLoadOverview(true); else if (egPane === "running") await egLoadRunning(true);
        else if (egPane === "new" && typeof wizPoll === "function") await wizPoll(); else if (egPane === "bulk" && typeof bulkPoll === "function") await bulkPoll();
      } finally { egBusy = false; }
    }
    egSchedule();
  }, 3000);
}

// Geräteübersicht und laufende Registrierungen
async function egFetchOverview() { const room = $("#eg-room").value; return api("/api/onboarding/overview" + (room ? "?room_id=" + encodeURIComponent(room) : "")); }
function egProgress(d) { return el("span", { className: "mono" }, d.done + " von " + d.total + " Schritten"); }
function egRowActions(d, withDetail) {
  const out = [];
  if (["vorbereitet", "code_aktiv", "code_abgelaufen", "einrichtung", "fehler"].includes(d.state)) out.push(el("button", { type: "button", className: "quiet small", "aria-label": text(d.name) + " fortsetzen", onclick: () => wizOpen(d.device_id) }, "Fortsetzen"));
  if (d.state === "eingerichtet") out.push(el("button", { type: "button", className: "quiet small", "aria-label": "Funktionen von " + text(d.name) + " prüfen", onclick: () => wizOpen(d.device_id) }, "Funktionen"));
  if (["code_aktiv", "code_abgelaufen"].includes(d.state)) out.push(el("button", { type: "button", className: "quiet small danger-text", "aria-label": "Code für " + text(d.name) + " widerrufen", onclick: () => egRevoke(d) }, "Code widerrufen"));
  if (["vorbereitet", "code_abgelaufen"].includes(d.state)) out.push(el("button", { type: "button", className: "quiet small danger-text", "aria-label": text(d.name) + " verwerfen", onclick: () => egDiscard(d) }, "Verwerfen"));
  return out;
}
async function egDiscard(d) {
  if (!confirm("„" + d.name + "“ verwerfen? Das noch nicht registrierte Gerät wird aus dem Dashboard entfernt.")) return;
  try { await api("/api/onboarding/revoke-code", { method: "POST", body: JSON.stringify({ device_id: d.device_id, discard: true }) }); if (Number(sessionStorage.getItem("egDevice")) === d.device_id) { sessionStorage.removeItem("egDevice"); wizReset(); } message("Gerät verworfen"); egSet(egPane, true); await load(); } catch (e) { message(e.message, true); }
}
function egDeviceTable(items, empty) {
  if (!items.length) return el("p", { className: "state empty" }, empty);
  const body = items.map(d => el("tr", {}, el("th", { scope: "row" }, text(d.name)), el("td", {}, text(d.room || "Ohne Raum")), el("td", {}, egChip(...(egStates[d.state] || ["off", text(d.state)]))),
    el("td", {}, d.state === "code_aktiv" ? "noch " + egLeft(d.code_expires_at) + " Min." : egProgress(d)), el("td", { className: "actions-col" }, ...egRowActions(d))));
  return el("div", { className: "table-wrap" }, el("table", { className: "grid-table" }, el("thead", {}, el("tr", {}, ...["Gerät", "Raum", "Zustand", "Stand", ""].map(h => el("th", { scope: "col" }, h)))), el("tbody", {}, ...body)));
}
async function egLoadOverview(quiet) {
  const box = $("#eg-list");
  if (!quiet && !egOverview) stateLine(box, "loading", "Geräte werden geladen …");
  try {
    egOverview = await egFetchOverview();
    const rooms = new Map(); for (const d of egOverview.devices) if (d.room_id) rooms.set(String(d.room_id), d.room);
    const filter = $("#eg-room"), before = filter.value;
    if (!quiet || filter.options.length <= 1) { filter.replaceChildren(new Option("Alle Räume", ""), ...[...rooms].sort((a, b) => a[1].localeCompare(b[1], "de")).map(([id, n]) => new Option(n, id))); filter.value = rooms.has(before) ? before : ""; }
    $("#eg-rooms").replaceChildren(...egOverview.rooms.map(r => el("article", {}, el("small", {}, r.room), el("strong", {}, r.done + " von " + r.prepared), el("span", { className: "hint" }, "eingerichtet" + (r.running ? ", " + r.running + " läuft" : "") + (r.error ? ", " + r.error + " mit Fehler" : "") + (r.pending ? ", " + r.pending + " offen" : "")))));
    box.replaceChildren(egDeviceTable(egOverview.devices, "Noch kein Gerät in der Einrichtung. „Neues Gerät einrichten“ legt das erste an."));
  } catch (e) { egErr(box, e); }
}
async function egLoadRunning(quiet) {
  const box = $("#run-list");
  if (!quiet) stateLine(box, "loading", "Registrierungen werden geladen …");
  try { const r = await api("/api/onboarding/overview"); box.replaceChildren(egDeviceTable(r.devices.filter(d => ["code_aktiv", "code_abgelaufen", "einrichtung", "fehler"].includes(d.state)), "Keine laufende Registrierung. Ein neuer Code entsteht im Assistenten.")); }
  catch (e) { egErr(box, e); }
}
async function egRevoke(d) {
  if (!confirm("Code für „" + d.name + "“ widerrufen? Das Gerät bleibt vorbereitet und kann einen neuen Code erhalten.")) return;
  try { await api("/api/onboarding/revoke-code", { method: "POST", body: JSON.stringify({ device_id: d.device_id }) }); message("Code widerrufen"); egSet(egPane, true); } catch (e) { message(e.message, true); }
}
$("#eg-room").addEventListener("change", () => egLoadOverview(false));
$("#eg-reload").addEventListener("click", () => egLoadOverview(false));
$("#run-reload").addEventListener("click", () => egLoadRunning(false));
$("#eg-start").addEventListener("click", () => { if (typeof wizNew === "function") wizNew(); });

// Installationspaket
async function egLoadPackages() {
  const box = $("#pkg-info"); stateLine(box, "loading", "Paketinformationen werden geladen …");
  try {
    egInfo = await api("/api/onboarding/info"); const p = egInfo.package, url = location.origin + "/setup";
    const facts = el("dl", { className: "facts" }, ...(p ? [["Datei", p.file], ["Version", p.version || egInfo.version], ["Größe", Math.max(1, Math.round(p.size / 1024)) + " KB"], ["SHA-256", p.sha256]] : [["Paket", "Auf dem Server liegt kein Installationspaket"]])
      .flatMap(([k, v]) => [el("dt", {}, k), el("dd", { className: "mono" }, text(v))]));
    const fp = (egInfo.tls_sha256 || "").match(/.{1,4}/g);
    const fpBox = el("div", { className: "eg-fingerprint" }, el("h3", {}, "Fingerabdruck dieses Servers"),
      el("p", { className: "hint" }, "Hat der Schülercomputer dem Serverzertifikat nicht vertraut (selbst signiertes Zertifikat, der Normalfall), laden Sie die Schulkonfiguration herunter, bringen sie per Datenträger zum Computer und geben im Einrichtungsprogramm diesen Fingerabdruck zur Bestätigung ein. Der Vergleich sichert, dass die Datei von diesem Server stammt."),
      fp ? el("p", { className: "mono" }, text(fp.join(" "))) : el("p", { className: "state error" }, "Der Fingerabdruck ist nicht lesbar: Webzertifikat des Servers prüfen."));
    const qr = el("figure", { className: "eg-qr" }); try { qr.append(qrSvg(url, "QR-Code der Einrichtungsadresse")); } catch (e) { qr.append(el("p", { className: "state error" }, "QR-Code nicht möglich: " + e.message)); }
    qr.append(el("figcaption", {}, "Mit dem Tablet oder Telefon scannen, um die Adresse am Computer einzutippen."));
    const copy = el("button", { type: "button", className: "quiet small", onclick: () => egCopy(url, copy) }, "Adresse kopieren");
    const cfg = el("button", { type: "button", className: "quiet small", onclick: () => egDownloadConfig(cfg) }, "Schulkonfiguration herunterladen");
    box.replaceChildren(el("div", { className: "eg-pkg" }, el("div", {}, el("p", { className: "hint" }, "Öffentliche Einrichtungsseite für Schülercomputer (ohne Anmeldung, zeigt keine Gerätedaten und keine Codes):"), el("p", {}, el("a", { href: "/setup", target: "_blank", rel: "noopener" }, url)), el("div", { className: "eg-actions" }, copy, cfg), facts, fpBox), qr),
      el("p", { className: "hint" }, "Vertrauen: Die Herkunft des Pakets sichert allein die gesicherte HTTPS-Verbindung zu diesem Server (Methode A) oder eine Schulkonfiguration, die Sie selbst auf einem Datenträger übergeben (Methode B). Prüfsumme und Signatur auf der Seite schützen vor Übertragungsfehlern, nicht vor einem fremden Server. Die Schulkonfiguration enthält keine geheimen Schlüssel und keine Codes."),
      egHelp("download"), egHelp("install"), egHelp("zertifikat"));
  } catch (e) { egErr(box, e); }
}
async function egDownloadConfig(button) {
  button.disabled = true;
  try {
    const r = await api("/api/onboarding/school-config"), url = URL.createObjectURL(new Blob([JSON.stringify(r, null, 1)], { type: "application/json" })), a = el("a", { href: url, download: "schulkonfiguration.json" });
    a.click(); setTimeout(() => URL.revokeObjectURL(url), 30000); message("Schulkonfiguration heruntergeladen");
  } catch (e) { message(e.message, true); } finally { button.disabled = false; }
}
$("#pkg-reload").addEventListener("click", egLoadPackages);

// Diagnose und Reparatur
const egRepairs = { code: "Neuen Code erzeugen", reenroll: "Kontrolliert neu registrieren", client_repair: "Am Computer reparieren", update: "Agent aktualisieren", recheck: "Später erneut prüfen" };
async function egLoadDiag() {
  const box = $("#diag-list"); stateLine(box, "loading", "Diagnose wird gelesen …");
  try {
    egDiag = await api("/api/onboarding/diagnosis");
    if (!egDiag.devices.length) return box.replaceChildren(el("p", { className: "state empty" }, "Bei keinem registrierten Gerät liegt ein Problem vor."), egHelp("reparatur"), egHelp("neuregistrieren"), egHelp("ausser"));
    const cards = egDiag.devices.map(d => el("article", { className: "eg-diag-card" }, el("h3", {}, text(d.name), " ", el("span", { className: "hint" }, text(d.room || "Ohne Raum"))),
      el("ul", { className: "eg-problems" }, ...d.problems.map(p => el("li", {}, egChip(p.level === "error" ? "bad" : "warn", p.level === "error" ? "Fehler" : "Hinweis"), " ", text(p.text), " ", egRepairButton(d, p)))),
      el("button", { type: "button", className: "quiet small", onclick: () => wizOpen(d.device_id) }, "Funktionsprüfung öffnen")));
    box.replaceChildren(...cards, egHelp("reparatur"), egHelp("neuregistrieren"), egHelp("update"), egHelp("ausser"));
  } catch (e) { egErr(box, e); }
}
function egRepairButton(d, p) {
  if (p.repair === "update") return el("button", { type: "button", className: "quiet small", onclick: () => egUpdateOne(d) }, egRepairs.update);
  if (p.repair === "code" || p.repair === "reenroll") return el("button", { type: "button", className: "quiet small", onclick: () => wizOpen(d.device_id) }, p.repair === "code" ? egRepairs.code : egRepairs.reenroll);
  return el("span", { className: "hint" }, "Reparatur: " + egRepairs[p.repair] + (p.repair === "client_repair" ? " (Befehl unten)" : ""));
}
async function egUpdateOne(d) {
  try { const r = await api("/api/agent-updates/start", { method: "POST", body: JSON.stringify({ device_ids: [d.device_id] }) }); message(r.created && r.created.length ? "Update für " + d.name + " vorgemerkt" : "Nichts vorgemerkt: " + ((r.skipped || [])[0] || {}).reason, !(r.created && r.created.length)); egLoadDiag(); }
  catch (e) { message(e.message, true); }
}
$("#diag-reload").addEventListener("click", egLoadDiag);
