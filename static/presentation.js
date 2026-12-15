"use strict";
// Präsentationsmodus (Veyon-Demo). Die Einzelansicht eines Geräts übernimmt der Live-Dialog in app.js.
function selectedActiveDevices() { return devices.filter(d => d.enabled && selectedIds.has(Number(d.id))); }
function summarize(results) {
  const ok = results.filter(x => x.ok).length, failed = results.filter(x => !x.ok);
  return ok + " von " + results.length + " Geräten erreicht" + (failed.length ? ". Fehler bei: " + failed.map(x => text((devices.find(d => Number(d.id) === Number(x.id)) || {}).name || x.id)).join(", ") : "");
}
function openPresentation() {
  const chosen = selectedActiveDevices();
  if (chosen.length < 2) return message("Für die Präsentation mindestens zwei Geräte auswählen: ein Quellgerät und die Empfänger.", true);
  const source = $("#presentation-source"); source.replaceChildren();
  chosen.forEach(d => source.add(new Option(text(d.name) + " (" + text(d.host) + ")", d.id)));
  $("#presentation-error").textContent = ""; $("#presentation-dialog").showModal(); source.focus();
}
$("#presentation-start").addEventListener("click", openPresentation);
$("#presentation-cancel").addEventListener("click", () => $("#presentation-dialog").close());
$("#presentation-form").addEventListener("submit", async e => {
  e.preventDefault(); const submit = $("#presentation-submit"); submit.disabled = true; $("#presentation-error").textContent = "";
  try {
    const r = await api("/api/presentation", { method: "POST", body: JSON.stringify({ action: "start", source_id: Number($("#presentation-source").value), mode: $("#presentation-mode").value, device_ids: selected() }) });
    $("#presentation-dialog").close(); message("Präsentation gestartet: " + summarize(r.results), r.results.some(x => !x.ok));
  } catch (err) { $("#presentation-error").textContent = err.message; } finally { submit.disabled = false; }
});
$("#presentation-stop").addEventListener("click", async () => {
  const ids = selectedActiveDevices().map(d => Number(d.id));
  if (!ids.length) return message("Zum Beenden die beteiligten Geräte auswählen (Quelle und Empfänger).", true);
  const button = $("#presentation-stop"); button.disabled = true;
  try { const r = await api("/api/presentation", { method: "POST", body: JSON.stringify({ action: "stop", device_ids: ids }) }); message("Präsentation beendet: " + summarize(r.results), r.results.some(x => !x.ok)); }
  catch (e) { message(e.message, true); } finally { button.disabled = false; }
});
