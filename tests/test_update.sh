#!/bin/bash
set -Eeuo pipefail
# Bash 3.2 (macOS) beendet das Skript bei einem fehlgeschlagenen [[ ]] nicht; deshalb prüft jede Zeile ausdrücklich mit || die.
die(){ echo "FEHLER (Zeile ${BASH_LINENO[0]}): $*" >&2; exit 1; }
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
app="$root/opt/schullinux"; data="$root/var/lib/schullinux"; unit="$root/etc/systemd/system/schullinux.service"; launcher="$root/usr/local/sbin/schullinux-update"; backup="$root/backups"
mkdir -p "$app/static" "$data" "$(dirname "$unit")" "$(dirname "$launcher")"
printf 'old application\n' > "$app/app.py"; printf 'old unit\n' > "$unit"; printf 'old launcher\n' > "$launcher"; printf 'nginx und tls bleiben extern\n' > "$root/nginx.conf"
python3 - "$data/db.sqlite" <<'PY'
import sqlite3,sys
c=sqlite3.connect(sys.argv[1]); c.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT,password TEXT); CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT,host TEXT,room TEXT); INSERT INTO users VALUES(1,'lehrer','hash'); INSERT INTO devices VALUES(7,'PC-7','10.1.1.195','Raum 1');"); c.commit()
PY
SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh
python3 - "$data/db.sqlite" <<'PY'
import sqlite3,sys
c=sqlite3.connect(sys.argv[1]); assert c.execute("SELECT name FROM devices WHERE id=7").fetchone()[0]=='PC-7'; assert c.execute("SELECT name FROM rooms WHERE name='Raum 1'").fetchone(); assert c.execute("SELECT role FROM users WHERE id=1").fetchone()[0]=='lehrkraft'; assert c.execute("SELECT version FROM schema_migrations WHERE version='0.3.0'").fetchone()
PY
[[ "$(cat "$root/nginx.conf")" == 'nginx und tls bleiben extern' ]] || die "Prüfung fehlgeschlagen"
grep -q -- '-rc\\.' "$launcher"
for f in install-transfer-client.sh schullinux-transfer-sync install-maintenance-client.sh schullinux-maint schullinux-maint-gate schullinux-internet install-agent-client.sh schullinux-agent schullinux-helper; do [[ -x "$app/client/$f" ]] || die "nicht ausführbar: $f"; done
[[ -f "$app/agent_server.py" && -f "$app/agent_update.py" && -f "$app/onboarding.py" && -f "$app/client/schullinux_school.py" && -f "$app/client/schullinux-setup-gui" && -f "$app/client/desktop/de.schullinux.setup.policy" && -f "$app/static/setup.html" && -f "$app/client/schullinux-updater" && -f "$app/client/schullinux-client-setup" && -f "$app/client/units/schullinux-agent.service" ]] || die "Prüfung fehlgeschlagen"
ls "$app"/deployment/trust/*.pub >/dev/null
target=$(cat VERSION)
[[ "$(cat "$app/VERSION")" == "$target" ]] || die "Prüfung fehlgeschlagen"
# Updatepfade: jede ältere Veröffentlichung (und dieselbe Version erneut) führt auf die Zielversion; Daten bleiben erhalten, Rückstufung wird verweigert.
run_update(){ SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh; }
# Datenverzeichnisse für Upload in Stücken und Bibliothek: Modus 0700; SQLite-Sicherung vor dem Update (Backup-Schnittstelle) ist vollständig und lesbar.
mode(){ stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"; }
for d in uploads uploads/.sessions library; do [[ -d "$data/$d" && ! -L "$data/$d" && "$(mode "$data/$d")" == 700 ]] || die "Datenverzeichnis $d fehlt oder nicht 0700"; done
snap=$(ls "$backup"/schullinux-*/db.sqlite.snapshot | head -1)
[[ "$(mode "$snap")" == 600 ]] || die "Prüfung fehlgeschlagen"
python3 - "$snap" <<'PY'
import sqlite3,sys
c=sqlite3.connect(sys.argv[1]); assert c.execute("PRAGMA integrity_check").fetchone()[0]=='ok'; assert c.execute("SELECT name FROM devices WHERE id=7").fetchone()[0]=='PC-7'; assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='schema_migrations'").fetchone(), "Sicherung muss den Stand VOR dem Update enthalten"
PY
# Migration additiv und idempotent: init_db zweimal auf einer 0.16.0-artigen Datenbank und auf einer bereits migrierten; Schema, Migrationseinträge und Nutzdaten bleiben gleich.
idem(){ # Datenbankdatei $1 (wird kopiert)
 local d; d=$(mktemp -d "$root/idem-XXXXXX"); cp "$1" "$d/db.sqlite"
 SCHULLINUX_DATA_DIR="$d" SCHULLINUX_DB="$d/db.sqlite" PYTHONDONTWRITEBYTECODE=1 python3 - "$PWD" "$d/db.sqlite" <<'PY'
import sqlite3, sys
sys.path.insert(0, sys.argv[1])
import app
def state():
    c = sqlite3.connect(sys.argv[2])
    schema = sorted(tuple(r) for r in c.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
    mig = sorted(r[0] for r in c.execute("SELECT version FROM schema_migrations")) if any(r[1] == "schema_migrations" for r in schema) else []
    data = {t: c.execute("SELECT COUNT(*) FROM " + t).fetchone()[0] for t in ("users", "devices")}
    c.close(); return schema, mig, data
app.init_db(); first = state(); app.init_db(); second = state()
assert first == second, "init_db ist nicht idempotent"
assert first[2]["devices"] == 1 and first[2]["users"] == 1, "Nutzdaten verändert: %s" % first[2]
assert first[1], "Migrationseinträge fehlen"
PY
}
old0160=$(mktemp "$root/old-XXXXXX.sqlite"); rm -f "$old0160"
python3 - "$old0160" <<'PY'
import sqlite3,sys
c=sqlite3.connect(sys.argv[1]); c.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT,password TEXT); CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT,host TEXT,room TEXT); INSERT INTO users VALUES(1,'lehrer','hash'); INSERT INTO devices VALUES(7,'PC-7','10.1.1.195','Raum 1');"); c.commit()
PY
idem "$old0160"; idem "$data/db.sqlite"
# Nginx-Ergänzungen im Update (Attrappe statt echtem nginx): beide Skripte laufen; scheitert nginx -t bei der Upload-Route, bleibt das Update erfolgreich, die Konfiguration gültig und die Meldung klar.
mkdir -p "$root/ngbin"
cat >"$root/ngbin/nginx" <<STUB
#!/bin/bash
[[ \$1 == -t ]] || exit 9
[[ -e "$root/ngfail" ]] && grep -q 'api/uploads' "$root/ng.conf" && exit 1
exit 0
STUB
chmod +x "$root/ngbin/nginx"
ng_conf(){ printf 'server {\n listen 8443 ssl;\n location / { proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host; proxy_set_header X-Forwarded-Proto https; }\n}\n' >"$root/ng.conf"; chmod 640 "$root/ng.conf"; }
ng_update(){ printf '0.15.0\n' > "$app/VERSION"; SCHULLINUX_NGINX_CONF="$root/ng.conf" SCHULLINUX_NGINX_BIN="$root/ngbin/nginx" SCHULLINUX_NGINX_RELOAD=0 run_update; }
ng_conf; ng_update >"$root/ng.out" 2>&1
grep -q 'location ~ "^/api/uploads' "$root/ng.conf" || die 'Upload-Route fehlt im Update'
grep -q 'proxy_request_buffering off' "$root/ng.conf" || die 'Pufferung nicht abgeschaltet'
grep -q 'proxy_set_header X-Real-IP \$remote_addr' "$root/ng.conf" || die 'X-Real-IP fehlt'
[[ "$(mode "$root/ng.conf")" == 640 && "$(grep -c 'client_max_body_size' "$root/ng.conf")" == 1 ]] || die "Prüfung fehlgeschlagen"
ng_update >"$root/ng.out" 2>&1; [[ "$(grep -c 'api/uploads' "$root/ng.conf")" == 1 ]] || die "zweites Update hat die Upload-Route verändert"  # zweites Update ändert nichts (ein Block, eine Zeile mit dem Muster)
ng_conf; : >"$root/ngfail"; ng_update >"$root/ng.out" 2>&1 || { echo 'Update muss trotz Nginx-Fehler gelingen'; exit 1; }
if grep -q 'api/uploads' "$root/ng.conf"; then die 'Upload-Route nach nginx -t-Fehler nicht zurückgespielt'; fi
grep -q 'X-Real-IP' "$root/ng.conf" || die 'X-Real-IP fehlt nach Teilfehler'
grep -q 'Nginx-Route /api/uploads wurde nicht übernommen' "$root/ng.out" || die 'Meldung fehlt'
grep -q 'nginx-uploads.sh' "$root/ng.out" || die 'Hinweis auf manuellen Aufruf fehlt'
[[ "$(cat "$app/VERSION")" == "$target" ]] || die "Prüfung fehlgeschlagen"
rm -f "$root/ngfail"
# Verknüpfung im Datenverzeichnis (vom Dienst untergeschoben): Update bricht ab, Ziel außerhalb bleibt unverändert, Anwendung wird zurückgebaut.
for victim in library uploads/.sessions; do
 outside="$root/outside-${victim//\//-}"; mkdir -p "$outside"; chmod 755 "$outside"
 rm -rf "$data/library" "$data/uploads/.sessions"; ln -s "$outside" "$data/$victim"
 printf '0.15.0\n' > "$app/VERSION"; printf 'alte Anwendung\n' > "$app/app.py"
 if run_update >/dev/null 2>"$root/link.err"; then echo "Update mit Verknüpfung $victim nicht abgebrochen"; exit 1; fi
 grep -q 'Datenverzeichnis unsicher' "$root/link.err" || die "Meldung zur Verknüpfung fehlt ($victim)"
 [[ "$(mode "$outside")" == 755 && -z "$(ls -A "$outside")" ]] || die "Prüfung fehlgeschlagen"
 [[ "$(cat "$app/app.py")" == 'alte Anwendung' && "$(cat "$app/VERSION")" == 0.15.0 ]] || die "Prüfung fehlgeschlagen"
 rm -f "$data/$victim"
done
# Fehlgeschlagenes Update auf einem Bestand ohne uploads/library: Rückbau entfernt die leeren neuen Verzeichnisse, Datenbank unverändert; Nutzerdateien bleiben.
rm -rf "$data/library" "$data/uploads"; sha=$(shasum -a 256 "$data/db.sqlite" | cut -d' ' -f1)
printf '0.15.0\n' > "$app/VERSION"; printf 'alte Anwendung\n' > "$app/app.py"
if SCHULLINUX_FORCE_FAIL_AFTER_COPY=1 run_update >/dev/null 2>&1; then echo 'Fehlerhaftes Update nicht abgebrochen'; exit 1; fi
[[ ! -e "$data/library" && ! -e "$data/uploads" && "$(shasum -a 256 "$data/db.sqlite" | cut -d' ' -f1)" == "$sha" ]] || die "Prüfung fehlgeschlagen"
run_update >/dev/null; mkdir -p "$data/library/x"; printf 'Datei\n' > "$data/library/x/f"
printf '0.15.0\n' > "$app/VERSION"; printf 'alte Anwendung\n' > "$app/app.py"
if SCHULLINUX_FORCE_FAIL_AFTER_COPY=1 run_update >/dev/null 2>&1; then echo 'Fehlerhaftes Update nicht abgebrochen'; exit 1; fi
[[ "$(cat "$data/library/x/f")" == Datei ]] || die "Prüfung fehlgeschlagen"
for from in 0.11.0 0.12.0 "$target"; do
 printf '%s\n' "$from" > "$app/VERSION"; run_update >/dev/null
 [[ "$(cat "$app/VERSION")" == "$target" ]] || die "Prüfung fehlgeschlagen"
 python3 - "$data/db.sqlite" <<'PY'
import sqlite3,sys
c=sqlite3.connect(sys.argv[1]); assert c.execute("SELECT name FROM devices WHERE id=7").fetchone()[0]=='PC-7'; assert c.execute("SELECT username FROM users WHERE id=1").fetchone()[0]=='lehrer'
PY
done
printf '99.0.0\n' > "$app/VERSION"; printf 'neuere Anwendung\n' > "$app/app.py"
if run_update >/dev/null 2>&1; then echo 'Rückstufung wurde nicht verweigert'; exit 1; fi
[[ "$(cat "$app/app.py")" == 'neuere Anwendung' && "$(cat "$app/VERSION")" == '99.0.0' ]] || die "Prüfung fehlgeschlagen"
rm -rf "$app/client"
printf 'old application\n' > "$app/app.py"; printf 'old unit\n' > "$unit"; printf 'old launcher\n' > "$launcher"
if SCHULLINUX_TEST_MODE=1 SCHULLINUX_FORCE_FAIL_AFTER_COPY=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh; then exit 1; fi
[[ "$(cat "$app/app.py")" == 'old application' ]] || die "Prüfung fehlgeschlagen"
[[ "$(cat "$unit")" == 'old unit' ]] || die "Prüfung fehlgeschlagen"
[[ "$(cat "$launcher")" == 'old launcher' ]] || die "Prüfung fehlgeschlagen"
[[ ! -e "$app/client" ]] || die "Prüfung fehlgeschlagen"
# Ungültige installierte VERSION, Zehnerstellen (0.11.9 < 0.11.10) und ungültige Archivversion.
printf 'kaputt\n' > "$app/VERSION"; printf 'unverändert\n' > "$app/app.py"
if run_update >/dev/null 2>&1; then echo 'Ungültige VERSION nicht verweigert'; exit 1; fi
[[ "$(cat "$app/app.py")" == 'unverändert' ]] || die "Prüfung fehlgeschlagen"
printf '0.11.9\n' > "$app/VERSION"
stage=$(mktemp -d); tar --exclude=./.git --exclude=./graphify-out -cf - . | tar -xf - -C "$stage"; printf '0.11.10\n' > "$stage/VERSION"
(cd "$stage" && SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh >/dev/null 2>&1)
[[ "$(cat "$app/VERSION")" == '0.11.10' ]] || die "Prüfung fehlgeschlagen"
printf '1.0.0-rc1\n' > "$stage/VERSION"
if (cd "$stage" && SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$app" SCHULLINUX_DATA_DIR="$data" SCHULLINUX_DB="$data/db.sqlite" SCHULLINUX_UNIT_FILE="$unit" SCHULLINUX_UPDATER_BIN="$launcher" SCHULLINUX_BACKUP_BASE="$backup" bash scripts/update.sh >/dev/null 2>&1); then echo 'Ungültige Archivversion nicht verweigert'; exit 1; fi
rm -rf "$stage"
# C17-053: nur die neuesten Sicherungen bleiben; fremde Ordner, Verknüpfungen und Handsicherungen werden nicht angefasst; bei zu wenig Platz ändert sich nichts.
printf '%s\n' "$target" > "$app/VERSION"; rm -rf "$backup"
mkdir -p "$backup/schullinux-manual-20260101-000000/data" "$backup/schullinux-OhneData/code" "$backup/c49-20260101" "$root/fremd/code" "$root/fremd/data"
ln -s "$root/fremd" "$backup/schullinux-LinkLink"
count(){ find "$backup" -mindepth 1 -maxdepth 1 -type d -name 'schullinux-????????' ! -name schullinux-OhneData | wc -l | tr -d ' '; }
age=1
for name in Alt00001 Alt00002 Alt00003; do
 mkdir -p "$backup/schullinux-$name/code" "$backup/schullinux-$name/data"; touch -t "20250101000$age" "$backup/schullinux-$name"; age=$((age+1))
done
run_update >"$root/keep.out"
[[ "$(count)" == 2 && -d "$backup/schullinux-Alt00003" && ! -e "$backup/schullinux-Alt00002" && ! -e "$backup/schullinux-Alt00001" ]] || die "Aufräumen der Sicherungen"
[[ "$(grep -c '^Alte Sicherung entfernt: ' "$root/keep.out")" == 2 ]] || die "Löschungen nicht genannt"
for keep in schullinux-manual-20260101-000000 schullinux-OhneData c49-20260101; do [[ -d "$backup/$keep" ]] || die "fremder Ordner gelöscht: $keep"; done
[[ -L "$backup/schullinux-LinkLink" && -d "$root/fremd/data" ]] || die "Verknüpfung angefasst"
SCHULLINUX_BACKUP_KEEP=1 run_update >/dev/null; [[ "$(count)" == 1 ]] || die "SCHULLINUX_BACKUP_KEEP=1"
if SCHULLINUX_BACKUP_KEEP=0 run_update >/dev/null 2>&1; then die "SCHULLINUX_BACKUP_KEEP=0 angenommen"; fi
printf 'unverändert\n' > "$app/app.py"
if SCHULLINUX_BACKUP_RESERVE_MB=999999999 run_update >"$root/space.out" 2>&1; then die "Update trotz Platzmangel"; fi
grep -q 'Es wurde nichts geändert' "$root/space.out" || die "Meldung zum Platzmangel fehlt"
[[ "$(cat "$app/app.py")" == 'unverändert' && "$(count)" == 1 ]] || die "Platzmangel hat etwas geändert"
# Scheitert das Kopieren der Sicherung, bleibt kein Bruchstück zurück.
# Eine unlesbare Datei lässt das Kopieren scheitern (als root nicht nachstellbar; update.sh setzt PATH selbst, eine cp-Attrappe greift deshalb nicht).
if [[ $EUID != 0 ]]; then
 printf 'geheim\n' > "$data/unlesbar"; chmod 000 "$data/unlesbar"; before=$(ls -A "$backup")
 if run_update >/dev/null 2>&1; then die "Kopierfehler nicht bemerkt"; fi
 [[ "$(ls -A "$backup")" == "$before" ]] || die "unvollständige Sicherung blieb zurück"
 rm -f "$data/unlesbar"
fi
echo 'Update- und Rollback-Test erfolgreich.'
