"use strict";
// Öffentliche Einrichtungsseite: zeigt nur Angaben aus /setup/info.json. Alle Werte werden als Text gesetzt.
const $ = s => document.querySelector(s);
function humanSize(n) { return n >= 1048576 ? (n / 1048576).toFixed(1).replace(".", ",") + " MB" : Math.max(1, Math.round(n / 1024)) + " KB"; }
function copy(text, button) {
  const done = () => { const old = button.textContent; button.textContent = "Kopiert"; setTimeout(() => { button.textContent = old; }, 1500); };
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(done, () => {});
}
async function init() {
  let info;
  try {
    const response = await fetch("/setup/info.json", { cache: "no-store" });
    if (!response.ok) throw new Error("HTTP " + response.status);
    info = await response.json();
  } catch (e) {
    $("#state").textContent = "Die Paketinformationen konnten nicht geladen werden. Bitte den Administrator informieren.";
    $("#state").classList.add("error");
    return;
  }
  const list = $("#requirements");
  for (const text of [info.requirements.os, "Freier Speicher: " + info.requirements.disk, "Arbeitsspeicher: " + info.requirements.ram]) { const li = document.createElement("li"); li.textContent = text; list.append(li); }
  const pkg = info.package;
  if (!pkg) {
    $("#state").textContent = "Auf dem Server liegt noch kein Installationspaket. Bitte den Administrator informieren.";
    $("#state").classList.add("error");
    return;
  }
  $("#state").classList.add("hidden");
  $("#facts").classList.remove("hidden");
  $("#version").textContent = pkg.version || info.version;
  $("#file").textContent = pkg.file;
  $("#size").textContent = humanSize(pkg.size);
  const link = $("#download"); link.href = pkg.url; link.classList.remove("hidden");
  $("#sha").textContent = pkg.sha256;
  if (pkg.signature) $("#signature").href = pkg.signature; else $("#signature").replaceWith(document.createTextNode("nicht vorhanden"));
  const terminal = "cd \"$(xdg-user-dir DOWNLOAD 2>/dev/null || echo \"$HOME/Downloads\")\"\nsudo apt install ./" + pkg.file;
  $("#terminal").textContent = terminal;
  $("#copy-terminal").addEventListener("click", e => copy(terminal, e.currentTarget));
  $("#verify").textContent = "openssl dgst -sha256 -verify vertrauter-schluessel.pub \\\n  -signature " + pkg.file + ".sig " + pkg.file;
}
init();
