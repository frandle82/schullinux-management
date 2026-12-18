#!/bin/bash
# Ergänzt eine bestehende Nginx-Einrichtung um "proxy_set_header X-Real-IP $remote_addr;" (ab 0.15.1: Begrenzung der Registrierungsversuche je Adresse).
# Geändert wird nur der location-Block, der an das Backend (proxy_pass http://127.0.0.1:8000) weiterleitet. Idempotent: ist die Zeile dort vorhanden,
# ändert das Skript nichts. Vor jeder Änderung entsteht eine Sicherung; schlägt "nginx -t" fehl, wird sie zurückgespielt und mit "nginx -t" gegengeprüft.
# Aufruf als root: bash nginx-real-ip.sh [--check]. Exit: 0 ok/nichts zu tun, 10 Ergänzung nötig (--check), 2 Rechte, 3 Datei fehlt, 4 manuell prüfen, 5/6 Rollback.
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
WANTED = "proxy_set_header X-Real-IP $remote_addr;"
BLOCK = re.compile(r"(?m)^(?P<head>[ \t]*location\b[^{};]*)\{(?P<body>[^{}]*)\}")
def active(body):
    return "\n".join(line.split("#", 1)[0] for line in body.splitlines())
targets = [m for m in BLOCK.finditer(text) if re.search(r"\bproxy_pass\s+http://127\.0\.0\.1:8000\b", active(m["body"]))]
if not targets:
    print("Kein location-Block mit proxy_pass http://127.0.0.1:8000 gefunden; bitte von Hand ergänzen: " + WANTED, file=sys.stderr); sys.exit(4)
pending = []
for m in targets:
    body = active(m["body"])
    if re.search(r"proxy_set_header\s+X-Real-IP\s+\$remote_addr\s*;", body):
        continue
    if re.search(r"proxy_set_header\s+X-Real-IP\b", body):
        print("X-Real-IP ist mit anderem Wert gesetzt; bitte von Hand prüfen (nichts geändert).", file=sys.stderr); sys.exit(4)
    if not re.search(r"proxy_set_header\s+Host\s+\$host\s*;", body):
        print("Ankerzeile 'proxy_set_header Host $host;' fehlt im Backend-Block; bitte von Hand ergänzen: " + WANTED, file=sys.stderr); sys.exit(4)
    pending.append(m)
if not pending:
    print("X-Real-IP ist bereits gesetzt; nichts zu tun."); sys.exit(0)
out, last = [], 0
for m in pending:
    body = re.sub(r"(?m)^(?P<pre>[^#\n]*proxy_set_header[ \t]+Host[ \t]+\$host[ \t]*;)", lambda x: x.group(0) + " " + WANTED, m["body"], count=1)
    out.append(text[last:m.start("body")] + body); last = m.end("body")
open(dst, "w", encoding="utf-8").write("".join(out) + text[last:])
sys.exit(10)
PY
code=$?
set -e
case $code in 0) echo "X-Real-IP ist bereits gesetzt; nichts zu tun."; exit 0;; 10) ;; *) exit "$code";; esac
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
echo "X-Real-IP ergänzt. Sicherung: $backup"
