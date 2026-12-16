"use strict";
// Bewegte Vorschauen über den Agenten: höchstens STREAM_MAX gleichzeitig und nur für sichtbare Karten.
// Der Zustand hängt an der Gerätenummer; neu aufgebaute Karten übernehmen das laufende <video>.
// Alles ohne laufenden Strom bleibt beim Standbild über Veyon (preview.js).
const STREAM_MAX = 4, STREAM_SHOW_DELAY = 500, STREAM_HIDE_DELAY = 1000;
const STREAM_FIRST_FRAME = 12000, STREAM_FROZEN = 10000;
const STREAM_COOLDOWN = 60000, STREAM_COOLDOWN_MAX = 600000;
// So lange stabil, dann beginnt der Fehlerabstand wieder von vorn. Kürzer würden sich zwei Fenster
// derselben Lehrkraft im Minutentakt gegenseitig die Sitzungen wegnehmen.
const STREAM_STABLE = 300000;
// Der Server beendet jede Sitzung nach 10 Minuten: kurz vorher ohne Fehlerpause neu aufbauen.
const STREAM_RENEW_AFTER = 570000;
const streams = new Map(), streamFailures = new Map(), streamSeen = new Map();
const streamVisible = new Set();
let streamStarting = null, streamClosing = Promise.resolve(), streamHalted = false;

// Eigener Beobachter ohne Vorlauf: ein Strom läuft nur für wirklich sichtbare Karten.
const streamObserver = new IntersectionObserver(entries => {
  for (const { target, isIntersecting, intersectionRatio } of entries) {
    isIntersecting && intersectionRatio >= 0.25 ? streamVisible.add(target) : streamVisible.delete(target);
  }
  syncStreams();
}, { threshold: [0, 0.25] });

const streamBoxId = box => Number(box.firstChild.dataset.id);
function streamCapable(id) {
  const agent = agents.get(id);
  return !!agent && agent.state === "verbunden" && agent.capabilities.includes("preview");
}
function streamsAllowed() {
  return !streamHalted && !!csrf && !document.hidden && !$("#live-dialog").open && $("#live-previews").checked && "RTCPeerConnection" in window;
}

// Von previewFigure aufgerufen. Läuft schon ein Strom, zieht das <video> mit in die neue Karte.
function streamWatch(box) {
  streamObserver.observe(box);
  const adopt = () => {
    const s = streams.get(streamBoxId(box));
    if (s && !s.box.isConnected) streamAttach(s, box);
  };
  adopt();
  // Die Prüfungsaufsicht baut neue Karten, bevor die alten entfernt sind: nach dem Aufbau erneut prüfen.
  queueMicrotask(() => { if (box.isConnected) adopt(); });
}
function streamUnwatch(box) { streamObserver.unobserve(box); streamVisible.delete(box); }

function streamAttach(s, box) {
  const before = s.box;
  if (before !== box) { s.box = box; if (before) paintStream(before); }
  if (s.video.parentNode !== box) box.append(s.video);
  if (s.video.srcObject && s.video.paused) s.video.play().catch(() => {});
  paintStream(box);
}

// Kennzeichnung je Bild: bewegt, unterbrochen oder Standbild.
function paintStream(box) {
  const s = streams.get(streamBoxId(box)), live = !!s && s.box === box && s.playing;
  box.classList.toggle("is-live", live);
  box.querySelector(".shot-kind").textContent = live ? (s.stalled ? "Unterbrochen" : "Live")
    : agentsEnabled && box.firstChild.hasAttribute("src") ? "Standbild" : "";
}

function streamVideo(s, name) {
  const video = document.createElement("video");
  video.muted = true; video.autoplay = true; video.playsInline = true;
  video.setAttribute("muted", ""); video.setAttribute("playsinline", "");
  video.width = 320; video.height = 180;
  video.setAttribute("aria-label", "Live-Bild von " + name);
  const playing = () => {
    if (streams.get(s.id) !== s || video.paused || !video.videoWidth) return;
    clearTimeout(s.deadline); s.deadline = null;
    if (!s.playing) { s.playing = true; s.since = s.framesAt = Date.now(); }
    paintStream(s.box);
  };
  video.addEventListener("playing", playing);
  video.addEventListener("resize", playing);
  // Angehalten (z. B. vom Browser): nicht als live zeigen und nach der Frist aufgeben.
  video.addEventListener("pause", () => {
    if (streams.get(s.id) !== s || !video.paused || !s.playing) return;
    s.playing = false; paintStream(s.box);
    s.deadline ||= setTimeout(() => failStream(s), STREAM_FIRST_FRAME);
  });
  return video;
}

function wireStream(s, pc) {
  pc.ontrack = e => {
    if (streams.get(s.id) !== s || s.pc !== pc) return;
    s.video.srcObject = e.streams[0] || new MediaStream([e.track]);
    s.video.play().catch(() => {});
  };
  pc.onconnectionstatechange = () => {
    if (streams.get(s.id) !== s || s.pc !== pc) return;
    if (pc.connectionState === "connected") { clearTimeout(s.grace); s.grace = null; s.stalled = false; }
    else if (pc.connectionState === "disconnected" && !s.grace) { s.stalled = true; s.grace = setTimeout(() => failStream(s), LIVE_GRACE); }
    else if (pc.connectionState === "failed") return failStream(s);
    paintStream(s.box);
  };
}

function endStreamSession(session) {
  const done = liveApi("/api/live-sessions/" + session, { method: "DELETE", keepalive: true }, 5000).catch(() => {});
  streamClosing = Promise.all([streamClosing, done]);
}

function stopStream(id) {
  const s = streams.get(id);
  if (!s) return;
  streams.delete(id);
  clearTimeout(s.deadline); clearTimeout(s.grace); clearInterval(s.renewal);
  s.pc.close();
  // Auf einer geschlossenen Verbindung bleiben WebRTC-Versprechen offen: die Warteschlange nicht daran hängen.
  // Läuft die Anfrage an den Server noch, wartet der nächste Start auf ihre Antwort.
  if (streamStarting === s && !s.posting) streamStarting = null;
  s.video.srcObject = null; s.video.remove();
  if (s.session) endStreamSession(s.session);
  // Das Standbild von vor dem Strom ist veraltet: verwerfen und neu holen.
  if (s.since) { previewCache.delete(id); previewState.delete(id); }
  for (const img of previewWatched) if (Number(img.dataset.id) === id) paintPreview(img);
}
function stopStreams() { streamSeen.clear(); for (const id of [...streams.keys()]) stopStream(id); }
// Beim Abmelden: sofort beenden und bis zum Zurücksetzen nichts Neues starten.
function haltStreams() { streamHalted = true; stopStreams(); }
function streamForget(id) { stopStream(id); streamFailures.delete(id); }
function resetStreams() {
  stopStreams(); streamObserver.disconnect(); streamVisible.clear(); streamFailures.clear(); streamHalted = false;
}

// Nach einem Fehler Standbild; neuer Versuch frühestens nach 60 s, dann mit doppeltem Abstand.
function failStream(s) {
  if (streams.get(s.id) !== s) return;
  const count = (streamFailures.get(s.id)?.count || 0) + 1;
  streamFailures.set(s.id, { count, until: Date.now() + Math.min(STREAM_COOLDOWN * 2 ** (count - 1), STREAM_COOLDOWN_MAX) });
  stopStream(s.id);
}

// Ablehnung durch den Server (Grenze erreicht, Einzelansicht läuft): kein Fehler des Geräts, Abstand wächst nicht.
function refuseStream(s) {
  if (streams.get(s.id) !== s) return;
  streamFailures.set(s.id, { count: 0, until: Date.now() + STREAM_COOLDOWN });
  stopStream(s.id);
}

async function startStream(id, box) {
  const s = { id, pc: new RTCPeerConnection(), box: null, playing: false, stalled: false, misses: 0 };
  s.video = streamVideo(s, box.firstChild.dataset.name);
  streams.set(id, s); streamStarting = s; streamAttach(s, box);
  const current = () => streams.get(id) === s;
  try {
    // Frist auch für das Angebot: ein hängendes WebRTC-Versprechen hielte sonst alle weiteren Ströme auf.
    s.deadline = setTimeout(() => failStream(s), STREAM_FIRST_FRAME);
    await liveOffer(s, pc => wireStream(s, pc), current);
    clearTimeout(s.deadline); s.deadline = null;
    // Erst wenn frühere Sitzungen beendet sind, sonst zählt der Server sie noch mit.
    await streamClosing;
    if (!current()) return;
    const body = JSON.stringify({ device_id: id, offer: s.pc.localDescription.sdp, mode: "vorschau" });
    s.posting = true;
    // Angebote nacheinander: nach der Antwort darf der nächste Strom beginnen.
    const r = await liveApi("/api/live-sessions", { method: "POST", body }, 25000)
      .finally(() => { s.posting = false; if (streamStarting === s) streamStarting = null; });
    // Inzwischen nicht mehr gewünscht: die eben angelegte Sitzung sofort beenden.
    if (!current()) return endStreamSession(r.id);
    s.session = r.id;
    s.deadline = setTimeout(() => failStream(s), STREAM_FIRST_FRAME);
    s.started = Date.now();
    s.renewal = setInterval(() => liveRenew(r.id).then(() => { s.misses = 0; }, e => {
      // 404: beendet oder ersetzt. Auch dann pausieren, sonst verdrängen sich zwei Tabs gegenseitig.
      if ([401, 403, 404].includes(e.status) || ++s.misses >= 2) failStream(s);
    }), r.renew_after * 1000);
    await s.pc.setRemoteDescription({ type: "answer", sdp: r.answer });
  } catch (e) {
    if (streamStarting === s) streamStarting = null;
    e.status === 400 ? refuseStream(s) : failStream(s);
  }
}

// Steht das Bild trotz bestehender Verbindung, darf es nicht als live erscheinen.
async function checkFrames(s) {
  s.checkedAt = Date.now();
  let frames = null;
  try { (await s.pc.getStats()).forEach(x => { if (x.type === "inbound-rtp" && x.framesDecoded !== undefined) frames = x.framesDecoded; }); }
  catch (e) { return; }
  if (streams.get(s.id) !== s || !s.playing || frames === null) return;
  if (frames !== s.frames) { s.frames = frames; s.framesAt = Date.now(); }
  else if (Date.now() - s.framesAt >= STREAM_FROZEN) failStream(s);
}

// Sichtbare, geeignete Bilder in Seitenreihenfolge, je Gerät eines.
function streamWanted() {
  const wanted = new Map();
  const boxes = [...streamVisible].filter(box => box.isConnected).sort((a, b) => a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1);
  for (const box of boxes) {
    const id = streamBoxId(box);
    if (!wanted.has(id) && previewAuto(box.firstChild) && streamCapable(id)) wanted.set(id, box);
  }
  return wanted;
}

function syncStreams() {
  if (!streamsAllowed()) return stopStreams();
  const now = Date.now(), wanted = streamWanted();
  for (const [id, s] of [...streams]) {
    const box = wanted.get(id);
    if (s.started && now - s.started > STREAM_RENEW_AFTER) stopStream(id);
    else if (box) {
      s.hiddenSince = 0; streamAttach(s, box);
      if (s.playing) {
        if (now - s.since > STREAM_STABLE) streamFailures.delete(id);
        if (now - (s.checkedAt || 0) >= 2000) checkFrames(s);
      }
    } else if (!streamCapable(id) || !previewAuto(s.box.firstChild)) stopStream(id);
    // Kurze Gnadenfrist, damit Scrollen keine Sitzungen im Sekundentakt anlegt.
    else if (now - (s.hiddenSince ||= now) >= STREAM_HIDE_DELAY) stopStream(id);
  }
  for (const id of [...streamSeen.keys()]) if (!wanted.has(id)) streamSeen.delete(id);
  for (const id of wanted.keys()) if (!streamSeen.has(id)) streamSeen.set(id, now);
  if (streamStarting || streams.size >= STREAM_MAX) return;
  for (const [id, box] of wanted) {
    if (streams.has(id) || now - streamSeen.get(id) < STREAM_SHOW_DELAY || now < (streamFailures.get(id)?.until || 0)) continue;
    startStream(id, box);
    return;
  }
}

// Schalter „Bewegte Vorschauen“, je Browser gemerkt. localStorage kann gesperrt sein.
try { $("#live-previews").checked = localStorage.getItem("slmc-live-previews") !== "0"; } catch (e) {}
$("#live-previews").addEventListener("change", () => {
  try { localStorage.setItem("slmc-live-previews", $("#live-previews").checked ? "1" : "0"); } catch (e) {}
  streamFailures.clear(); syncStreams();
});
$("#auto-refresh").addEventListener("change", syncStreams);
document.addEventListener("visibilitychange", syncStreams);
window.addEventListener("pagehide", stopStreams);
setInterval(syncStreams, 250);
