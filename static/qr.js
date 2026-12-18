"use strict";
// QR-Code-Erzeugung ohne Fremdbibliothek: Bytemodus, Fehlerkorrektur M, Versionen 1 bis 10 (bis 213 Zeichen).
// Genutzt nur für die öffentliche Einrichtungsadresse; das Ergebnis ist eine Matrix aus Wahrheitswerten (qrMatrix) bzw. ein SVG (qrSvg).
const QR_ECC = [null, [16, 10, 1, 0], [28, 16, 1, 0], [44, 26, 1, 0], [32, 18, 2, 0], [43, 24, 2, 0], [27, 16, 4, 0], [31, 18, 4, 0], [38, 22, 2, 2], [36, 22, 3, 2], [43, 26, 4, 1]];
// je Version: Datenwörter je Block (kurz), Korrekturwörter je Block, Anzahl kurzer Blöcke, Anzahl langer Blöcke (je ein Datenwort länger)
const QR_ALIGN = [null, [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];
const QR_EXP = new Uint8Array(512), QR_LOG = new Uint8Array(256);
(() => { let x = 1; for (let i = 0; i < 255; i++) { QR_EXP[i] = x; QR_LOG[x] = i; x <<= 1; if (x & 256) x ^= 0x11d; } for (let i = 255; i < 512; i++) QR_EXP[i] = QR_EXP[i - 255]; })();
const qrMul = (a, b) => a && b ? QR_EXP[QR_LOG[a] + QR_LOG[b]] : 0;
function qrReedSolomon(data, degree) {
  let gen = [1];
  for (let i = 0; i < degree; i++) { const next = new Array(gen.length + 1).fill(0); gen.forEach((c, j) => { next[j] ^= c; next[j + 1] ^= qrMul(c, QR_EXP[i]); }); gen = next; }
  const rest = new Array(degree).fill(0);
  for (const byte of data) { const factor = byte ^ rest.shift(); rest.push(0); for (let i = 0; i < degree; i++) rest[i] ^= qrMul(gen[i + 1], factor); }
  return rest;
}
function qrBlocks(version) {
  const [short, ec, nShort, nLong] = QR_ECC[version];
  return { short, ec, nShort, nLong, capacity: short * nShort + (short + 1) * nLong };
}
function qrBits(bytes, version) {
  const bits = [], push = (value, length) => { for (let i = length - 1; i >= 0; i--) bits.push((value >>> i) & 1); };
  push(4, 4); push(bytes.length, version < 10 ? 8 : 16); bytes.forEach(b => push(b, 8));
  const capacityBits = qrBlocks(version).capacity * 8;
  push(0, Math.min(4, capacityBits - bits.length)); while (bits.length % 8) bits.push(0);
  for (let pad = 0xec; bits.length < capacityBits; pad ^= 0xec ^ 0x11) push(pad, 8);
  const words = []; for (let i = 0; i < bits.length; i += 8) words.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  return words;
}
function qrCodewords(words, version) {
  const { short, ec, nShort, nLong } = qrBlocks(version), blocks = [];
  let at = 0;
  for (let i = 0; i < nShort + nLong; i++) { const size = short + (i >= nShort ? 1 : 0), data = words.slice(at, at + size); at += size; blocks.push({ data, ec: qrReedSolomon(data, ec) }); }
  const out = [];
  for (let i = 0; i < short + 1; i++) blocks.forEach(b => { if (i < b.data.length) out.push(b.data[i]); });
  for (let i = 0; i < ec; i++) blocks.forEach(b => out.push(b.ec[i]));
  return out;
}
function qrBch(value, poly, bitsLen) {
  let rest = value << bitsLen;
  const top = (n => { let c = 0; while (n) { c++; n >>= 1; } return c; });
  while (top(rest) >= top(poly)) rest ^= poly << (top(rest) - top(poly));
  return (value << bitsLen) | rest;
}
function qrMatrix(text) {
  const bytes = [...new TextEncoder().encode(text)];
  let version = 0;
  for (let v = 1; v <= 10 && !version; v++) { const need = 4 + (v < 10 ? 8 : 16) + bytes.length * 8; if (need <= qrBlocks(v).capacity * 8) version = v; }
  if (!version) throw Error("Text zu lang für den QR-Code");
  const size = 17 + 4 * version, mod = Array.from({ length: size }, () => new Array(size).fill(false)), fn = Array.from({ length: size }, () => new Array(size).fill(false));
  const set = (x, y, dark) => { mod[y][x] = dark; fn[y][x] = true; };
  const finder = (cx, cy) => { for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) { const x = cx + dx, y = cy + dy; if (x < 0 || y < 0 || x >= size || y >= size) continue; const d = Math.max(Math.abs(dx), Math.abs(dy)); set(x, y, d !== 2 && d !== 4); } };
  finder(3, 3); finder(size - 4, 3); finder(3, size - 4);
  for (let i = 8; i < size - 8; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  const pos = QR_ALIGN[version];
  pos.forEach((px, i) => pos.forEach((py, j) => { if ((i === 0 && j === 0) || (i === 0 && j === pos.length - 1) || (i === pos.length - 1 && j === 0)) return; for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(px + dx, py + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1); }));
  const format = mask => { const bits = qrBch((0 << 3) | mask, 0x537, 10) ^ 0x5412, bit = i => ((bits >>> i) & 1) === 1;
    for (let i = 0; i <= 5; i++) set(8, i, bit(i)); set(8, 7, bit(6)); set(8, 8, bit(7)); set(7, 8, bit(8)); for (let i = 9; i < 15; i++) set(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i++) set(size - 1 - i, 8, bit(i)); for (let i = 8; i < 15; i++) set(8, size - 15 + i, bit(i)); set(8, size - 8, true); };
  format(0);
  if (version >= 7) { const bits = qrBch(version, 0x1f25, 12); for (let i = 0; i < 18; i++) { const dark = ((bits >>> i) & 1) === 1, a = size - 11 + (i % 3), b = Math.floor(i / 3); set(a, b, dark); set(b, a, dark); } }
  const data = qrCodewords(qrBits(bytes, version), version);
  let bitIndex = 0; const dataBit = () => { const i = bitIndex++; return i < data.length * 8 && ((data[i >>> 3] >>> (7 - (i & 7))) & 1) === 1; };
  for (let right = size - 1; right >= 1; right -= 2) { if (right === 6) right = 5;
    for (let v = 0; v < size; v++) for (let j = 0; j < 2; j++) { const x = right - j, upward = ((right + 1) & 2) === 0, y = upward ? size - 1 - v : v; if (!fn[y][x]) mod[y][x] = dataBit(); } }
  const masks = [(x, y) => (x + y) % 2 === 0, (x, y) => y % 2 === 0, (x, y) => x % 3 === 0, (x, y) => (x + y) % 3 === 0, (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0,
    (x, y) => (x * y) % 2 + (x * y) % 3 === 0, (x, y) => ((x * y) % 2 + (x * y) % 3) % 2 === 0, (x, y) => ((x + y) % 2 + (x * y) % 3) % 2 === 0];
  const apply = mask => { for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (!fn[y][x] && masks[mask](x, y)) mod[y][x] = !mod[y][x]; };
  const penalty = () => {
    let total = 0;
    const runs = line => { let score = 0, run = 1; for (let i = 1; i < line.length; i++) { if (line[i] === line[i - 1]) { run++; if (run === 5) score += 3; else if (run > 5) score++; } else run = 1; } return score; };
    for (let i = 0; i < size; i++) { total += runs(mod[i]); total += runs(mod.map(row => row[i])); }
    for (let y = 0; y < size - 1; y++) for (let x = 0; x < size - 1; x++) { const c = mod[y][x]; if (c === mod[y][x + 1] && c === mod[y + 1][x] && c === mod[y + 1][x + 1]) total += 3; }
    const pat = [true, false, true, true, true, false, true, false, false, false, false], pat2 = [...pat].reverse(), match = (line, p, at) => p.every((v, k) => line[at + k] === v);
    for (let i = 0; i < size; i++) for (let at = 0; at + 11 <= size; at++) { const col = mod.map(row => row[i]); if (match(mod[i], pat, at) || match(mod[i], pat2, at)) total += 40; if (match(col, pat, at) || match(col, pat2, at)) total += 40; }
    const dark = mod.flat().filter(Boolean).length; total += Math.floor(Math.abs(dark * 20 - size * size * 10) / (size * size)) * 10; return total;
  };
  let best = 0, bestScore = Infinity;
  for (let m = 0; m < 8; m++) { apply(m); format(m); const s = penalty(); if (s < bestScore) { bestScore = s; best = m; } apply(m); }
  apply(best); format(best);
  return mod;
}
// SVG aus Rechtecken je Modul mit vier Modulen Ruhezone; Attribute statt style, damit die Inhaltssicherheitsrichtlinie nichts blockiert.
function qrSvg(text, label) {
  const m = qrMatrix(text), n = m.length, ns = "http://www.w3.org/2000/svg", q = 4, svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${n + 2 * q} ${n + 2 * q}`); svg.setAttribute("role", "img"); svg.setAttribute("aria-label", label || "QR-Code"); svg.setAttribute("shape-rendering", "crispEdges");
  const back = document.createElementNS(ns, "rect"); back.setAttribute("width", n + 2 * q); back.setAttribute("height", n + 2 * q); back.setAttribute("fill", "#fff"); svg.append(back);
  const path = document.createElementNS(ns, "path"); let d = "";
  m.forEach((row, y) => row.forEach((dark, x) => { if (dark) d += `M${x + q} ${y + q}h1v1h-1z`; }));
  path.setAttribute("d", d); path.setAttribute("fill", "#000"); svg.append(path); return svg;
}
if (typeof module !== "undefined") module.exports = { qrMatrix };
