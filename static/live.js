"use strict";
// Live-Einzelansicht über den Agenten (WebRTC). Fällt auf das Standbild über Veyon zurück.
let liveVideo = null;
const LIVE_TRIES = 3;
let liveDiagnosis = "";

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

function liveViaAgent(d) {
  const agent = agents.get(Number(d.id));
  return "RTCPeerConnection" in window && !!agent && agent.state === "verbunden" && agent.capabilities.includes("live");
}

function stopLive() {
  const live = liveVideo;
  liveVideo = null;
  if (live) {
    clearTimeout(live.timeout); clearInterval(live.renewal); live.pc.close();
    if (live.id) api("/api/live-sessions/" + live.id, { method: "DELETE", keepalive: true }).catch(() => {});
  }
  $("#live-video").srcObject = null;
}

function showLiveVideo(video) {
  $("#live-video").classList.toggle("hidden", !video);
  $("#live-image").classList.toggle("hidden", video);
}

async function startLive(d, attempt = 1) {
  if (attempt === 1) liveDiagnosis = "";
  stopLive();
  const live = liveVideo = { pc: new RTCPeerConnection() };
  const fail = reason => {
    if (liveVideo !== live) return;
    stopLive();
    if (attempt < LIVE_TRIES) {
      $("#live-error").textContent = reason + " Neuer Versuch …";
      setTimeout(() => { if (liveDevice === d && !liveVideo && $("#live-dialog").open) startLive(d, attempt + 1); }, attempt * 2000);
    } else {
      showLiveVideo(false);
      liveStills(reason + " Es wird das Standbild über Veyon angezeigt.");
    }
  };
  showLiveVideo(true);
  $("#live-error").textContent = "Verbindung wird aufgebaut …";
  const prepare = async pc => {
    pc.addTransceiver("video", { direction: "recvonly" });
    pc.ontrack = e => { $("#live-video").srcObject = e.streams[0] || new MediaStream([e.track]); };
    pc.onconnectionstatechange = () => {
      if (liveVideo !== live || live.pc !== pc) return;
      if (pc.connectionState === "connected") { clearTimeout(live.timeout); $("#live-error").textContent = liveDiagnosis; }
      if (pc.connectionState === "failed") fail("Die Verbindung zum Gerät ist abgebrochen.");
    };
    await pc.setLocalDescription(await pc.createOffer());
    await new Promise(done => {
      setTimeout(done, 2000);
      pc.onicegatheringstatechange = () => { if (pc.iceGatheringState === "complete") done(); };
    });
  };
  try {
    await prepare(live.pc);
    // Safari beginnt mit einer ersten Verbindung mitunter gar nicht, Adressen zu sammeln; eine neue tut es.
    for (let again = 1; again <= 4 && liveVideo === live && live.pc.iceGatheringState === "new"; again++) {
      live.pc.close();
      live.pc = new RTCPeerConnection();
      await prepare(live.pc);
    }
    if (liveVideo !== live) return;
    const r = await api("/api/live-sessions", { method: "POST", body: JSON.stringify({ device_id: Number(d.id), offer: live.pc.localDescription.sdp }) });
    // Inzwischen geschlossen: die eben angelegte Sitzung sofort wieder beenden.
    if (liveVideo !== live) return void api("/api/live-sessions/" + r.id, { method: "DELETE" }).catch(() => {});
    live.id = r.id;
    live.timeout = setTimeout(async () => {
      if (liveVideo !== live) return;
      liveDiagnosis = "Versuch " + attempt + " ohne Bild: " + await liveStats(live.pc);
      fail("Kein Bild vom Gerät (Netz oder Firewall prüfen).");
    }, 10000);
    live.renewal = setInterval(() => api("/api/live-sessions/" + r.id, { method: "POST", body: "{}" }).catch(e => {
      if (liveVideo !== live) return;
      stopLive();
      $("#live-error").textContent = e.message + ". Zum Fortsetzen neu öffnen.";
    }), r.renew_after * 1000);
    await live.pc.setRemoteDescription({ type: "answer", sdp: r.answer });
  } catch (e) { fail(e.message + "."); }
}
