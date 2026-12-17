"use strict";
// Live-Einzelansicht über den Agenten (WebRTC). Fällt auf das Standbild über Veyon zurück.
let liveVideo = null, liveRetry = null;
const LIVE_TRIES = 3;         // Versuche hintereinander ohne Bild, dann Standbild
const LIVE_OFFLINE_TRIES = 8; // Angebote, die den Server nicht erreichen (kurzer WLAN-Ausfall)
const LIVE_GRACE = 5000;      // So lange darf sich eine unterbrochene Verbindung selbst erholen
let liveDiagnosis = "";

// Anfrage mit Frist: Bei weggebrochenem WLAN kann ein Abruf sonst beliebig lange hängen.
function liveApi(path, options, limit) {
  const control = new AbortController(), timer = setTimeout(() => control.abort(), limit);
  return api(path, { ...options, signal: control.signal }).finally(() => clearTimeout(timer));
}
const liveRenew = id => liveApi("/api/live-sessions/" + id, { method: "POST", body: "{}" }, 10000);

// Was der Browser beim Fehlschlag getan hat: ohne diese Zahlen ist er von außen nicht zu erkennen.
async function liveStats(pc) {
  const count = { local: 0, remote: 0, pairs: 0, sent: 0, answered: 0 };
  try {
    (await pc.getStats()).forEach(x => {
      if (x.type === "local-candidate") count.local++;
      if (x.type === "remote-candidate") count.remote++;
      if (x.type === "candidate-pair") { count.pairs++; count.sent += x.requestsSent || 0; count.answered += x.responsesReceived || 0; }
    });
  } catch (e) { return "keine Werte: " + e.message; }
  return `Signal ${pc.signalingState}, Sammeln ${pc.iceGatheringState}, ICE ${pc.iceConnectionState}, eigene ${count.local}, Gerät ${count.remote}, Paare ${count.pairs}, gesendet ${count.sent}, beantwortet ${count.answered}`;
}

// Angebot mit vollständig gesammelten ICE-Adressen, für Einzelansicht und Kartenströme.
// holder.pc ist die jeweils gültige Verbindung; wire hängt die Ereignisse an, current bricht ab.
async function liveOffer(holder, wire, current) {
  const prepare = async pc => {
    pc.addTransceiver("video", { direction: "recvonly" });
    wire(pc);
    await pc.setLocalDescription(await pc.createOffer());
    await new Promise(done => {
      setTimeout(done, 2000);
      pc.onicegatheringstatechange = () => { if (pc.iceGatheringState === "complete") done(); };
    });
  };
  await prepare(holder.pc);
  // Safari beginnt mit einer ersten Verbindung mitunter gar nicht, Adressen zu sammeln; eine neue tut es.
  for (let again = 1; again <= 4 && current() && holder.pc.iceGatheringState === "new"; again++) {
    holder.pc.close();
    holder.pc = new RTCPeerConnection();
    await prepare(holder.pc);
  }
}

function liveViaAgent(d) {
  const agent = agents.get(Number(d.id));
  return "RTCPeerConnection" in window && !!agent && agent.state === "verbunden" && agent.capabilities.includes("live");
}

function stopLive() {
  const live = liveVideo;
  liveVideo = null;
  clearTimeout(liveRetry);
  if (live) {
    clearTimeout(live.timeout); clearTimeout(live.grace); clearInterval(live.renewal); live.pc.close();
    if (live.id) api("/api/live-sessions/" + live.id, { method: "DELETE", keepalive: true }).catch(() => {});
  }
  $("#live-video").srcObject = null;
}

function endLive(reason) {
  stopLive();
  $("#live-error").textContent = reason + " Zum Fortsetzen neu öffnen.";
}

function showLiveVideo(video) {
  $("#live-video").classList.toggle("hidden", !video);
  $("#live-image").classList.toggle("hidden", video);
}

async function startLive(d, attempt = 1, offline = 0) {
  if (attempt === 1 && !offline) liveDiagnosis = "";
  stopLive();
  const live = liveVideo = { pc: new RTCPeerConnection(), attempt, misses: 0 };
  // Neuer Aufbau nach einer Pause; stopLive bricht auch diese Pause ab.
  const retry = (reason, delay, ...next) => {
    stopLive();
    $("#live-error").textContent = reason + " Neuer Versuch …";
    liveRetry = setTimeout(() => { if (liveDevice === d && !liveVideo && $("#live-dialog").open) startLive(d, ...next); }, delay);
  };
  const giveUp = reason => {
    stopLive();
    showLiveVideo(false);
    liveStills(reason + " Es wird das Standbild über Veyon angezeigt.");
  };
  const fail = reason => {
    if (liveVideo !== live) return;
    if (live.attempt < LIVE_TRIES) retry(reason, Math.max(1, live.attempt) * 2000, live.attempt + 1);
    else giveUp(reason);
  };
  const unreachable = () => {
    if (liveVideo !== live) return;
    const reason = "Server nicht erreichbar.";
    if (offline < LIVE_OFFLINE_TRIES) retry(reason, 3000, live.attempt, offline + 1);
    else giveUp(reason);
  };
  // Vor jedem Neuaufbau nachsehen, ob die Sitzung noch gilt: Bei 404 wurde sie beendet oder durch
  // eine andere ersetzt. Dann nicht neu aufbauen, sonst verdrängen sich zwei Ansichten gegenseitig.
  const lost = async reason => {
    if (liveVideo !== live || live.checking) return;
    live.checking = true;
    try { if (live.id) await liveRenew(live.id); }
    catch (e) { if ([401, 403, 404].includes(e.status) && liveVideo === live) return endLive(e.message + "."); }
    live.checking = false;
    if (live.pc.connectionState !== "connected") fail(reason);
  };
  // Rückkehr aus dem Hintergrund oder WLAN wieder da: eine hängende Verbindung sofort prüfen statt die Fristen abzuwarten.
  live.recheck = () => {
    if (liveVideo !== live || !["disconnected", "failed"].includes(live.pc.connectionState)) return;
    clearTimeout(live.grace); live.grace = null;
    lost("Die Verbindung zum Gerät ist abgebrochen.");
  };
  showLiveVideo(true);
  $("#live-error").textContent = "Verbindung wird aufgebaut …";
  const wire = pc => {
    pc.ontrack = e => { $("#live-video").srcObject = e.streams[0] || new MediaStream([e.track]); };
    pc.onconnectionstatechange = () => {
      if (liveVideo !== live || live.pc !== pc) return;
      const broken = "Die Verbindung zum Gerät ist abgebrochen.";
      if (pc.connectionState === "connected") {
        clearTimeout(live.timeout); clearTimeout(live.grace); live.grace = null;
        live.attempt = 0; // Ein späterer Abbruch beginnt wieder beim ersten Versuch.
        $("#live-error").textContent = liveDiagnosis;
      } else if (pc.connectionState === "disconnected" && !live.grace) {
        $("#live-error").textContent = "Verbindung unterbrochen. Das Bild steht gerade still.";
        live.grace = setTimeout(() => { live.grace = null; lost(broken); }, LIVE_GRACE);
      } else if (pc.connectionState === "failed") lost(broken);
    };
  };
  try {
    await liveOffer(live, wire, () => liveVideo === live);
    if (liveVideo !== live) return;
    let r;
    try {
      // Frist über der des Servers (17 s), damit dessen Fehlermeldung noch ankommt.
      r = await liveApi("/api/live-sessions", { method: "POST", body: JSON.stringify({ device_id: Number(d.id), offer: live.pc.localDescription.sdp }) }, 25000);
    } catch (e) { return e.status ? fail(e.message + ".") : unreachable(); }
    // Inzwischen geschlossen: die eben angelegte Sitzung sofort wieder beenden.
    if (liveVideo !== live) return void api("/api/live-sessions/" + r.id, { method: "DELETE" }).catch(() => {});
    live.id = r.id;
    live.timeout = setTimeout(async () => {
      if (liveVideo !== live) return;
      liveDiagnosis = "Versuch " + attempt + " ohne Bild: " + await liveStats(live.pc);
      lost("Kein Bild vom Gerät (Netz oder Firewall prüfen).");
    }, 10000);
    live.renewal = setInterval(() => liveRenew(r.id).then(() => { live.misses = 0; }, e => {
      if (liveVideo !== live) return;
      // 404 ist endgültig. Ein einzelner Aussetzer nicht: Der Server hält die Sitzung 45 s.
      if ([401, 403, 404].includes(e.status)) endLive(e.message + ".");
      else if (++live.misses >= 2) endLive(e.status ? e.message + "." : "Verbindung zum Server verloren.");
    }), r.renew_after * 1000);
    await live.pc.setRemoteDescription({ type: "answer", sdp: r.answer });
  } catch (e) { fail(e.message + "."); }
}

window.addEventListener("online", () => liveVideo?.recheck?.());
document.addEventListener("visibilitychange", () => { if (!document.hidden) liveVideo?.recheck?.(); });
