"use strict";
// Bildvorschauen für Übersicht und Prüfungsaufsicht: nur sichtbare Bilder laden, höchstens
// PREVIEW_PARALLEL gleichzeitig, nach Fehlern mit doppeltem Abstand. Die Einzelansicht hat Vorrang.
const PREVIEW_PARALLEL = 4, PREVIEW_MAX_WAIT = 300;
const previewCache = new Map(), previewState = new Map(), previewRunning = new Map();
const previewWatched = new Set(), previewVisible = new Set();

const previewObserver = new IntersectionObserver(entries => {
  for (const { target, isIntersecting } of entries) {
    if (!isIntersecting) { previewVisible.delete(target); continue; }
    previewVisible.add(target); paintPreview(target);
  }
  pumpPreviews();
}, { rootMargin: "200px 0px" });

// data-every am Bild setzt einen festen Abstand (Prüfungsaufsicht), sonst gilt die Einstellung der Übersicht.
const previewEvery = img => Number(img.dataset.every || $("#refresh-interval").value);
const previewAuto = img => !!img.dataset.every || $("#auto-refresh").checked;
const previewWait = (img, fails) => fails ? Math.min(previewEvery(img) * 2 ** fails, PREVIEW_MAX_WAIT) : previewEvery(img);

function previewFigure(d, every) {
  const box = document.createElement("div"), img = document.createElement("img"), note = document.createElement("p");
  const kind = document.createElement("span");
  box.className = "shot"; note.className = "shot-note"; kind.className = "shot-kind";
  img.alt = "Bildschirm von " + text(d.name); img.dataset.id = d.id; img.dataset.name = text(d.name); img.width = 320; img.height = 180;
  if (every) img.dataset.every = every;
  box.append(img, note, kind);
  previewWatched.add(img); previewObserver.observe(img); paintPreview(img); streamWatch(box);
  return box;
}

function paintPreview(img) {
  const id = Number(img.dataset.id), state = previewState.get(id), note = img.nextElementSibling;
  let shot = previewCache.get(id);
  // Ein altes Bild darf nicht als Live-Bild erscheinen.
  if (shot && previewAuto(img) && Date.now() - shot.at > Math.max(3 * previewEvery(img), 60) * 1000) { previewCache.delete(id); shot = null; }
  note.title = "";
  if (shot) { img.src = shot.url; note.textContent = ""; return paintStream(img.parentNode); }
  img.removeAttribute("src"); paintStream(img.parentNode);
  if (!state || !state.fails) { note.textContent = "Bild wird geladen …"; return; }
  const next = previewAuto(img) ? "Neuer Versuch nach " + previewWait(img, state.fails) + "\u00a0s." : "„Aktualisieren“ versucht es erneut.";
  note.textContent = "Kein Bild: " + state.error.slice(0, 80).replace(/\.$/, "") + ". " + next;
  note.title = state.error;
}

function previewDue(img, now) {
  const id = Number(img.dataset.id), state = previewState.get(id);
  // Läuft ein Kartenstrom, braucht das Gerät kein Standbild.
  if (previewRunning.has(id) || streams.get(id)?.playing) return false;
  if (!state) return true;
  return previewAuto(img) && now - state.at >= previewWait(img, state.fails) * 1000;
}

function pumpPreviews() {
  for (const img of previewWatched) if (!img.isConnected) { previewObserver.unobserve(img); streamUnwatch(img.parentNode); previewWatched.delete(img); previewVisible.delete(img); }
  if (!csrf || document.hidden || $("#live-dialog").open) return;
  const now = Date.now(), due = new Set();
  for (const img of previewVisible) if (previewDue(img, now)) due.add(Number(img.dataset.id));
  const oldestFirst = [...due].sort((a, b) => (previewState.get(a)?.at || 0) - (previewState.get(b)?.at || 0));
  oldestFirst.slice(0, Math.max(0, PREVIEW_PARALLEL - previewRunning.size)).forEach(fetchPreview);
}

async function fetchPreview(id) {
  const control = new AbortController(); previewRunning.set(id, control);
  try {
    const url = await imageDataUrl(await screenBlob(id, { preview: true, signal: control.signal }));
    if (control.signal.aborted) return;
    previewCache.set(id, { url, at: Date.now() }); previewState.set(id, { at: Date.now(), fails: 0 });
  } catch (e) {
    if (control.signal.aborted) return;
    previewCache.delete(id);
    previewState.set(id, { at: Date.now(), fails: (previewState.get(id)?.fails || 0) + 1, error: e.message });
  } finally {
    if (previewRunning.get(id) === control) {
      previewRunning.delete(id);
      for (const img of previewWatched) if (Number(img.dataset.id) === id) paintPreview(img);
      pumpPreviews();
    }
  }
}

function abortPreviews() { for (const control of previewRunning.values()) control.abort(); previewRunning.clear(); }
// Nach einem Online-/Offline-Wechsel gilt der Fehlerabstand nicht mehr.
function previewForget(id) { streamForget(id); previewRunning.get(id)?.abort(); previewRunning.delete(id); previewState.delete(id); previewCache.delete(id); }
function resetPreviews() {
  resetStreams(); abortPreviews(); previewObserver.disconnect();
  for (const set of [previewCache, previewState, previewWatched, previewVisible]) set.clear();
}
function refreshScreens() {
  if (document.hidden || $("#live-dialog").open) return;
  previewState.clear(); pumpPreviews();
  if (previewVisible.size) message("Sichtbare Bildschirmvorschauen werden aktualisiert");
}
function autoRefresh() { clearInterval(timer); timer = setInterval(pumpPreviews, 1000); }

$("#refresh").addEventListener("click", refreshScreens);
$("#auto-refresh").addEventListener("change", pumpPreviews);
$("#refresh-interval").addEventListener("change", pumpPreviews);
document.addEventListener("visibilitychange", pumpPreviews);
