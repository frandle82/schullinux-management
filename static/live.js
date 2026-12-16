"use strict";
// Live-Einzelansicht über den Agenten (WebRTC). Fällt auf das Standbild über Veyon zurück.
let liveVideo = null;
const LIVE_TRIES = 3;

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
  try {
    live.pc.addTransceiver("video", { direction: "recvonly" });
    live.pc.ontrack = e => { $("#live-video").srcObject = e.streams[0] || new MediaStream([e.track]); };
    live.pc.onconnectionstatechange = () => {
      if (liveVideo !== live) return;
      if (live.pc.connectionState === "connected") { clearTimeout(live.timeout); $("#live-error").textContent = ""; }
      if (live.pc.connectionState === "failed") fail("Die Verbindung zum Gerät ist abgebrochen.");
    };
    await live.pc.setLocalDescription(await live.pc.createOffer());
    await new Promise(done => {
      setTimeout(done, 2000);
      live.pc.onicegatheringstatechange = () => { if (live.pc.iceGatheringState === "complete") done(); };
    });
    if (liveVideo !== live) return;
    const r = await api("/api/live-sessions", { method: "POST", body: JSON.stringify({ device_id: Number(d.id), offer: live.pc.localDescription.sdp }) });
    // Inzwischen geschlossen: die eben angelegte Sitzung sofort wieder beenden.
    if (liveVideo !== live) return void api("/api/live-sessions/" + r.id, { method: "DELETE" }).catch(() => {});
    live.id = r.id;
    live.timeout = setTimeout(() => fail("Kein Bild vom Gerät (Netz oder Firewall prüfen)."), 10000);
    live.renewal = setInterval(() => api("/api/live-sessions/" + r.id, { method: "POST", body: "{}" }).catch(e => {
      if (liveVideo !== live) return;
      stopLive();
      $("#live-error").textContent = e.message + ". Zum Fortsetzen neu öffnen.";
    }), r.renew_after * 1000);
    await live.pc.setRemoteDescription({ type: "answer", sdp: r.answer });
  } catch (e) { fail(e.message + "."); }
}
