#!/bin/bash
set -Eeuo pipefail
root=$(mktemp -d); server=""; stub=""; cleanup(){ [[ -n "$server" ]] && kill "$server" 2>/dev/null || true; [[ -n "$stub" ]] && kill "$stub" 2>/dev/null || true; rm -rf "$root"; }; trap cleanup EXIT
# Lokale Attrappe statt echtem Client: "Alle auswählen" überspringt Offline-Geräte, die Statusprobe muss also immer gelingen.
python3 -c 'import socket,sys,pathlib; s=socket.create_server(("127.0.0.1",0)); pathlib.Path(sys.argv[1]).write_text(str(s.getsockname()[1]))
while True: s.accept()[0].close()' "$root/port" & stub=$!
for i in {1..50}; do [[ -s "$root/port" ]] && break; sleep .1; done; [[ -s "$root/port" ]]
port=$(<"$root/port")
printf '{"api_url":"http://127.0.0.1:%s/api/v1","service_port":%s,"key_name":"users","key_file":"%s/kein-schluessel"}\n' "$port" "$port" "$root" >"$root/veyon.json"
export SCHULLINUX_CONFIG="$root/veyon.json"
SCHULLINUX_DATA_DIR="$root" SCHULLINUX_DB="$root/db.sqlite" SCHULLINUX_INITIAL_PASSWORD='SicheresTestpasswort!' python3 -c 'import app; app.init_db(); c=app.con(); c.execute("INSERT INTO rooms(name,created_at) VALUES(?,?)",("Raum 1",app.now())); c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES(?,?,1,?)",("Testgerät","127.0.0.1",app.now())); c.commit()'
SCHULLINUX_TEST_INSECURE_COOKIE=1 SCHULLINUX_DATA_DIR="$root" SCHULLINUX_DB="$root/db.sqlite" python3 manage.py serve --bind 127.0.0.1 --port 3010 >/dev/null 2>&1 & server=$!
ready=0; for i in {1..30}; do if curl -fsS http://127.0.0.1:3010/api/health >/dev/null 2>&1; then ready=1; break; fi; sleep .1; done; [[ $ready == 1 ]]
for attempt in 1 2 3; do node tests/browser_test.mjs && exit 0; sleep .2; done
exit 1
