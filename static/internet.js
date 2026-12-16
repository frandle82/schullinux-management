"use strict";
// Internetsperre: Whitelist pflegen, Geräte aus der Übersichtsauswahl sperren, freigeben oder abfragen.
let internetSaved = "";
function showInternet(view) {
  if (view !== "internet") return;
  const n = selectedActiveDevices().length;
  $("#internet-recipients").textContent = n ? n + " Gerät(e) ausgewählt. Die Auswahl erfolgt in der Übersicht." : "Noch keine Geräte ausgewählt. Bitte in der Übersicht auswählen.";
  loadInternet();
}
async function loadInternet() {
  const notice = $("#internet-config"), field = $("#internet-domains");
  field.disabled = $("#internet-save").disabled = true; notice.classList.add("hidden");
  try {
    const r = await api("/api/internet");
    field.value = internetSaved = r.domains.join("\n"); field.disabled = $("#internet-save").disabled = false;
    if (!r.ready) { notice.textContent = "Der Wartungskanal ist auf dem Server nicht eingerichtet. Ohne ihn lässt sich nicht sperren."; notice.classList.remove("hidden"); }
  } catch (e) { notice.textContent = "Die Liste konnte nicht geladen werden: " + e.message; notice.classList.remove("hidden"); }
}
async function saveDomains() {
  const r = await api("/api/internet/whitelist", { method: "POST", body: JSON.stringify({ domains: $("#internet-domains").value.split(/[\s,;]+/).filter(Boolean) }) });
  $("#internet-domains").value = internetSaved = r.domains.join("\n");
  return r.domains.length;
}
function internetLine(x) {
  if (!x.ok) return x.name + ": Fehler, " + (x.error || "keine Antwort");
  if (!x.blocked) return x.name + ": Internet frei";
  return x.name + (x.filter_running ? ": gesperrt, Freigaben aktiv" : ": vollständig gesperrt, Filter läuft nicht");
}
function resetInternet() { $("#internet-domains").value = ""; $("#internet-results").replaceChildren(); }
$("#internet-form").addEventListener("submit", async e => {
  e.preventDefault();
  try { message(await saveDomains() + " freigegebene Domain(s) gespeichert"); } catch (err) { message(err.message, true); }
});
document.querySelectorAll(".internet-act").forEach(button => button.addEventListener("click", async () => {
  const action = button.dataset.internet, ids = selectedActiveDevices().map(d => Number(d.id)), box = $("#internet-results");
  if (!ids.length) return stateLine(box, "error", "Bitte in der Übersicht mindestens ein Gerät auswählen.");
  const all = document.querySelectorAll(".internet-act"); all.forEach(b => b.disabled = true);
  stateLine(box, "loading", "Geräte werden angesprochen …");
  try {
    // Nur eigene Änderungen speichern, sonst überschriebe ein alter Stand die Liste anderer Lehrkräfte.
    if (action === "sperren" && $("#internet-domains").value !== internetSaved) await saveDomains();
    const r = await api("/api/internet", { method: "POST", body: JSON.stringify({ action, device_ids: ids }) });
    box.replaceChildren(el("ul", {}, ...r.results.map(x => el("li", x.ok ? {} : { className: "error" }, internetLine(x)))));
  } catch (err) { stateLine(box, "error", err.message); } finally { all.forEach(b => b.disabled = false); }
}));
