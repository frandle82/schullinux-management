"use strict";
// Öffentliche Einrichtungsseite: zeigt nur Angaben aus /setup/info.json. Alle Werte werden als Text gesetzt.
const $ = s => document.querySelector(s);
function humanSize(n) { return n >= 1048576 ? (n / 1048576).toFixed(1).replace(".", ",") + " MB" : Math.max(1, Math.round(n / 1024)) + " KB"; }
$("#code").addEventListener("input", e => {
  const raw = e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 12);
  e.target.value = (raw.match(/.{1,4}/g) || []).join("-");
});
$("#code-form").addEventListener("submit", async e => {
  e.preventDefault();
  const button = e.target.querySelector("button"), state = $("#code-state");
  const say = (text, error) => { state.textContent = text; state.classList.remove("hidden"); state.classList.toggle("error", !!error); };
  button.disabled = true; say("Setup-Paket wird erstellt …");
  try {
    const response = await fetch("/setup/package", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: $("#code").value }), cache: "no-store" });
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || "HTTP " + response.status);
    const url = URL.createObjectURL(await response.blob()), link = document.createElement("a");
    link.href = url; link.download = "schullinux-setup.deb"; document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    say("Paket geladen. Jetzt im Ordner Downloads doppelklicken und installieren (innerhalb der Gültigkeit des Codes).");
  } catch (error) { say(error.message, true); } finally { button.disabled = false; }
});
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
  $("#verify").textContent = "openssl dgst -sha256 -verify vertrauter-schluessel.pub \\\n  -signature " + pkg.file + ".sig " + pkg.file;
}
init();
