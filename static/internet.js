"use strict";
// Internetsperre: Whitelist pflegen, Geräte aus der Übersichtsauswahl sperren, freigeben oder abfragen.
let internetSaved = "", networksSaved = "";
function showInternet(view) {
  if (view !== "internet") return;
  loadInternet();
}
async function loadInternet() {
  const notice = $("#internet-config"), field = $("#internet-domains");
  field.disabled = $("#internet-save").disabled = true; notice.classList.add("hidden");
  $("#internet-net-form").classList.add("hidden");
  try {
    const r = await api("/api/internet");
    field.value = internetSaved = r.domains.join("\n"); field.disabled = $("#internet-save").disabled = false;
    $("#internet-networks").value = networksSaved = r.networks.join("\n");
    $("#internet-net-form").classList.toggle("hidden", !r.editable);
    if (!r.ready) { notice.textContent = "Weder ist der Wartungskanal eingerichtet noch ein Agent mit Internetsperre verbunden. So lässt sich nicht sperren."; notice.classList.remove("hidden"); }
  } catch (e) { notice.textContent = "Die Liste konnte nicht geladen werden: " + e.message; notice.classList.remove("hidden"); }
}
async function saveDomains() {
  const r = await api("/api/internet/whitelist", { method: "POST", body: JSON.stringify({ domains: $("#internet-domains").value.split(/[\s,;]+/).filter(Boolean) }) });
  $("#internet-domains").value = internetSaved = r.domains.join("\n");
  return r.domains.length;
}
async function saveNetworks() {
  const r = await api("/api/internet/networks", { method: "POST", body: JSON.stringify({ networks: $("#internet-networks").value.split(/[\s,;]+/).filter(Boolean) }) });
  $("#internet-networks").value = networksSaved = r.networks.join("\n");
  return r.networks.length;
}
function internetLine(x) {
  if (!x.ok) return x.name + ": Fehler, " + (x.error || "keine Antwort");
  if (!x.blocked) return x.name + ": Internet frei";
  return x.name + (x.filter_running ? ": gesperrt, Freigaben aktiv" : ": vollständig gesperrt, Filter läuft nicht");
}
function resetInternet() { $("#internet-domains").value = $("#internet-networks").value = networksSaved = ""; $("#internet-net-form").classList.add("hidden"); $("#internet-results").replaceChildren(); }
$("#internet-form").addEventListener("submit", async e => {
  e.preventDefault();
  try { message(await saveDomains() + " freigegebene Domain(s) gespeichert"); } catch (err) { message(err.message, true); }
});
$("#internet-net-form").addEventListener("submit", async e => {
  e.preventDefault();
  try { message(await saveNetworks() + " Netz(e) und Endung(en) gespeichert"); } catch (err) { message(err.message, true); }
});
document.querySelectorAll(".internet-act").forEach(button => button.addEventListener("click", async () => {
  const action = button.dataset.internet, ids = selectedActiveDevices().map(d => Number(d.id)), box = $("#internet-results");
  if (!ids.length) return stateLine(box, "error", "Bitte in der Übersicht mindestens ein Gerät auswählen.");
  const all = document.querySelectorAll(".internet-act"); all.forEach(b => b.disabled = true);
  stateLine(box, "loading", "Geräte werden angesprochen …");
  try {
    // Nur eigene Änderungen speichern, sonst überschriebe ein alter Stand die Liste anderer Lehrkräfte.
    if (action === "sperren" && $("#internet-domains").value !== internetSaved) await saveDomains();
    if (action === "sperren" && $("#internet-networks").value !== networksSaved) await saveNetworks();
    const path = { sperren: "/api/internet-lock", freigeben: "/api/internet-unlock" }[action] || "/api/internet";
    const r = await api(path, { method: "POST", body: JSON.stringify({ action, device_ids: ids }) });
    if (await loadAgents()) render();
    box.replaceChildren(el("ul", {}, ...r.results.map(x => el("li", x.ok ? {} : { className: "error" }, internetLine(x)))));
  } catch (err) { stateLine(box, "error", err.message); } finally { all.forEach(b => b.disabled = false); }
}));
