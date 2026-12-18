#!/bin/bash
# Prueft deployment/server/nginx-real-ip.sh mit einer Nginx-Attrappe: Ergaenzung, Idempotenz, Rollback bei "nginx -t"-Fehler, fremder Wert.
set -Eeuo pipefail
root=$(mktemp -d); trap 'rm -rf "$root"' EXIT
script="$PWD/deployment/server/nginx-real-ip.sh"
mkdir -p "$root/bin"
cat >"$root/bin/nginx" <<STUB
#!/bin/bash
[[ \$1 == -t ]] || exit 9
echo "nginx -t" >>"$root/calls.log"
[[ -e "$root/fail" ]] && { grep -q 'X-Real-IP' "$root/site.conf" && exit 1; }
[[ -e "$root/broken" ]] && exit 1
exit 0
STUB
chmod +x "$root/bin/nginx"
old_conf() { cat >"$root/site.conf" <<'CONF'
server {
 listen 8443 ssl;
 location / { proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host; proxy_set_header X-Forwarded-Proto https; }
}
CONF
chmod 640 "$root/site.conf"; }
run() { SCHULLINUX_TEST_MODE=1 SCHULLINUX_NGINX_CONF="$root/site.conf" SCHULLINUX_NGINX_BIN="$root/bin/nginx" SCHULLINUX_NGINX_RELOAD=0 bash "$script" "$@"; }
fail() { echo "FEHLER: $*" >&2; exit 1; }

old_conf
set +e; run --check >/dev/null; code=$?; set -e
[[ $code == 10 ]] || fail "--check muss 10 liefern, war $code"
grep -q X-Real-IP "$root/site.conf" && fail "--check darf nichts aendern"

run >/dev/null || fail "Ergaenzung schlug fehl"
[[ $(grep -c 'proxy_set_header X-Real-IP \$remote_addr;' "$root/site.conf") == 1 ]] || fail "Zeile fehlt oder doppelt"
[[ $(grep -c . "$root/site.conf") == 4 ]] || fail "unerwartete Zeilenzahl"
ls "$root"/site.conf.bak-* >/dev/null || fail "Sicherung fehlt"
[[ $(stat -c %a "$root/site.conf" 2>/dev/null || stat -f %Lp "$root/site.conf") == 640 ]] || fail "Dateirechte veraendert"
n=$(ls "$root"/site.conf.bak-* | wc -l)
run >/dev/null || fail "zweiter Lauf schlug fehl"
[[ $(grep -c X-Real-IP "$root/site.conf") == 1 ]] || fail "nicht idempotent"
[[ $(ls "$root"/site.conf.bak-* | wc -l) == "$n" ]] || fail "zweiter Lauf legte eine Sicherung an"

# Rollback: nginx -t scheitert mit der Aenderung
rm -f "$root"/site.conf.bak-*; old_conf; cp "$root/site.conf" "$root/original"; : >"$root/fail"
set +e; run >/dev/null 2>"$root/err"; code=$?; set -e
[[ $code == 5 ]] || fail "Rollback-Lauf muss 5 liefern, war $code"
cmp -s "$root/site.conf" "$root/original" || fail "Konfiguration nicht zurueckgespielt"
grep -q "zurückgespielt" "$root/err" || fail "Meldung fehlt"
rm -f "$root/fail"

# Fremder Wert und fehlende Ankerzeile werden nicht angefasst
printf 'server { location / { proxy_set_header Host $host; proxy_set_header X-Real-IP $http_x_real_ip; } }\n' >"$root/site.conf"; cp "$root/site.conf" "$root/original"
set +e; run >/dev/null 2>&1; code=$?; set -e
[[ $code == 4 ]] || fail "fremder Wert muss 4 liefern, war $code"
cmp -s "$root/site.conf" "$root/original" || fail "fremder Wert veraendert"
printf 'server { location / { proxy_pass http://127.0.0.1:8000; } }\n' >"$root/site.conf"; cp "$root/site.conf" "$root/original"
set +e; run >/dev/null 2>&1; code=$?; set -e
[[ $code == 4 ]] || fail "fehlende Ankerzeile muss 4 liefern, war $code"
cmp -s "$root/site.conf" "$root/original" || fail "Konfiguration ohne Anker veraendert"
set +e; SCHULLINUX_TEST_MODE=1 SCHULLINUX_NGINX_CONF="$root/fehlt.conf" bash "$script" >/dev/null 2>&1; code=$?; set -e
[[ $code == 3 ]] || fail "fehlende Datei muss 3 liefern, war $code"
# Mehrere Bloecke und Kommentare: nur der Backend-Block wird geaendert, eine Zeile in einem anderen Block oder Kommentar zaehlt nicht
cat >"$root/site.conf" <<'CONF'
server {
 # proxy_set_header X-Real-IP $remote_addr;  (nur Kommentar)
 location /static/ { proxy_pass http://127.0.0.1:9000; proxy_set_header Host $host; }
 location / {
  proxy_pass http://127.0.0.1:8000;
  proxy_set_header Host $host;
 }
}
CONF
run >/dev/null || fail "Mehrblock-Konfiguration schlug fehl"
[[ $(grep -c 'X-Real-IP \$remote_addr;' "$root/site.conf") == 2 ]] || fail "Zeile muss (Kommentar + Backend-Block) genau zweimal vorkommen"
python3 - "$root/site.conf" <<'PY' || fail "Zeile steht im falschen Block"
import re,sys
t=open(sys.argv[1]).read()
blocks=re.findall(r"location[^{]*\{[^}]*\}",t)
assert "X-Real-IP" not in blocks[0] and "X-Real-IP" in blocks[1],blocks
PY
run >/dev/null || fail "zweiter Lauf (Mehrblock) schlug fehl"
[[ $(grep -c 'X-Real-IP \$remote_addr;' "$root/site.conf") == 2 ]] || fail "Mehrblock nicht idempotent"
# Ohne Testmodus gelten Produktivpfad und root-Pflicht: der Prueflauf darf keine Testhaken auswerten
set +e; SCHULLINUX_NGINX_CONF="$root/site.conf" bash "$script" >/dev/null 2>&1; code=$?; set -e
[[ $code == 2 || $code == 3 ]] || fail "ohne Testmodus muss der Produktivpfad gelten (2 oder 3), war $code"
echo "nginx-real-ip: Pruefungen erfolgreich."
