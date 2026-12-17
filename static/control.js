"use strict";
// Fernsteuerung in der Einzelansicht (docs/REMOTE_CONTROL.md). Kein automatischer Wiederaufbau:
// jede Unterbrechung beendet die Steuerung und nennt den Grund. Eingaben gehen nur in den DataChannel.
const CONTROL_SECONDS = 300, CONTROL_PING = 2000, CONTROL_CONNECT = 15000;
const CONTROL_MOVE = 34, CONTROL_WHEEL = 34; // ms: höchstens 30 Zeigerbewegungen und Radschritte je Sekunde
const CONTROL_RATE = 150;                    // Nachrichten je Sekunde; der Agent verwirft ab 200
const LONG_PRESS = 500, DRAG_SLOP = 10, SCROLL_STEP = 30, WHEEL_STEP = 40, TAP_AGAIN = 24; // ms bzw. CSS-Pixel
const KEYSYMS = { Backspace: 0xff08, Tab: 0xff09, Enter: 0xff0d, Escape: 0xff1b, Delete: 0xffff, Insert: 0xff63,
  ContextMenu: 0xff67, Home: 0xff50, ArrowLeft: 0xff51, ArrowUp: 0xff52, ArrowRight: 0xff53, ArrowDown: 0xff54,
  PageUp: 0xff55, PageDown: 0xff56, End: 0xff57 };
for (let n = 1; n <= 12; n++) KEYSYMS["F" + n] = 0xffbd + n;
const MODIFIER_KEYSYMS = { Shift: [0xffe1, 0xffe2], Control: [0xffe3, 0xffe4], Alt: [0xffe9, 0xffea], Meta: [0xffeb, 0xffec] };
// Halten diese Tasten, lehnt der Agent Text ab.
const TEXT_BLOCKING = new Set([...MODIFIER_KEYSYMS.Control, ...MODIFIER_KEYSYMS.Alt, ...MODIFIER_KEYSYMS.Meta]);
let control = null, controlMac = /Mac|iPad|iPhone/.test(navigator.platform);

const controlArea = $("#control-input"), controlStage = $("#live-stage");

function controlCapable(d) {
  const agent = agents.get(Number(d.id));
  return "RTCPeerConnection" in window && !!agent && agent.state === "verbunden" && agent.capabilities.includes("control");
}
function syncControlButton() {
  $("#control-start").classList.toggle("hidden", !(!control && liveDevice && $("#live-dialog").open && controlCapable(liveDevice)));
}

function controlUi(on) {
  $("#live-dialog").classList.toggle("controlling", on);
  for (const id of ["#control-bar", "#control-keys", "#control-help", "#control-input"]) $(id).classList.toggle("hidden", !on);
  if (on) controlStage.tabIndex = 0; else controlStage.removeAttribute("tabindex");
  controlArea.value = "";
  controlLatches(); controlFit(); syncControlButton();
}

// Die Bildschirmtastatur verdeckt auf dem iPad den unteren Teil: Der Dialog füllt nur den sichtbaren.
function controlFit() {
  const dialog = $("#live-dialog"), view = window.visualViewport;
  const typing = !!control && document.activeElement === controlArea;
  $("#control-keyboard").setAttribute("aria-pressed", String(typing));
  dialog.style.height = control && view ? view.height + "px" : "";
  dialog.style.top = control && view ? view.offsetTop + "px" : "";
  dialog.classList.toggle("keyboard-open", typing && !!view && window.innerHeight - view.height > 120);
}

async function startControl(d) {
  if (control || !controlCapable(d)) return;
  // Die Ansicht endet: Der Server erlaubt je Lehrkraft nur eine Einzelansicht oder Steuerung.
  stopLive(); clearInterval(liveTimer); liveRequest?.abort(); liveRequest = null;
  const c = control = { device: d, pc: new RTCPeerConnection(), channel: null, id: null, ready: false, misses: 0,
    queue: [], sent: [], held: new Map(), buttons: new Set(), at: { x: 0.5, y: 0.5 }, move: null, moved: 0,
    wheeled: 0, wheel: { x: 0, y: 0, at: 0 }, touches: new Map(), gesture: null, tap: null,
    typed: [], composing: false, option: null };
  showLiveVideo(true); $("#live-video").srcObject = null;
  $("#live-error").textContent = ""; $("#control-note").textContent = "";
  $("#control-who").textContent = "Steuerung wird aufgebaut …";
  $("#control-time").textContent = controlClock(CONTROL_SECONDS);
  controlUi(true); $("#control-stop").focus();
  const wire = pc => {
    // Vor createOffer angelegt, sonst fehlt die Anwendungszeile im Angebot.
    const channel = c.channel = pc.createDataChannel("input", { ordered: true });
    channel.onopen = () => controlReady(c, channel);
    channel.onclose = () => {
      if (control === c && c.channel === channel) endControl("Das Gerät hat die Steuerung beendet (2 Minuten ohne Eingabe, Abmeldung oder Abbruch).", { verify: true });
    };
    pc.ontrack = e => { if (control === c && c.pc === pc) $("#live-video").srcObject = e.streams[0] || new MediaStream([e.track]); };
    pc.onconnectionstatechange = () => {
      if (control === c && c.pc === pc && ["disconnected", "failed", "closed"].includes(pc.connectionState))
        endControl("Die Verbindung zum Gerät ist abgebrochen.", { verify: true });
    };
  };
  try {
    await liveOffer(c, wire, () => control === c);
    if (control !== c) return;
    const asked = Date.now(); // Der Server zählt die 5 Minuten frühestens ab hier.
    const body = JSON.stringify({ device_id: Number(d.id), offer: c.pc.localDescription.sdp, mode: "steuern" });
    const r = await liveApi("/api/live-sessions", { method: "POST", body }, 25000);
    if (control !== c) return void api("/api/live-sessions/" + r.id, { method: "DELETE" }).catch(() => {});
    c.id = r.id;
    c.countdown = setInterval(() => {
      const left = Math.ceil((asked + CONTROL_SECONDS * 1000 - Date.now()) / 1000);
      $("#control-time").textContent = controlClock(Math.max(0, left));
      if (left <= 0) endControl("Die Höchstdauer von 5 Minuten ist erreicht.");
    }, 250);
    c.renewal = setInterval(() => controlRenew(r.id).then(() => { c.misses = 0; }, e => {
      if (control !== c) return;
      if ([401, 403, 404].includes(e.status)) endControl(e.message.replace(/\.$/, "") + ".", { gone: true });
      else if (++c.misses >= 2) endControl("Verbindung zum Server verloren.");
    }), r.renew_after * 1000);
    c.connect = setTimeout(() => { if (control === c && !c.ready) endControl("Keine Verbindung zum Gerät (Netz oder Firewall prüfen).", { verify: true }); }, CONTROL_CONNECT);
    await c.pc.setRemoteDescription({ type: "answer", sdp: r.answer });
  } catch (e) {
    if (control !== c) return;
    const offline = !e.status && ["TypeError", "AbortError"].includes(e.name);
    endControl("Fernsteuerung nicht gestartet: " + (offline ? "Server nicht erreichbar" : e.message.replace(/\.$/, "")) + ".",
      { gone: [401, 403].includes(e.status) });
  }
}

const controlRenew = id => liveApi("/api/live-sessions/" + id, { method: "POST", body: "{}" }, 4000);
const controlClock = seconds => Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");

function controlReady(c, channel) {
  if (control !== c || c.channel !== channel) return;
  c.ready = true; clearTimeout(c.connect);
  $("#control-who").textContent = "● Du steuerst " + text(c.device.name);
  controlPing();
  c.ping = setInterval(controlPing, CONTROL_PING);
  // Auf Touch-Geräten würde das Textfeld sofort die Bildschirmtastatur öffnen.
  (matchMedia("(pointer:fine)").matches ? controlArea : controlStage).focus({ preventScroll: true });
}

// resume: zurück zur normalen Ansicht. gone: Der Server hat die Sitzung beendet oder ersetzt; dann nur
// Standbild, sonst verdrängen sich zwei Fenster gegenseitig. verify: vorher beim Server nachfragen.
async function endControl(reason, { resume = true, gone = false, verify = false } = {}) {
  const c = control;
  if (!c) return;
  c.queue.length = 0;
  controlRelease();
  if (c.channel?.readyState === "open") for (const message of c.queue) c.channel.send(JSON.stringify(message));
  control = null;
  clearTimeout(c.connect); clearInterval(c.renewal); clearInterval(c.ping); clearInterval(c.countdown);
  clearTimeout(c.flush); clearTimeout(c.moveTimer); clearTimeout(c.gesture?.timer);
  c.channel?.close(); c.pc.close();
  $("#live-video").srcObject = null;
  controlUi(false);
  $("#control-note").textContent = reason;
  if (verify && c.id) {
    try { await controlRenew(c.id); } catch (e) { gone = [401, 403, 404].includes(e.status); }
  }
  if (c.id && !gone) api("/api/live-sessions/" + c.id, { method: "DELETE", keepalive: true }).catch(() => {});
  const d = c.device;
  if (!resume || control || liveDevice !== d || !$("#live-dialog").open) return;
  if (gone) { showLiveVideo(false); $("#control-note").textContent = reason + " Angezeigt wird das Standbild. Zum Fortsetzen neu öffnen."; liveStills(""); }
  else if (liveViaAgent(d)) startLive(d);
  else { showLiveVideo(false); liveStills(""); }
  if (!$("#control-start").classList.contains("hidden")) $("#control-start").focus();
}

// --- Senden -----------------------------------------------------------------------------------------

function controlSend(message) {
  if (!control?.ready) return;
  control.queue.push(message);
  controlPump(control);
}
function controlPump(c) {
  if (control !== c || c.channel.readyState !== "open") return;
  const now = performance.now();
  while (c.sent.length && now - c.sent[0] >= 1000) c.sent.shift();
  while (c.queue.length && c.sent.length < CONTROL_RATE) { c.channel.send(JSON.stringify(c.queue.shift())); c.sent.push(now); }
  if (c.queue.length && !c.flush) c.flush = setTimeout(() => { c.flush = 0; controlPump(c); }, 50);
}
function controlPing() {
  if (control) controlSend({ t: "ping", h: [...new Set(control.held.values())], m: [...control.buttons] });
}

// --- Tasten -----------------------------------------------------------------------------------------

// Gehalten werden nur Umschalt, Strg, Alt und Super; source ist die physische Taste oder der Raster-Knopf.
function controlHold(source, keysym) {
  const c = control;
  if (!c?.ready || c.held.has(source)) return;
  const already = [...c.held.values()].includes(keysym);
  c.held.set(source, keysym);
  if (!already) controlSend({ t: "k", k: keysym, d: true });
  controlLatches();
}
function controlLift(source) {
  const c = control, keysym = c?.held.get(source);
  if (keysym === undefined) return;
  c.held.delete(source);
  if (![...c.held.values()].includes(keysym)) controlSend({ t: "k", k: keysym, d: false });
  controlLatches();
}
// Alle anderen Tasten: ein einzelnes Drücken, das der Agent sofort wieder loslässt.
const controlPress = keysym => controlSend({ t: "k", k: keysym, d: true });

function controlLatches() {
  for (const button of document.querySelectorAll("[data-latch]"))
    button.setAttribute("aria-pressed", String(!!control?.held.has("latch:" + button.dataset.latch)));
}

// Am Mac tippt die Wahltaste Zeichen. Als Alt geht sie erst mit einer Sondertaste oder einem Klick an das Gerät.
function controlFlushOption() {
  if (control?.option) controlHold(...control.option);
}

function controlRelease() {
  const c = control;
  if (!c) return;
  clearTimeout(c.gesture?.timer); c.gesture = null; c.touches.clear(); c.move = null; c.option = null;
  for (const button of [...c.buttons]) controlButton(button, false, c.at);
  for (const source of [...c.held.keys()]) controlLift(source);
  controlClearTyped();
}

// --- Text -------------------------------------------------------------------------------------------

// Der Agent verwirft eine ganze Nachricht, wenn ein Zeichen nicht druckbar ist (auch geschützte Leerzeichen).
const controlClean = value => value.replace(/\p{Zs}/gu, " ").replace(/(?![\n\t])[\p{C}\p{Zl}\p{Zp}]/gu, "");

function controlType(value) {
  const c = control;
  if (!c?.ready) return;
  const chars = [...controlClean(value).replace(/[\n\t]/g, "")];
  // Mit gehaltenem Strg/Alt nimmt der Agent keinen Text an: Buchstaben und Ziffern als Kombination senden.
  if ([...c.held.values()].some(k => TEXT_BLOCKING.has(k))) {
    for (const char of chars) if (/^[a-z0-9 ]$/i.test(char)) controlPress(char.charCodeAt(0));
    return;
  }
  for (let i = 0; i < chars.length; i += 64) controlSend({ t: "text", s: chars.slice(i, i + 64).join("") });
}

function controlClearTyped() {
  if (!control || control.composing) return;
  controlArea.value = ""; control.typed = [];
}

// Überträgt, was sich im Textfeld geändert hat: Eingabe, Komposition (tote Tasten), Autokorrektur, Diktat.
function controlSyncTyped() {
  const c = control;
  if (!c?.ready || c.composing) return;
  const next = [...controlClean(controlArea.value)];
  let same = 0;
  while (same < c.typed.length && same < next.length && c.typed[same] === next[same]) same++;
  for (let i = same; i < c.typed.length; i++) controlPress(KEYSYMS.Backspace);
  for (const part of next.slice(same).join("").split(/([\n\t])/)) {
    if (part === "\n") controlPress(KEYSYMS.Enter);
    else if (part === "\t") controlPress(KEYSYMS.Tab);
    else if (part) controlType(part);
  }
  c.typed = next;
  if (next.length > 200 || [...c.held.values()].some(k => TEXT_BLOCKING.has(k))) controlClearTyped();
}

const controlCaptured = target => target === controlArea || target === controlStage;

function controlKeyDown(e) {
  const c = control;
  if (!c) return;
  if (!controlCaptured(e.target)) {
    // Auf den Knöpfen gilt die Tastatur normal, nur Esc geht an das Gerät und schließt nie den Dialog.
    if (e.key === "Escape") { e.preventDefault(); controlPress(KEYSYMS.Escape); }
    return;
  }
  if (e.ctrlKey && e.altKey && e.shiftKey && e.code === "KeyB") {
    e.preventDefault(); controlRelease(); $("#control-stop").focus(); return;
  }
  if (e.key === "Escape") e.preventDefault();
  if (c.composing || e.isComposing || e.keyCode === 229 || e.key === "Dead" || e.key === "Process") return;
  if (!c.ready) return;
  // Windows meldet AltGr als Strg und Alt: das dabei gesendete Strg zurücknehmen.
  if (e.key === "AltGraph") { e.preventDefault(); controlLift("ControlLeft"); return; }
  const modifier = MODIFIER_KEYSYMS[e.key];
  if (modifier) {
    e.preventDefault();
    if (e.repeat || (controlMac && e.key === "Meta")) return;
    const keysym = modifier[e.location === 2 ? 1 : 0];
    if (controlMac && e.key === "Alt") c.option = [e.code, keysym];
    else controlHold(e.code, keysym);
    return;
  }
  if (controlMac && e.metaKey) {
    // Cmd wird für die üblichen Kurzbefehle zu Strg, alles andere bleibt beim Browser.
    if (!/^[cvxazs]$/i.test(e.key)) return;
    e.preventDefault();
    controlHold("cmd", MODIFIER_KEYSYMS.Control[0]); controlPress(e.key.toLowerCase().charCodeAt(0)); controlLift("cmd");
    controlClearTyped();
    return;
  }
  if (KEYSYMS[e.key]) {
    e.preventDefault(); controlFlushOption(); controlPress(KEYSYMS[e.key]); controlClearTyped(); return;
  }
  if ([...e.key].length !== 1) return;
  const plain = /^[a-z0-9 ]$/i.test(e.key);
  const altGr = e.getModifierState("AltGraph") || (!controlMac && e.ctrlKey && e.altKey && !plain);
  const latched = [...c.held.keys()].some(source => source.startsWith("latch:"));
  if (latched || (!altGr && (e.ctrlKey || e.metaKey || (e.altKey && !controlMac)))) {
    e.preventDefault();
    const fromCode = (/^(?:Key([A-Z])|(?:Digit|Numpad)([0-9]))$/.exec(e.code) || []).slice(1).find(Boolean);
    const char = plain ? e.key : fromCode?.toLowerCase();
    if (char) { controlFlushOption(); controlPress(char.charCodeAt(0)); }
    $("#control-note").textContent = char ? "" : "Diese Tastenkombination wird nicht übertragen.";
    controlClearTyped();
    return;
  }
  for (const [source, keysym] of [...c.held]) if (TEXT_BLOCKING.has(keysym)) controlLift(source);
  // Im Textfeld folgt ein input-Ereignis; auf der Bildfläche nicht.
  // AltGr-Zeichen kommen vom Tastenereignis: Ob das Textfeld sie bei gehaltenem Strg und Alt einfügt, hängt vom System ab.
  if (e.target !== controlArea || altGr) { e.preventDefault(); controlType(e.key); }
}

function controlKeyUp(e) {
  const c = control;
  if (!c || !(MODIFIER_KEYSYMS[e.key] || e.key === "AltGraph")) return;
  if (controlCaptured(e.target)) e.preventDefault(); // Alt allein öffnet sonst das Browsermenü.
  if (c.option?.[0] === e.code) c.option = null;
  controlLift(e.code);
}

// --- Zeiger -----------------------------------------------------------------------------------------

// Anteile am Videobild. Das Element ist größer als das Bild, wenn object-fit Ränder lässt.
function controlPoint(clientX, clientY) {
  const video = $("#live-video"), box = video.getBoundingClientRect(), w = video.videoWidth, h = video.videoHeight;
  if (!w || !h || !box.width || !box.height) return null;
  const scale = Math.min(box.width / w, box.height / h);
  const x = (clientX - box.left - (box.width - w * scale) / 2) / (w * scale);
  const y = (clientY - box.top - (box.height - h * scale) / 2) / (h * scale);
  const share = n => Math.round(Math.min(1, Math.max(0, n)) * 10000) / 10000;
  return { x: share(x), y: share(y), inside: x >= 0 && x <= 1 && y >= 0 && y <= 1 };
}

function controlMove(point) {
  const c = control;
  c.move = c.at = { x: point.x, y: point.y };
  if (c.moveTimer) return;
  c.moveTimer = setTimeout(() => {
    c.moveTimer = 0;
    if (control !== c || !c.move) return;
    c.moved = performance.now();
    controlSend({ t: "m", ...c.move });
    c.move = null;
  }, Math.max(0, CONTROL_MOVE - (performance.now() - c.moved)));
}
function controlButton(button, down, point) {
  const c = control;
  c.move = null; // Die Nachricht trägt die Position selbst.
  c.at = { x: point.x, y: point.y };
  down ? c.buttons.add(button) : c.buttons.delete(button);
  controlSend({ t: "b", b: button, d: down, x: point.x, y: point.y });
}
function controlClick(button, point) { controlButton(button, true, point); controlButton(button, false, point); }
function controlWheel(dx, dy) {
  const now = performance.now();
  if (now - control.wheeled < CONTROL_WHEEL) return false;
  control.wheeled = now;
  controlSend({ t: "w", dx, dy });
  return true;
}

function controlMouse(e) {
  const c = control, point = controlPoint(e.clientX, e.clientY);
  if (e.type === "pointerdown") {
    e.preventDefault();
    if (!point?.inside) return;
    try { controlStage.setPointerCapture(e.pointerId); } catch (error) { /* Zeiger schon weg */ }
    controlArea.focus({ preventScroll: true });
  }
  if (!point) return;
  // e.buttons deckt auch gleichzeitig gedrückte Tasten ab.
  const down = [[1, 1], [4, 2], [2, 3]].filter(([bit]) => e.buttons & bit).map(([, button]) => button);
  let changed = false;
  for (const button of [...c.buttons]) if (!down.includes(button)) { controlButton(button, false, point); changed = true; }
  if (point.inside && (e.type === "pointerdown" || e.button >= 0)) {
    for (const button of down) if (!c.buttons.has(button)) { controlFlushOption(); controlButton(button, true, point); changed = true; }
  }
  if (!changed && e.type === "pointermove" && point.inside) controlMove(point);
}

// Finger: Tippen = Klick, lang halten = Rechtsklick, ziehen = mit Taste ziehen, zwei Finger = scrollen.
function controlTouch(e) {
  const c = control, at = { x: e.clientX, y: e.clientY }, point = controlPoint(e.clientX, e.clientY);
  if (e.type === "pointerdown") {
    e.preventDefault();
    c.touches.set(e.pointerId, at);
    if (c.touches.size === 1) {
      if (!point?.inside) { c.gesture = { mode: "done" }; return; }
      const gesture = c.gesture = { mode: "pending", id: e.pointerId, start: at, point };
      gesture.timer = setTimeout(() => {
        if (control !== c || c.gesture !== gesture || gesture.mode !== "pending") return;
        gesture.mode = "done"; controlClick(3, gesture.point);
      }, LONG_PRESS);
    } else if (c.touches.size === 2) {
      clearTimeout(c.gesture?.timer);
      if (c.buttons.has(1)) controlButton(1, false, c.at);
      c.gesture = { mode: "scroll", x: 0, y: 0 };
      const [a, b] = [...c.touches.values()], middle = controlPoint((a.x + b.x) / 2, (a.y + b.y) / 2);
      if (middle?.inside) controlMove(middle); // gescrollt wird das Fenster unter den Fingern
    }
    return;
  }
  const gesture = c.gesture, before = c.touches.get(e.pointerId);
  if (!gesture || !before) return;
  if (e.type === "pointermove") {
    c.touches.set(e.pointerId, at);
    if (gesture.mode === "pending" && Math.hypot(at.x - gesture.start.x, at.y - gesture.start.y) > DRAG_SLOP) {
      clearTimeout(gesture.timer); gesture.mode = "drag";
      controlButton(1, true, gesture.point);
    }
    if (gesture.mode === "drag" && e.pointerId === gesture.id && point?.inside) controlMove(point);
    if (gesture.mode === "scroll" && c.touches.size === 2) {
      // Wie auf dem iPad: Finger nach oben scrollt nach unten.
      gesture.x += (before.x - at.x) / 2; gesture.y += (before.y - at.y) / 2;
      const dx = Math.abs(gesture.x) >= SCROLL_STEP ? Math.sign(gesture.x) : 0;
      const dy = Math.abs(gesture.y) >= SCROLL_STEP ? Math.sign(gesture.y) : 0;
      if ((dx || dy) && controlWheel(dx, dy)) { if (dx) gesture.x = 0; if (dy) gesture.y = 0; }
    }
    return;
  }
  // pointerup
  c.touches.delete(e.pointerId);
  if (gesture.mode === "pending") {
    clearTimeout(gesture.timer);
    // Zweites Tippen dicht daneben auf denselben Punkt, sonst erkennt das Gerät keinen Doppelklick.
    const again = c.tap && performance.now() - c.tap.at < 500 && Math.hypot(at.x - c.tap.x, at.y - c.tap.y) < TAP_AGAIN;
    const target = again ? c.tap.point : gesture.point;
    controlClick(1, target);
    c.tap = { at: performance.now(), x: at.x, y: at.y, point: target };
  } else if (gesture.mode === "drag" && e.pointerId === gesture.id) controlButton(1, false, point || c.at);
  if (!c.touches.size) c.gesture = null;
  else if (gesture.mode !== "drag") gesture.mode = "done";
}

function controlPointer(e) {
  if (!control?.ready) return;
  e.pointerType === "mouse" ? controlMouse(e) : controlTouch(e);
}

function controlScroll(e) {
  if (!control) return;
  e.preventDefault();
  const c = control, point = controlPoint(e.clientX, e.clientY);
  // Zusammenziehen auf dem Trackpad kommt als Rad mit Strg, ohne dass Strg gehalten wird.
  if (!c.ready || !point?.inside || (e.ctrlKey && ![...c.held.values()].some(k => MODIFIER_KEYSYMS.Control.includes(k)))) return;
  const unit = e.deltaMode ? WHEEL_STEP : 1, now = performance.now(), wheel = c.wheel;
  // Ein einzelner Raster nach einer Pause zählt immer, auch wenn das Gerät kleine Werte meldet.
  const fresh = now - wheel.at > 200;
  if (fresh) wheel.x = wheel.y = 0;
  wheel.at = now; wheel.x += e.deltaX * unit; wheel.y += e.deltaY * unit;
  const step = value => value && (fresh || Math.abs(value) >= WHEEL_STEP) ? Math.sign(value) : 0;
  const dx = step(wheel.x), dy = step(wheel.y);
  if (!dx && !dy) return;
  controlFlushOption();
  controlMove(point);
  if (controlWheel(dx, dy)) { if (dx) wheel.x = 0; if (dy) wheel.y = 0; }
}

// --- Bedienelemente ---------------------------------------------------------------------------------

$("#control-start").addEventListener("click", () => {
  if (!liveDevice) return;
  const dialog = $("#control-confirm"), d = liveDevice;
  $("#control-confirm-title").textContent = "„" + text(d.name) + "“ fernsteuern?";
  dialog.returnValue = ""; // Esc lässt den letzten Wert sonst stehen.
  dialog.addEventListener("close", () => {
    if (dialog.returnValue === "ok" && liveDevice === d && $("#live-dialog").open) startControl(d);
  }, { once: true });
  dialog.showModal();
});
$("#control-stop").addEventListener("click", () => endControl("Steuerung beendet."));

for (const type of ["pointerdown", "pointermove", "pointerup"]) controlStage.addEventListener(type, controlPointer);
controlStage.addEventListener("pointercancel", () => controlRelease());
controlStage.addEventListener("wheel", controlScroll, { passive: false });
for (const type of ["contextmenu", "auxclick", "dragstart"])
  controlStage.addEventListener(type, e => { if (control) e.preventDefault(); });

controlArea.addEventListener("compositionstart", () => { if (control) control.composing = true; });
controlArea.addEventListener("compositionend", () => { if (control) { control.composing = false; controlSyncTyped(); } });
controlArea.addEventListener("input", e => { if (!e.isComposing) controlSyncTyped(); });
controlArea.addEventListener("focus", controlFit);
controlArea.addEventListener("blur", controlFit);

// Die Knöpfe nehmen dem Textfeld den Fokus nicht weg, sonst klappt die Bildschirmtastatur zu.
$("#control-keys").addEventListener("mousedown", e => e.preventDefault());
$("#control-keyboard").addEventListener("click", () => {
  if (document.activeElement === controlArea) controlStage.focus({ preventScroll: true });
  else controlArea.focus({ preventScroll: true });
});
for (const button of document.querySelectorAll("#control-keys [data-key]"))
  button.addEventListener("click", () => { controlPress(KEYSYMS[button.dataset.key]); controlClearTyped(); });
for (const button of document.querySelectorAll("#control-keys [data-latch]"))
  button.addEventListener("click", () => {
    const source = "latch:" + button.dataset.latch;
    control?.held.has(source) ? controlLift(source) : controlHold(source, MODIFIER_KEYSYMS[button.dataset.latch][0]);
    controlClearTyped();
  });

window.addEventListener("keydown", controlKeyDown, true);
window.addEventListener("keyup", controlKeyUp, true);
window.addEventListener("blur", () => controlRelease());
document.addEventListener("visibilitychange", () => { if (document.hidden) controlRelease(); });
window.addEventListener("pagehide", () => endControl("Die Seite wurde verlassen.", { resume: false }));
window.visualViewport?.addEventListener("resize", controlFit);
window.visualViewport?.addEventListener("scroll", controlFit);
$("#live-dialog").addEventListener("cancel", e => { if (control) e.preventDefault(); });
$("#live-dialog").addEventListener("close", () => {
  if ($("#live-dialog").open) return; // inzwischen neu geöffnet
  $("#control-confirm").close();
  endControl("Die Ansicht wurde geschlossen.", { resume: false });
  $("#control-note").textContent = "";
  syncControlButton();
});
$("#logout").addEventListener("click", () => endControl("Abgemeldet.", { resume: false }));
