"""Der QR-Code der Einrichtungsseite (static/qr.js) wird mit Node erzeugt und in Python unabhängig zurückgelesen:
Formatinformation, Maske, Datenreihenfolge, Blockaufteilung und Reed-Solomon-Prüfsummen müssen zum Text passen.
Eine echte Kamera- oder Scanner-Prüfung ersetzt das nicht (siehe docs/TESTING.md); für die Entwicklung wurde zusätzlich mit OpenCV dekodiert."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
# Versionstabelle Stufe M: (Datenwörter je kurzem Block, Korrekturwörter je Block, kurze Blöcke, lange Blöcke)
BLOCKS = {1: (16, 10, 1, 0), 2: (28, 16, 1, 0), 3: (44, 26, 1, 0), 4: (32, 18, 2, 0), 5: (43, 24, 2, 0), 6: (27, 16, 4, 0), 7: (31, 18, 4, 0), 8: (38, 22, 2, 2), 9: (36, 22, 3, 2), 10: (43, 26, 4, 1)}
EXP, LOG = [0] * 512, [0] * 256
x = 1
for i in range(255):
    EXP[i], LOG[x] = x, i
    x <<= 1
    if x & 256:
        x ^= 0x11D
for i in range(255, 512):
    EXP[i] = EXP[i - 255]
MASKS = [lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0, lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
         lambda x, y: (x * y) % 2 + (x * y) % 3 == 0, lambda x, y: ((x * y) % 2 + (x * y) % 3) % 2 == 0, lambda x, y: ((x + y) % 2 + (x * y) % 3) % 2 == 0]
ALIGN = {2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}


def rs_remainder(data, degree):
    gen = [1]
    for i in range(degree):
        nxt = [0] * (len(gen) + 1)
        for j, c in enumerate(gen):
            nxt[j] ^= c
            if c:
                nxt[j + 1] ^= EXP[LOG[c] + i]
        gen = nxt
    rest = [0] * degree
    for byte in data:
        factor = byte ^ rest.pop(0)
        rest.append(0)
        for i in range(degree):
            if gen[i + 1] and factor:
                rest[i] ^= EXP[LOG[gen[i + 1]] + LOG[factor]]
    return rest


def function_modules(version, size):
    fn = [[False] * size for _ in range(size)]

    def box(x0, y0, w, h):
        for y in range(max(0, y0), min(size, y0 + h)):
            for x in range(max(0, x0), min(size, x0 + w)):
                fn[y][x] = True
    box(0, 0, 9, 9); box(size - 8, 0, 8, 9); box(0, size - 8, 9, 8)
    for i in range(size):
        fn[6][i] = fn[i][6] = True
    pos = ALIGN.get(version, [])
    for i, px in enumerate(pos):
        for j, py in enumerate(pos):
            if (i == 0 and j == 0) or (i == 0 and j == len(pos) - 1) or (i == len(pos) - 1 and j == 0):
                continue
            box(px - 2, py - 2, 5, 5)
    if version >= 7:
        box(size - 11, 0, 3, 6); box(0, size - 11, 6, 3)
    return fn


def read_back(matrix):
    size = len(matrix)
    version = (size - 17) // 4
    fmt = 0
    for i in range(15):
        # erste Kopie der Formatinformation (links oben)
        x, y = (8, i) if i < 6 else (8, 7) if i == 6 else (8, 8) if i == 7 else (7, 8) if i == 8 else (14 - i, 8)
        fmt |= int(matrix[y][x]) << i
    fmt ^= 0x5412
    assert fmt >> 13 == 0, 'Fehlerkorrekturstufe M erwartet'
    mask = (fmt >> 10) & 7
    fn = function_modules(version, size)
    bits = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for v in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - v if ((right + 1) & 2) == 0 else v
                if not fn[y][x]:
                    bits.append(matrix[y][x] ^ MASKS[mask](x, y))
        right -= 2
    words = [int(''.join(str(int(b)) for b in bits[i:i + 8]), 2) for i in range(0, len(bits) - 7, 8)]
    short, ec, n_short, n_long = BLOCKS[version]
    total = (short * n_short + (short + 1) * n_long) + ec * (n_short + n_long)
    words = words[:total]
    sizes = [short] * n_short + [short + 1] * n_long
    data_blocks = [[] for _ in sizes]
    at = 0
    for i in range(short + 1):
        for b, n in enumerate(sizes):
            if i < n:
                data_blocks[b].append(words[at]); at += 1
    ec_blocks = [[] for _ in sizes]
    for i in range(ec):
        for b in range(len(sizes)):
            ec_blocks[b].append(words[at]); at += 1
    return version, data_blocks, ec_blocks


@unittest.skipUnless(NODE, 'Node.js fehlt: QR-Prüfung übersprungen')
class QrTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        texts = ['https://10.1.1.26:8443/setup', 'https://schullinux-server.schule.lan:8443/setup', 'A' * 14, 'B' * 26, 'https://x/' + 'c' * 40, 'https://x/' + 'd' * 70, 'https://x/' + 'e' * 100,
                 'https://x/' + 'f' * 120, 'https://x/' + 'g' * 150, 'https://x/' + 'h' * 190, 'https://x/' + 'i' * 200, 'https://schüle.example/setup', 'https://x/' + 'j' * 90]
        script = ('const {qrMatrix}=require(process.argv[1]);const t=JSON.parse(process.argv[2]);console.log(JSON.stringify(t.map(x=>qrMatrix(x).map(r=>r.map(Number)))));')
        out = subprocess.run([NODE, '-e', script, str(ROOT / 'static/qr.js'), json.dumps(texts)], check=True, capture_output=True, text=True, timeout=60).stdout
        cls.cases = list(zip(texts, json.loads(out)))

    def test_every_version_reads_back_to_the_text_with_valid_reed_solomon_blocks(self):
        versions = set()
        for text, matrix in self.cases:
            version, data_blocks, ec_blocks = read_back(matrix)
            versions.add(version)
            for data, ec in zip(data_blocks, ec_blocks):
                self.assertEqual(rs_remainder(data, len(ec)), ec, f'Korrekturwörter falsch bei {text[:30]}')
            flat = [w for block in data_blocks for w in block]
            bits = ''.join(f'{w:08b}' for w in flat)
            self.assertEqual(bits[:4], '0100', 'Bytemodus erwartet')
            count_bits = 8 if version < 10 else 16
            length = int(bits[4:4 + count_bits], 2)
            body = bytes(int(bits[4 + count_bits + 8 * i:12 + count_bits + 8 * i], 2) for i in range(length))
            self.assertEqual(body.decode('utf-8'), text)
        self.assertEqual(versions, set(range(1, 11)), 'alle Versionen 1 bis 10 müssen vorkommen')

    def test_finder_patterns_timing_and_dark_module(self):
        for text, matrix in self.cases:
            size = len(matrix)
            for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
                for dy in range(-3, 4):
                    for dx in range(-3, 4):
                        d = max(abs(dx), abs(dy))
                        self.assertEqual(matrix[cy + dy][cx + dx], 0 if d == 2 else 1, text)
            for i in range(8, size - 8):
                self.assertEqual(matrix[6][i], 1 - i % 2)
                self.assertEqual(matrix[i][6], 1 - i % 2)
            self.assertEqual(matrix[size - 8][8], 1, 'festes dunkles Modul')

    def test_too_long_text_is_refused(self):
        script = 'const {qrMatrix}=require(process.argv[1]);try{qrMatrix("x".repeat(214));console.log("no error")}catch(e){console.log("error:"+e.message)}'
        out = subprocess.run([NODE, '-e', script, str(ROOT / 'static/qr.js')], check=True, capture_output=True, text=True, timeout=30).stdout
        self.assertTrue(out.startswith('error:'), out)


if __name__ == '__main__':
    unittest.main()
