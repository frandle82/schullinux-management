#!/bin/bash
# Ergänzt eine bestehende Nginx-Einrichtung um die Route für den Upload in Stücken (ab 0.17.0): PUT/HEAD/POST/DELETE auf /api/uploads und /api/uploads/<32 Hex>.
# Nur diese Route wird ohne Zwischenspeicherung (proxy_request_buffering off) und mit 9m je Anfrage (Abschnitt 8 MiB + Reserve) an das Backend gereicht;
# alle anderen Routen, die Obergrenze 100m (/api/files/upload), TLS und Zugriffsrechte bleiben unverändert. Eine ältere Anwendung kennt die Route nicht (404, harmlos).
# Eingefügt wird der Block unmittelbar vor dem Backend-Block "location /". Idempotent: ist der Block vorhanden, ändert das Skript nichts. Nur der exakt bekannte, von einer früheren SchulLinux-Version erzeugte Block mit `Connection ""` wird auf `Connection "close"` migriert; jeder andere abweichende Block bleibt unverändert (Exit 4).
# Vor jeder Änderung entsteht eine Sicherung; schlägt "nginx -t" oder das Neuladen fehl, wird sie zurückgespielt und mit "nginx -t" gegengeprüft.
# Aufruf als root: bash nginx-uploads.sh [--check]. Exit: 0 ok/nichts zu tun, 10 Ergänzung nötig (--check), 2 Rechte, 3 Datei fehlt, 4 manuell prüfen, 5/6 Rollback.
# Prüfhaken (SCHULLINUX_NGINX_CONF, _BIN, _RELOAD) gelten nur mit SCHULLINUX_TEST_MODE=1; sonst fester Produktivpfad und echtes nginx.
set -Eeuo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
if [[ ${SCHULLINUX_TEST_MODE:-0} == 1 ]]; then
  CONF=${SCHULLINUX_NGINX_CONF:-/etc/nginx/sites-available/schullinux}; NGINX=${SCHULLINUX_NGINX_BIN:-nginx}; RELOAD=${SCHULLINUX_NGINX_RELOAD:-1}
else
  CONF=/etc/nginx/sites-available/schullinux; NGINX=nginx; RELOAD=1
  [[ $EUID -eq 0 ]] || { echo "Bitte als root ausführen" >&2; exit 2; }
fi
CHECK=0; [[ ${1:-} == --check ]] && CHECK=1
[[ -f $CONF && ! -L $CONF ]] || { echo "Nginx-Konfiguration nicht gefunden oder Verknüpfung: $CONF (nichts geändert)" >&2; exit 3; }
tmp=$(mktemp "$CONF.new.XXXXXX"); trap 'rm -f -- "$tmp"' EXIT
set +e
python3 -I - "$CONF" "$tmp" <<'PY'
import re, sys
src, dst = sys.argv[1:3]
text = open(src, encoding="utf-8").read()
HEAD = 'location ~ "^/api/uploads(/[0-9a-f]{32})?$"'
BODY = [
    "client_max_body_size 9m;",
    "proxy_request_buffering off;",
    "proxy_http_version 1.1;",
    'proxy_set_header Connection "close";',
    "proxy_read_timeout 120s;",
    "proxy_send_timeout 120s;",
    "proxy_pass http://127.0.0.1:8000;",
    "proxy_set_header Host $host;",
    "proxy_set_header X-Real-IP $remote_addr;",
    "proxy_set_header X-Forwarded-Proto https;",
]
LEGACY_BODY = [
    "client_max_body_size 9m;",
    "proxy_request_buffering off;",
    "proxy_http_version 1.1;",
    'proxy_set_header Connection "";',
    "proxy_read_timeout 120s;",
    "proxy_send_timeout 120s;",
    "proxy_pass http://127.0.0.1:8000;",
    "proxy_set_header Host $host;",
    "proxy_set_header X-Real-IP $remote_addr;",
    "proxy_set_header X-Forwarded-Proto https;",
]
MANUAL = "Bitte von Hand ergänzen (siehe deployment/README.md, Abschnitt Upload in Stücken)."

def mask(t):
    """Gleich lang: Kommentare werden zu Leerzeichen, Inhalt von Zeichenketten zu 'x' (Klammern in Regex-Ausdrücken zählen nicht)."""
    out, q, com = [], None, False
    for ch in t:
        if com:
            if ch == "\n": com = False; out.append(ch)
            else: out.append(" ")
        elif q:
            if ch == q: q = None; out.append(ch)
            else: out.append("x" if ch != "\n" else ch)
        elif ch in "\"'": q = ch; out.append(ch)
        elif ch == "#": com = True; out.append(" ")
        else: out.append(ch)
    return "".join(out)

m_text = mask(text)
def blocks():
    for m in re.finditer(r"(?m)^[ \t]*location\b[^{};]*\{", m_text):
        depth, i = 1, m.end()
        while i < len(m_text) and depth:
            depth += {"{": 1, "}": -1}.get(m_text[i], 0); i += 1
        if depth: print("Unausgewogene Klammern in der Nginx-Konfiguration; " + MANUAL, file=sys.stderr); sys.exit(4)
        yield m, text[m.start():m.end() - 1], text[m.end():i - 1], m_text[m.end():i - 1], i
norm = lambda s: re.sub(r"\s+", " ", s).strip()
def directives(body): return {norm(d) for d in body.split(";") if d.strip()}
def expected(body): return {norm(mask(d).rstrip(";")) for d in body}
def upload_block(m):
    indent = re.match(r"[ \t]*", text[m.start():]).group(0)
    inner = indent + " "
    return indent + "# Upload in Stücken (ab 0.17.0, deployment/server/nginx-uploads.sh)\n" + indent + HEAD + " {\n" + "".join(inner + l + "\n" for l in BODY) + indent + "}\n"

found = [b for b in blocks()]
uploads = [b for b in found if "/api/uploads" in b[1]]
if uploads:
    # directives() arbeitet auf maskiertem Text; auch erwartete Werte maskieren,
    # damit nichtleere Zeichenketten wie Connection "close" idempotent bleiben.
    one = len(uploads) == 1 and norm(uploads[0][1]) == HEAD
    current = directives(uploads[0][3]) if one else set()
    ok = one and expected(BODY) <= current
    if ok:
        print("Route /api/uploads ist bereits eingerichtet; nichts zu tun."); sys.exit(0)
    # Ausschließlich der frühere, vollständig bekannte SchulLinux-Block darf
    # automatisch ersetzt werden. Das verhindert, dass ein lokaler Zusatz wie
    # alias/root/andere Header als vermeintliche Migration überschrieben wird.
    if one and current == expected(LEGACY_BODY):
        m, _, _, _, end = uploads[0]
        open(dst, "w", encoding="utf-8").write(text[:m.start()] + upload_block(m) + text[end:])
        print("Bekannte ältere Upload-Route wird auf Connection close migriert.")
        sys.exit(10)
    print("Ein location-Block für /api/uploads ist vorhanden, weicht aber ab; nichts geändert. " + MANUAL, file=sys.stderr); sys.exit(4)
anchors = [b for b in found if norm(b[1]) == "location /" and re.search(r"\bproxy_pass\s+http://127\.0\.0\.1:8000\b", b[3])]
if len(anchors) != 1:
    print("Erwartet wird genau ein Backend-Block 'location /' mit proxy_pass http://127.0.0.1:8000, gefunden: %d. " % len(anchors) + MANUAL, file=sys.stderr); sys.exit(4)
m = anchors[0][0]
open(dst, "w", encoding="utf-8").write(text[:m.start()] + upload_block(m) + text[m.start():])
sys.exit(10)
PY
code=$?
set -e
case $code in 0) exit 0;; 10) ;; *) exit "$code";; esac
(( CHECK )) && { echo "Ergänzung nötig (--check: nichts geändert)"; exit 10; }
backup="$CONF.bak-$(date +%Y%m%d-%H%M%S)-$$"
cp -p "$CONF" "$backup"
chmod --reference="$CONF" "$tmp" 2>/dev/null || chmod "$(stat -c %a "$CONF" 2>/dev/null || stat -f %Lp "$CONF")" "$tmp"
mv -f -- "$tmp" "$CONF"
if ! "$NGINX" -t >/dev/null 2>&1; then
  cp -p "$backup" "$CONF"
  if "$NGINX" -t >/dev/null 2>&1; then echo "nginx -t fehlgeschlagen; Sicherung zurückgespielt ($backup), Konfiguration gültig." >&2
  else echo "nginx -t schlägt auch mit der Sicherung fehl ($backup); die Konfiguration war schon vorher fehlerhaft." >&2; fi
  exit 5
fi
if [[ $RELOAD == 1 ]]; then
  if ! systemctl reload nginx; then
    cp -p "$backup" "$CONF"; "$NGINX" -t >/dev/null 2>&1 && systemctl reload nginx || true
    echo "Neuladen fehlgeschlagen; Sicherung zurückgespielt ($backup)." >&2; exit 6
  fi
fi
echo "Route /api/uploads ergänzt. Sicherung: $backup"
