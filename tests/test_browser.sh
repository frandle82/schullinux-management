#!/bin/bash
set -Eeuo pipefail
# Browser suchen (CHROMIUM_BIN, sonst Linux- und macOS-Standardpfade). Ohne Browser gilt der Test als NICHT bestanden: er wird nie übersprungen.
find_browser(){
  local c
  if [[ -n "${CHROMIUM_BIN:-}" ]]; then [[ -x "$CHROMIUM_BIN" ]] && { printf '%s' "$CHROMIUM_BIN"; return 0; }; return 1; fi
  for c in chromium chromium-browser google-chrome google-chrome-stable chrome; do command -v "$c" 2>/dev/null && return 0; done
  for c in "/Applications/Chromium.app/Contents/MacOS/Chromium" "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"; do [[ -x "$c" ]] && { printf '%s' "$c"; return 0; }; done
  return 1
}
requested="${CHROMIUM_BIN:-}"
if ! CHROMIUM_BIN=$(find_browser); then
  echo "FEHLER: Browsertest NICHT bestanden – kein Chromium/Chrome gefunden (CHROMIUM_BIN=${requested:-<leer>} bzw. Standardpfade). Installation: Linux 'apt install chromium', macOS Chrome oder Chromium; oder CHROMIUM_BIN setzen." >&2
  exit 2
fi
export CHROMIUM_BIN
command -v node >/dev/null || { echo "FEHLER: Browsertest NICHT bestanden – node fehlt." >&2; exit 2; }
root=$(mktemp -d); server=""; stub=""
# Bei Fehlern bleiben nur Diagnosedaten (ohne Zugangsdaten) in SLMC_DIAG_DIR zurück; Prozesse und Profil werden immer entfernt.
cleanup(){ [[ -n "$server" ]] && kill "$server" 2>/dev/null || true; [[ -n "$stub" ]] && kill "$stub" 2>/dev/null || true; if [[ -n "${SLMC_DIAG_DIR:-}" && -f "$root/server.log" ]]; then mkdir -p "$SLMC_DIAG_DIR"; tail -n 50 "$root/server.log" >"$SLMC_DIAG_DIR/server-tail.log" 2>/dev/null || true; fi; rm -rf "$root"; }; trap cleanup EXIT
SLMC_TEST_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'); export SLMC_TEST_PORT
# Lokale Attrappe statt echtem Client: "Alle auswählen" überspringt Offline-Geräte, die Statusprobe muss also immer gelingen.
python3 -c 'import socket,sys,pathlib; s=socket.create_server(("127.0.0.1",0)); pathlib.Path(sys.argv[1]).write_text(str(s.getsockname()[1]))
while True: s.accept()[0].close()' "$root/port" & stub=$!
for i in {1..50}; do [[ -s "$root/port" ]] && break; sleep .1; done; [[ -s "$root/port" ]]
port=$(<"$root/port")
printf '{"api_url":"http://127.0.0.1:%s/api/v1","service_port":%s,"key_name":"users","key_file":"%s/kein-schluessel"}\n' "$port" "$port" "$root" >"$root/veyon.json"
export SCHULLINUX_CONFIG="$root/veyon.json"
# Geräteeinrichtung (0.14): Agentendienst mit eigener Konfiguration und ein selbst signiertes Web-Zertifikat, nur im Prüfordner.
agent_port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
printf '{"enabled":true,"server_names":["10.1.1.26"],"bind":"127.0.0.1","port":%s}\n' "$agent_port" >"$root/agent.json"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -keyout "$root/tls.key" -out "$root/tls.crt" -days 30 -subj /CN=10.1.1.26 -addext subjectAltName=IP:10.1.1.26 >/dev/null 2>&1
export SCHULLINUX_AGENT_CONFIG="$root/agent.json" SCHULLINUX_TLS_CERT="$root/tls.crt"
SCHULLINUX_DATA_DIR="$root" SCHULLINUX_DB="$root/db.sqlite" SCHULLINUX_INITIAL_PASSWORD='SicheresTestpasswort!' python3 -c 'import app; app.init_db(); c=app.con(); c.execute("INSERT INTO rooms(name,created_at) VALUES(?,?)",("Raum 1",app.now())); c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES(?,?,1,?)",("Testgerät","127.0.0.1",app.now()))
# Ein bereits eingerichtetes Gerät mit gemeldeten Prüfungen (Schritt 5 und Diagnose), ohne echten Client.
d=c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES(?,?,1,?)",("Terra-Alt","10.1.1.77",app.now())).lastrowid
import time; t=int(time.time())
c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,report) VALUES(?,?,?,?,?,?)",(d,"ab"*32,t,t,"0.13.2","{\"graphical\":false}"))
import onboarding
for step in ("code","cert","mtls","agent","verify"): onboarding.set_step(c,d,step,"ok","")
for cid,grp,state,level,detail in (("device_cert","system","ok","functional","Zertifikat gültig"),("sftp","files","error","configured","Verbindung abgelehnt"),("lesson_dir","files","needs","installed","Ordner fehlt")): c.execute("INSERT INTO onboarding_checks(device_id,check_id,grp,state,level,detail,at) VALUES(?,?,?,?,?,?,?)",(d,cid,grp,state,level,detail,t))
c.commit()'
SCHULLINUX_TEST_INSECURE_COOKIE=1 SCHULLINUX_DATA_DIR="$root" SCHULLINUX_DB="$root/db.sqlite" python3 manage.py serve --bind 127.0.0.1 --port "$SLMC_TEST_PORT" >"$root/server.log" 2>&1 & server=$!
ready=0; for i in {1..30}; do if curl -fsS --max-time 2 "http://127.0.0.1:$SLMC_TEST_PORT/api/health" >/dev/null 2>&1; then ready=1; break; fi; sleep .1; done; [[ $ready == 1 ]]
# Genau ein Lauf: ein Fehler wird nicht durch Wiederholungen verdeckt.
node tests/browser_test.mjs
