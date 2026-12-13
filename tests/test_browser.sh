#!/bin/bash
set -Eeuo pipefail
root=$(mktemp -d); server=""; cleanup(){ [[ -n "$server" ]] && kill "$server" 2>/dev/null || true; rm -rf "$root"; }; trap cleanup EXIT
SCHULLINUX_DATA_DIR="$root" SCHULLINUX_DB="$root/db.sqlite" SCHULLINUX_INITIAL_PASSWORD='SicheresTestpasswort!' python3 -c 'import app; app.init_db(); c=app.con(); c.execute("INSERT INTO rooms(name,created_at) VALUES(?,?)",("Raum 1",app.now())); c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES(?,?,1,?)",("Testgerät","10.1.1.195",app.now())); c.commit()'
SCHULLINUX_TEST_INSECURE_COOKIE=1 SCHULLINUX_DATA_DIR="$root" SCHULLINUX_DB="$root/db.sqlite" python3 manage.py serve --bind 127.0.0.1 --port 3010 >/dev/null 2>&1 & server=$!
ready=0; for i in {1..30}; do if curl -fsS http://127.0.0.1:3010/api/health >/dev/null 2>&1; then ready=1; break; fi; sleep .1; done; [[ $ready == 1 ]]
for attempt in 1 2 3; do node tests/browser_test.mjs && exit 0; sleep .2; done
exit 1
