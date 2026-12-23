#!/bin/bash
# Prueft die Upload-Route (nginx/schullinux.conf, deployment/server/nginx-uploads.sh).
# Statischer Teil (immer): ausgelieferte Konfiguration, Routenausdruck, unveraenderte uebrige Routen.
# Skriptteil (immer, mit Nginx-ATTRAPPE): Ergaenzung, Idempotenz, Sicherung, Rollback, Zusammenspiel mit nginx-real-ip.sh.
# Echter Nginx-Test ("nginx -t" der ausgelieferten Datei): nur wenn nginx installiert ist; sonst wird er ausdruecklich als UEBERSPRUNGEN gemeldet.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
repo=$PWD
root=$(mktemp -d); trap 'rm -rf "$root"' EXIT
script="$repo/deployment/server/nginx-uploads.sh"; realip="$repo/deployment/server/nginx-real-ip.sh"
fail() { echo "FEHLER: $*" >&2; exit 1; }
bash -n "$script" || fail "Syntax nginx-uploads.sh"
bash -n "$0" || fail "Syntax test_nginx_uploads.sh"

# --- Pruefprogramm: dump = kanonische Darstellung aller location-Bloecke; verify = Anforderungen an die Upload-Route ---
cat >"$root/check.py" <<'PY'
import json, re, sys
mode, path = sys.argv[1:3]
raw = open(path, encoding="utf-8").read()
text = "\n".join(l.split("#", 1)[0] for l in raw.splitlines())
LOC = re.compile(r'(?m)^[ \t]*location\s+(~\s+"[^"]*"|[^\s{]+)\s*\{([^{}]*)\}')
locs = {m[1]: sorted(" ".join(d.split()) for d in m[2].split(";") if d.strip()) for m in LOC.finditer(text)}
server_level = LOC.sub("", text)
if mode == "dump":
    print(json.dumps({"locations": locs, "server": sorted(" ".join(d.split()) for d in server_level.replace("{", ";").replace("}", ";").split(";") if d.strip())}, indent=1, sort_keys=True)); sys.exit(0)
def need(cond, msg):
    if not cond: print("Pruefung fehlgeschlagen: " + msg, file=sys.stderr); sys.exit(1)
heads = [h for h in locs if "/api/uploads" in h]
need(len(heads) == 1, "genau ein Upload-Block erwartet, gefunden %d" % len(heads))
head = heads[0]; body = locs[head]
m = re.fullmatch(r'~\s+"(.*)"', head); need(m, "Routenausdruck muss ein in Anfuehrungszeichen stehender Regex (~) sein")
rx = re.compile(m[1])
for good in ("/api/uploads", "/api/uploads/" + "0123456789abcdef" * 2, "/api/uploads/" + "f" * 32):
    need(rx.search(good), "muss passen: " + good)
for bad in ("/api/uploads/", "/api/uploads/xyz", "/api/uploads/" + "A" * 32, "/api/uploads/" + "a" * 31, "/api/uploads/" + "a" * 33, "/api/uploads/" + "a" * 32 + "/x", "/api/uploadsx", "/x/api/uploads", "/api/files/upload", "/api/files", "/api/upload"):
    need(not rx.search(bad), "darf nicht passen: " + bad)
for d in ("client_max_body_size 9m", "proxy_request_buffering off", "proxy_http_version 1.1", 'proxy_set_header Connection "close"', "proxy_pass http://127.0.0.1:8000", "proxy_set_header Host $host",
          "proxy_set_header X-Real-IP $remote_addr", "proxy_set_header X-Forwarded-Proto https", "proxy_read_timeout 120s", "proxy_send_timeout 120s"):
    need(d in body, "fehlt im Upload-Block: " + d)
need(not any(d.startswith(("proxy_buffering", "alias", "root", "autoindex", "client_body_temp_path")) for d in body), "unerwartete Direktive im Upload-Block")
backend = [h for h in locs if h == "/"]
need(len(backend) == 1, "Block 'location /' fehlt")
need(not any(d.startswith(("proxy_request_buffering", "client_max_body_size", "proxy_http_version")) for d in locs["/"]), "'location /' darf nicht veraendert sein (keine Pufferungs-/Groessenaenderung)")
need(len(locs) == 2, "unerwartete weitere location-Bloecke: %s" % sorted(locs))
srv = [" ".join(d.split()) for d in server_level.replace("{", ";").replace("}", ";").split(";")]
need("client_max_body_size 100m" in srv, "server-weit muss client_max_body_size 100m bleiben")
need("proxy_read_timeout 600s" in srv, "server-weit muss proxy_read_timeout 600s bleiben")
for d in ("ssl_certificate /etc/schullinux/tls.crt", "ssl_certificate_key /etc/schullinux/tls.key", "listen 8443 ssl", "ssl_protocols TLSv1.2 TLSv1.3"):
    need(d in srv, "TLS-/Listen-Zeile fehlt: " + d)
PY
chk() { python3 -I "$root/check.py" "$@"; }

# --- 1. Statisch: ausgelieferte Konfiguration ---
chk verify "$repo/nginx/schullinux.conf" || fail "nginx/schullinux.conf erfuellt die Anforderungen nicht"
[[ $(grep -c 'client_max_body_size' "$repo/nginx/schullinux.conf") == 2 ]] || fail "client_max_body_size muss genau zweimal vorkommen (100m server-weit, 9m Upload-Route)"
echo "statisch: ausgelieferte Konfiguration ok"

# --- 2. Skriptteil mit Nginx-Attrappe ---
mkdir -p "$root/bin"
cat >"$root/bin/nginx" <<STUB
#!/bin/bash
[[ \$1 == -t ]] || exit 9
echo "nginx -t" >>"$root/calls.log"
[[ -e "$root/fail" ]] && { grep -q 'api/uploads' "$root/site.conf" && exit 1; }
[[ -e "$root/broken" ]] && exit 1
exit 0
STUB
chmod +x "$root/bin/nginx"
# Konfiguration der Version 0.16.0 (X-Real-IP bereits gesetzt, wie ausgeliefert) bzw. vor 0.15.1 (ohne X-Real-IP)
old_conf() { cat >"$root/site.conf" <<'CONF'
server {
 listen 8443 ssl;
 server_name _;
 ssl_certificate /etc/schullinux/tls.crt;
 ssl_certificate_key /etc/schullinux/tls.key;
 ssl_protocols TLSv1.2 TLSv1.3;
 add_header Strict-Transport-Security "max-age=31536000" always;
 add_header X-Content-Type-Options nosniff always;
 add_header X-Frame-Options DENY always;
 client_max_body_size 100m;
 proxy_read_timeout 600s;
 location / { proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host; proxy_set_header X-Real-IP $remote_addr; proxy_set_header X-Forwarded-Proto https; }
}
CONF
chmod 640 "$root/site.conf"; }
env_run() { SCHULLINUX_TEST_MODE=1 SCHULLINUX_NGINX_CONF="$root/site.conf" SCHULLINUX_NGINX_BIN="$root/bin/nginx" SCHULLINUX_NGINX_RELOAD=0 "$@"; }
run() { env_run bash "$script" "$@"; }
runip() { env_run bash "$realip" "$@"; }
mode() { stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"; }

old_conf; cp "$root/site.conf" "$root/original"
set +e; run --check >/dev/null; code=$?; set -e
[[ $code == 10 ]] || fail "--check muss 10 liefern, war $code"
cmp -s "$root/site.conf" "$root/original" || fail "--check darf nichts aendern"
ls "$root"/site.conf.bak-* >/dev/null 2>&1 && fail "--check darf keine Sicherung anlegen"

run >/dev/null || fail "Ergaenzung schlug fehl"
chk verify "$root/site.conf" || fail "ergaenzte Konfiguration erfuellt die Anforderungen nicht"
ls "$root"/site.conf.bak-* >/dev/null || fail "Sicherung fehlt"
cmp -s "$(ls "$root"/site.conf.bak-* | head -1)" "$root/original" || fail "Sicherung weicht vom Original ab"
[[ $(mode "$root/site.conf") == 640 ]] || fail "Dateirechte veraendert"
# Nur Zeilen hinzugefuegt, keine bestehende geaendert oder entfernt
diff "$root/original" "$root/site.conf" | grep -q '^<' && fail "bestehende Zeilen wurden veraendert"
# Ergebnis entspricht semantisch der ausgelieferten Konfiguration
chk dump "$root/site.conf" >"$root/a.json"; chk dump "$repo/nginx/schullinux.conf" >"$root/b.json"
diff "$root/a.json" "$root/b.json" >/dev/null || { diff "$root/a.json" "$root/b.json" | head; fail "per Skript ergaenzte und ausgelieferte Konfiguration weichen ab"; }
n=$(ls "$root"/site.conf.bak-* | wc -l)
cp "$root/site.conf" "$root/patched"
run >/dev/null || fail "zweiter Lauf schlug fehl"
cmp -s "$root/site.conf" "$root/patched" || fail "zweiter Lauf aenderte die Konfiguration"
[[ $(ls "$root"/site.conf.bak-* | wc -l) == "$n" ]] || fail "zweiter Lauf legte eine Sicherung an"
set +e; run --check >/dev/null; code=$?; set -e
[[ $code == 0 ]] || fail "--check nach Ergaenzung muss 0 liefern, war $code"
# Ausgelieferte Konfiguration: nichts zu tun, auch fuer nginx-real-ip.sh
cp "$repo/nginx/schullinux.conf" "$root/site.conf"; cp "$root/site.conf" "$root/shipped"
set +e; run --check >/dev/null; c1=$?; runip --check >/dev/null; c2=$?; set -e
[[ $c1 == 0 && $c2 == 0 ]] || fail "ausgelieferte Konfiguration: --check muss 0 liefern (uploads $c1, real-ip $c2)"
cmp -s "$root/site.conf" "$root/shipped" || fail "Pruefung aenderte die ausgelieferte Konfiguration"
echo "Skript: Ergaenzung, Idempotenz, Sicherung ok (Nginx-Attrappe)"

# Rollback: nginx -t scheitert mit der Aenderung
rm -f "$root"/site.conf.bak-*; old_conf; cp "$root/site.conf" "$root/original"; : >"$root/fail"
set +e; run >/dev/null 2>"$root/err"; code=$?; set -e
[[ $code == 5 ]] || fail "Rollback-Lauf muss 5 liefern, war $code"
cmp -s "$root/site.conf" "$root/original" || fail "Konfiguration nicht zurueckgespielt"
[[ $(mode "$root/site.conf") == 640 ]] || fail "Rechte nach Rollback veraendert"
grep -q "zurückgespielt" "$root/err" || fail "Meldung fehlt"
ls "$root"/site.conf.new.* >/dev/null 2>&1 && fail "temporaere Datei blieb liegen"
rm -f "$root/fail"
# Konfiguration war schon vorher fehlerhaft: Meldung sagt das, Datei bleibt wie vor dem Lauf
: >"$root/broken"; set +e; run >/dev/null 2>"$root/err"; code=$?; set -e
[[ $code == 5 ]] || fail "vorher fehlerhafte Konfiguration muss 5 liefern, war $code"
cmp -s "$root/site.conf" "$root/original" || fail "Datei nach Fehlerlauf veraendert"
grep -q "schon vorher fehlerhaft" "$root/err" || fail "Meldung zur vorher fehlerhaften Konfiguration fehlt"
rm -f "$root/broken"

# Der von 0.17.0 vor C17-006 erzeugte, ansonsten unveränderte Block darf
# gezielt migriert werden; ein zweiter Lauf bleibt idempotent.
old_conf; python3 -I - "$root/site.conf" <<'PY'
import sys
p = sys.argv[1]; t = open(p).read()
legacy = ''' # Upload in Stücken (ab 0.17.0, deployment/server/nginx-uploads.sh)
 location ~ "^/api/uploads(/[0-9a-f]{32})?$" {
  client_max_body_size 9m;
  proxy_request_buffering off;
  proxy_http_version 1.1;
  proxy_set_header Connection "";
  proxy_read_timeout 120s;
  proxy_send_timeout 120s;
  proxy_pass http://127.0.0.1:8000;
  proxy_set_header Host $host;
  proxy_set_header X-Real-IP $remote_addr;
  proxy_set_header X-Forwarded-Proto https;
 }
'''
open(p, "w").write(t.replace(" location /", legacy + " location /", 1))
PY
cp "$root/site.conf" "$root/original"; rm -f "$root"/site.conf.bak-*
run >/dev/null || fail "Migration der bekannten älteren Upload-Route schlug fehl"
chk verify "$root/site.conf" || fail "migrierte Konfiguration erfuellt die Anforderungen nicht"
grep -q 'proxy_set_header Connection ""' "$root/site.conf" && fail "alte Keepalive-Direktive blieb erhalten"
[[ $(grep -c 'proxy_set_header Connection "close"' "$root/site.conf") == 1 ]] || fail "Connection close fehlt oder kommt mehrfach vor"
ls "$root"/site.conf.bak-* >/dev/null || fail "Migration legte keine Sicherung an"
n=$(ls "$root"/site.conf.bak-* | wc -l); cp "$root/site.conf" "$root/patched"
run >/dev/null || fail "zweiter Migrationslauf schlug fehl"
cmp -s "$root/site.conf" "$root/patched" || fail "zweiter Migrationslauf aenderte die Konfiguration"
[[ $(ls "$root"/site.conf.bak-* | wc -l) == "$n" ]] || fail "zweiter Migrationslauf legte eine Sicherung an"

# Abweichender Upload-Block, fehlender/mehrfacher Anker, fehlende Datei, Verknuepfung: nichts wird angefasst
manual() { # Name, erwarteter Exit; Konfiguration steht in $root/site.conf
  rm -f "$root"/site.conf.bak-*; cp "$root/site.conf" "$root/original"
  set +e; run >/dev/null 2>"$root/err"; code=$?; set -e
  [[ $code == "$2" ]] || fail "$1: erwartet Exit $2, war $code"
  cmp -s "$root/site.conf" "$root/original" || fail "$1: Konfiguration veraendert"
  ls "$root"/site.conf.bak-* >/dev/null 2>&1 && fail "$1: Sicherung angelegt"
  return 0
}
# Auch ein ansonsten alter Block mit lokalem Zusatz ist keine bekannte
# Vorgängerkonfiguration und darf nicht automatisch überschrieben werden.
old_conf; python3 -I - "$root/site.conf" <<'PY'
import sys
p = sys.argv[1]; t = open(p).read()
legacy = ''' location ~ "^/api/uploads(/[0-9a-f]{32})?$" {
  client_max_body_size 9m;
  proxy_request_buffering off;
  proxy_http_version 1.1;
  proxy_set_header Connection "";
  proxy_read_timeout 120s;
  proxy_send_timeout 120s;
  proxy_pass http://127.0.0.1:8000;
  proxy_set_header Host $host;
  proxy_set_header X-Real-IP $remote_addr;
  proxy_set_header X-Forwarded-Proto https;
  proxy_set_header X-Test local;
 }
'''
open(p, "w").write(t.replace(" location /", legacy + " location /", 1))
PY
manual "alter Block mit lokalem Zusatz" 4
old_conf; python3 -I - "$root/site.conf" <<'PY'
import sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(t.replace(" location /", ' location ~ "^/api/uploads(/[0-9a-f]{32})?$" { client_max_body_size 100m; proxy_pass http://127.0.0.1:8000; }\n location /', 1))
PY
manual "abweichender Upload-Block" 4
printf 'server { location / { proxy_pass http://127.0.0.1:9000; } }\n' >"$root/site.conf"; manual "falscher Anker" 4
printf 'server { listen 1; }\n' >"$root/site.conf"; manual "kein Backend-Block" 4
old_conf; python3 -I - "$root/site.conf" <<'PY'
import sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(t + t)
PY
manual "zwei Backend-Bloecke" 4
printf 'server { location / { proxy_pass http://127.0.0.1:8000;\n' >"$root/site.conf"; manual "unausgewogene Klammern" 4
rm -f "$root/site.conf"
set +e; run >/dev/null 2>&1; code=$?; set -e
[[ $code == 3 ]] || fail "fehlende Datei muss 3 liefern, war $code"
old_conf; mv "$root/site.conf" "$root/real.conf"; ln -s "$root/real.conf" "$root/site.conf"
set +e; run >/dev/null 2>&1; code=$?; set -e
[[ $code == 3 ]] || fail "Verknuepfung muss 3 liefern, war $code"
grep -q 'api/uploads' "$root/real.conf" && fail "Verknuepfungsziel wurde veraendert"
rm -f "$root/site.conf" "$root/real.conf"
# Kommentar mit dem Routenpfad zaehlt nicht als vorhandener Block; Klammern im Regex stoeren die Auswertung nicht
old_conf; python3 -I - "$root/site.conf" <<'PY'
import sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(t.replace(" location /", ' # location ~ "^/api/uploads(/[0-9a-f]{32})?$" { }\n location /', 1))
PY
run >/dev/null || fail "Kommentar mit Routenpfad blockierte die Ergaenzung"
python3 -I - "$root/site.conf" <<'PY' || fail "Block nach Kommentar nicht eingefuegt"
import re, sys
t = open(sys.argv[1]).read()
assert len(re.findall(r'(?m)^\s*location ~ "\^/api/uploads', t)) == 1
PY
# Zusammenspiel mit nginx-real-ip.sh in beiden Reihenfolgen (Konfiguration ohne X-Real-IP, Stand vor 0.15.1)
for order in "uploads realip" "realip uploads"; do
  old_conf; sed -i.orig 's/ proxy_set_header X-Real-IP \$remote_addr;//' "$root/site.conf" 2>/dev/null; rm -f "$root/site.conf.orig"
  grep -q 'X-Real-IP' "$root/site.conf" && fail "Vorbereitung: X-Real-IP noch vorhanden"
  for step in $order; do case $step in uploads) run >/dev/null;; realip) runip >/dev/null;; esac || fail "Schritt $step ($order) schlug fehl"; done
  chk verify "$root/site.conf" || fail "Reihenfolge '$order': Ergebnis erfuellt die Anforderungen nicht"
  [[ $(grep -c 'X-Real-IP \$remote_addr;' "$root/site.conf") == 2 ]] || fail "Reihenfolge '$order': X-Real-IP muss in Upload-Block und Backend-Block stehen"
  set +e; run --check >/dev/null; c1=$?; runip --check >/dev/null; c2=$?; set -e
  [[ $c1 == 0 && $c2 == 0 ]] || fail "Reihenfolge '$order': nicht idempotent ($c1/$c2)"
  rm -f "$root"/site.conf.bak-*
done
# Ohne Testmodus gelten Produktivpfad und root-Pflicht: der Pruefaufruf darf keine Testhaken auswerten
set +e; SCHULLINUX_NGINX_CONF="$root/site.conf" bash "$script" >/dev/null 2>&1; code=$?; set -e
[[ $code == 2 || $code == 3 ]] || fail "ohne Testmodus muss der Produktivpfad gelten (2 oder 3), war $code"
echo "Skript: Rollback, Ablehnung, Zusammenspiel mit nginx-real-ip.sh ok (Nginx-Attrappe)"

# --- 3. Echter Nginx (nur wenn installiert) ---
if command -v nginx >/dev/null 2>&1 && command -v openssl >/dev/null 2>&1; then
  nr="$root/nginx-real"; mkdir -p "$nr/tmp"
  openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 1 -subj '/CN=test' -keyout "$nr/tls.key" -out "$nr/tls.crt" >/dev/null 2>&1 || fail "Testzertifikat nicht erzeugt"
  python3 -I - "$repo/nginx/schullinux.conf" "$nr" <<'PY'
import sys
src, nr = sys.argv[1:3]
site = open(src).read().replace("/etc/schullinux/tls.crt", nr + "/tls.crt").replace("/etc/schullinux/tls.key", nr + "/tls.key")
open(nr + "/nginx.conf", "w").write("pid %s/nginx.pid;\nevents {}\nhttp {\n access_log off;\n client_body_temp_path %s/tmp/b;\n proxy_temp_path %s/tmp/p;\n fastcgi_temp_path %s/tmp/f;\n uwsgi_temp_path %s/tmp/u;\n scgi_temp_path %s/tmp/s;\n%s\n}\n" % ((nr,) * 6 + (site,)))
PY
  if nginx -t -e "$nr/error.log" -p "$nr" -c "$nr/nginx.conf" >"$nr/out" 2>&1; then echo "nginx -t (ausgelieferte Konfiguration): BESTANDEN ($(nginx -v 2>&1))"
  else cat "$nr/out" >&2; fail "nginx -t mit der ausgelieferten Konfiguration fehlgeschlagen"; fi
else
  echo "nginx -t (echte Pruefung der ausgelieferten Konfiguration): UEBERSPRUNGEN - nginx und/oder openssl nicht installiert; nur statischer Teil und Attrappen-Teil liefen"
fi
echo "nginx-uploads: Pruefungen erfolgreich."
