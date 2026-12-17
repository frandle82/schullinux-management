#!/bin/bash
set -Eeuo pipefail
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
SCHULLINUX_DATA_DIR="$root" SCHULLINUX_DB="$root/db.sqlite" SCHULLINUX_INITIAL_PASSWORD='SicheresTestpasswort!' python3 -c 'import app; app.init_db(); c=app.con(); c.execute("INSERT INTO rooms(name,created_at) VALUES(?,?)",("Raum 1",app.now())); c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES(?,?,1,?)",("Testgerät","127.0.0.1",app.now())); c.commit()'
SCHULLINUX_TEST_INSECURE_COOKIE=1 SCHULLINUX_DATA_DIR="$root" SCHULLINUX_DB="$root/db.sqlite" python3 manage.py serve --bind 127.0.0.1 --port "$SLMC_TEST_PORT" >"$root/server.log" 2>&1 & server=$!
ready=0; for i in {1..30}; do if curl -fsS --max-time 2 "http://127.0.0.1:$SLMC_TEST_PORT/api/health" >/dev/null 2>&1; then ready=1; break; fi; sleep .1; done; [[ $ready == 1 ]]
# Genau ein Lauf: ein Fehler wird nicht durch Wiederholungen verdeckt.
node tests/browser_test.mjs
