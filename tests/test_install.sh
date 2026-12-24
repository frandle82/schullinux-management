#!/bin/bash
# Neuinstallation und Update in einem temporären Verzeichnis (scripts/install.sh und scripts/update.sh im Testmodus):
# kein root, kein apt, kein systemctl, kein nginx, keine Produktionspfade. Prüft, dass beide Skripte dieselbe Dateiliste
# (scripts/lib-files.sh) anwenden und eine Neuinstallation alles enthält, was der Dienst und die Client-Auslieferung brauchen.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
repo=$(pwd)
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
export PYTHONDONTWRITEBYTECODE=1
fail(){ echo "FEHLER: $*" >&2; exit 1; }

# Bei "bash -n a b" wird nur a geprüft; deshalb einzeln.
for f in scripts/install.sh scripts/update.sh scripts/lib-files.sh tests/test_install.sh tests/test_update.sh tests/test_nginx_uploads.sh deployment/server/nginx-uploads.sh; do bash -n "$f" || fail "Syntax $f"; done

# Pfade eines Testlaufs unterhalb von $1.
paths(){ APP="$1/opt/schullinux"; DATA="$1/var/lib/schullinux"; ETC="$1/etc/schullinux"; UNIT="$1/etc/systemd/system/schullinux.service"; LAUNCHER="$1/usr/local/sbin/schullinux-update"; AVAIL="$1/etc/nginx/sites-available/schullinux"; ENABLED="$1/etc/nginx/sites-enabled/schullinux"; BACKUP="$1/backups"; }
# Skript $1 (install.sh/update.sh) mit Release-Wurzel $2 und Testpfaden ausführen; weitere Variablen als Argumente.
run(){ local script=$1 rel=$2; shift 2; (cd "$rel" && env "$@" SCHULLINUX_TEST_MODE=1 SCHULLINUX_APP_DIR="$APP" SCHULLINUX_DATA_DIR="$DATA" SCHULLINUX_DB="$DATA/db.sqlite" SCHULLINUX_ETC_DIR="$ETC" SCHULLINUX_UNIT_FILE="$UNIT" SCHULLINUX_UPDATER_BIN="$LAUNCHER" SCHULLINUX_NGINX_AVAILABLE="$AVAIL" SCHULLINUX_NGINX_ENABLED="$ENABLED" SCHULLINUX_BACKUP_BASE="$BACKUP" bash "scripts/$script"); }
# Inhaltsverzeichnis eines Baums: Pfad, Modus, Prüfsumme (ohne __pycache__).
tree(){ python3 -I - "$1" <<'PY'
import hashlib, os, stat, sys
base = sys.argv[1]
for d, dirs, files in os.walk(base):
    dirs[:] = sorted(x for x in dirs if x != "__pycache__")
    for n in sorted(files):
        p = os.path.join(d, n); st = os.lstat(p)
        digest = "link" if stat.S_ISLNK(st.st_mode) else hashlib.sha256(open(p, "rb").read()).hexdigest()
        print(os.path.relpath(p, base), oct(stat.S_IMODE(st.st_mode)), digest)
PY
}
# Release-Kopie ohne Git, Dokumentation und Caches.
stage_release(){ mkdir -p "$1"; tar --exclude=__pycache__ -cf - VERSION *.py static client deployment systemd scripts nginx agent-packages | tar -xf - -C "$1"; }

# --- 1. Neuinstallation mit vorhandenen TLS- und Veyon-Dateien (müssen unverändert bleiben) ---
paths "$root/a"; mkdir -p "$ETC"
printf 'CERT-BESTAND\n' > "$ETC/tls.crt"; printf 'KEY-BESTAND\n' > "$ETC/tls.key"; chmod 600 "$ETC/tls.key"
printf '{"api_url":"http://127.0.0.1:11080/api/v1","key_name":"eigener"}\n' > "$ETC/veyon.json"
cert_hash=$(shasum -a 256 "$ETC/tls.crt" | cut -d' ' -f1); key_hash=$(shasum -a 256 "$ETC/tls.key" | cut -d' ' -f1); veyon_hash=$(shasum -a 256 "$ETC/veyon.json" | cut -d' ' -f1)
run install.sh "$repo" > "$root/a.out" 2>&1 || { cat "$root/a.out"; fail 'Neuinstallation fehlgeschlagen'; }
[[ "$(shasum -a 256 "$ETC/tls.crt" | cut -d' ' -f1)" == "$cert_hash" && "$(shasum -a 256 "$ETC/tls.key" | cut -d' ' -f1)" == "$key_hash" ]] || fail 'Vorhandene TLS-Dateien wurden verändert'
[[ "$(shasum -a 256 "$ETC/veyon.json" | cut -d' ' -f1)" == "$veyon_hash" ]] || fail 'Vorhandene veyon.json wurde verändert'
[[ -f "$DATA/db.sqlite" ]] || fail 'Datenbank wurde nicht angelegt'
A_APP="$APP"; A_DATA="$DATA"; A_UNIT="$UNIT"; A_LAUNCHER="$LAUNCHER"; A_AVAIL="$AVAIL"; A_ENABLED="$ENABLED"; A_ETC="$ETC"

# --- 2. Alles, was der Dienst importiert oder lädt, liegt nach der Neuinstallation vor (Importgraph über alle Projektmodule, transitiv) ---
lists=$(. scripts/lib-files.sh; printf 'PY %s\n' "${SL_PY_MODULES[@]}"; printf 'CODE %s\n' "${SL_CODE_FILES[@]}")
LISTS="$lists" python3 -I - "$repo" "$A_APP" <<'PY' || fail 'Importgraph-Prüfung fehlgeschlagen'
import ast, os, re, sys
repo, app = sys.argv[1:3]
listed = {"PY": set(), "CODE": set()}
for line in os.environ["LISTS"].splitlines():
    kind, name = line.split(" ", 1); listed[kind].add(name)
entry = ("app.py", "manage.py", "agent_server.py", "agent_update.py", "onboarding.py")
local = {f[:-3] for f in os.listdir(repo) if f.endswith(".py")}
need, todo, edges = set(), list(entry), {}
while todo:
    name = todo.pop()
    if name in need: continue
    need.add(name)
    src = open(os.path.join(repo, name), encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else []
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) in ("import_module", "__import__") and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            mods.append(node.args[0].value)
        for m in mods:
            top = m.split(".")[0]
            if top in local and top + ".py" not in need: todo.append(top + ".py"); edges.setdefault(name, set()).add(top + ".py")
    # feste Verweise auf Dateien, die der Dienst zur Laufzeit liest oder lädt (client/..., static/...)
    for m in re.finditer(r'"client"\s*/\s*"([\w.-]+)"', src): need.add("client/" + m.group(1))
    for m in re.finditer(r'["\'](static|client)/([\w.-]+)["\']', src): need.add(m.group(1) + "/" + m.group(2))
modules = {n for n in need if n.endswith(".py") and "/" not in n}
# Jedes (transitiv) importierte Projektmodul steht in beiden Listen; ebenso jedes Python-Modul der Release-Wurzel (ein neues Modul darf nie nur im Repository liegen).
top_level = {f for f in os.listdir(repo) if f.endswith(".py")}
for label, names in (("importiert", modules), ("im Repository", top_level)):
    for kind, what in (("PY", "SL_PY_MODULES"), ("CODE", "SL_CODE_FILES")):
        missing = sorted(names - listed[kind])
        if missing: sys.exit("scripts/lib-files.sh: %s fehlt (%s): %s" % (what, label, ", ".join(missing)))
stale = sorted(f for f in listed["PY"] | listed["CODE"] if f.endswith(".py") and "/" not in f and not os.path.isfile(os.path.join(repo, f)))
# Eingetragene, aber (noch) nicht vorhandene Module sind kein Fehler dieses Tests; sl_check_release verweigert dann das Release.
missing = sorted(p for p in need if not os.path.isfile(os.path.join(app, p)))
if missing: sys.exit("Nach der Neuinstallation fehlen: " + ", ".join(missing))
print("Importierte/geladene Dateien geprüft:", len(need), "(Module im Importgraph: %d, Einträge ohne Datei: %s)" % (len(modules), stale or "keine"))
PY
# Alles aus client/ (auch Unterverzeichnisse) sowie die Server-Skripte, Schlüssel und das Client-Paket werden ausgeliefert.
(cd "$repo" && find client -type f ! -path '*/__pycache__/*' ! -name '*.pyc' | sort) | while IFS= read -r f; do [[ -f "$A_APP/$f" ]] || fail "Nicht installiert: $f"; done
for f in "$repo"/deployment/server/*.sh "$repo"/deployment/trust/*.pub; do rel=${f#"$repo"/}; [[ -f "$A_APP/$rel" ]] || fail "Nicht installiert: $rel"; done
diff -r -x __pycache__ "$repo/static" "$A_APP/static" >/dev/null || fail 'static/ weicht vom Release ab'
diff -r -x __pycache__ "$repo/agent-packages" "$A_APP/agent-packages" >/dev/null || fail 'agent-packages/ weicht vom Release ab'
ls "$A_APP"/agent-packages/client/schullinux-client_*_all.deb >/dev/null || fail 'Client-Paket (.deb) fehlt'
ls "$A_APP"/agent-packages/client/schullinux-client_*_all.deb.sig >/dev/null || fail 'Signatur des Client-Pakets fehlt'
[[ ! -d "$A_APP/deployment/trust" ]] || ls "$A_APP"/deployment/trust/*.pub >/dev/null || fail 'Vertrauensschlüssel fehlen'
[[ -x "$A_APP/client/install-agent-client.sh" && -x "$A_APP/client/schullinux-agent" && -x "$A_APP/deployment/server/transfer-key.sh" ]] || fail 'Ausführungsrechte fehlen'
[[ ! -x "$A_APP/onboarding.py" && ! -x "$A_APP/client/schullinux_school.py" ]] || fail 'Modul unnötig ausführbar'
[[ -z "$(find "$A_APP" -not -name __pycache__ \( -perm -020 -o -perm -002 \) -not -type l | head -1)" ]] || fail 'Gruppen- oder weltschreibbare Datei in der Anwendung'
cmp -s "$repo/systemd/schullinux.service" "$A_UNIT" || fail 'systemd-Unit weicht ab'
cmp -s "$repo/scripts/schullinux-update" "$A_LAUNCHER" || fail 'Updater-Launcher weicht ab'
[[ -x "$A_LAUNCHER" && "$(readlink "$A_ENABLED")" == "$A_AVAIL" ]] && cmp -s "$repo/nginx/schullinux.conf" "$A_AVAIL" || fail 'Nginx-Konfiguration nicht bereitgestellt'

# --- 3. systemd-Unit: SQLite legt WAL- und SHM-Datei neben der Datenbank ab; ReadWritePaths muss dieses Verzeichnis abdecken ---
grep -qx 'ReadWritePaths=/var/lib/schullinux' "$A_UNIT" && grep -qx 'Environment=SCHULLINUX_DATA_DIR=/var/lib/schullinux' "$A_UNIT" || fail 'Unit: Datenverzeichnis und ReadWritePaths stimmen nicht überein'
python3 -I - "$A_DATA" <<'PY'
import os, sqlite3, sys
data = sys.argv[1]; db = os.path.join(data, "db.sqlite")
c = sqlite3.connect(db)
assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal", "Datenbank nicht im WAL-Modus"
c.execute("CREATE TABLE IF NOT EXISTS wal_probe(x)"); c.execute("INSERT INTO wal_probe VALUES(1)"); c.commit()
names = {n for n in os.listdir(data)}
assert {"db.sqlite-wal", "db.sqlite-shm"} <= names, "WAL/SHM liegen nicht neben der Datenbank: %s" % sorted(names)
c.close()
PY
[[ -z "$(find "$root/a" \( -name '*.sqlite-wal' -o -name '*.sqlite-shm' \) -not -path "$A_DATA/*" | head -1)" ]] || fail 'WAL-Dateien außerhalb des Datenverzeichnisses'
[[ "$(stat -c %a "$A_DATA" 2>/dev/null || stat -f %Lp "$A_DATA")" == 750 ]] || fail 'Datenverzeichnis nicht 0750'
# Upload in Stücken und Bibliothek: Verzeichnisse 0700 (Eigentümer = Dienstbenutzer nur als root prüfbar; der Test läuft ohne root)
for d in uploads uploads/.sessions library; do [[ -d "$A_DATA/$d" && ! -L "$A_DATA/$d" && "$(stat -c %a "$A_DATA/$d" 2>/dev/null || stat -f %Lp "$A_DATA/$d")" == 700 ]] || fail "Datenverzeichnis $d fehlt oder nicht 0700"; done
# Migration idempotent: zweimal "manage.py migrate" auf der frisch installierten Datenbank ändert Schema und Migrationseinträge nicht
dbstate(){ python3 -I - "$1" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
print(sorted(tuple(r) for r in c.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")))
print(sorted(r[0] for r in c.execute("SELECT version FROM schema_migrations")))
PY
}
s0=$(dbstate "$A_DATA/db.sqlite" | shasum -a 256)
for _ in 1 2; do SCHULLINUX_DATA_DIR="$A_DATA" SCHULLINUX_DB="$A_DATA/db.sqlite" python3 "$A_APP/manage.py" migrate >/dev/null || fail 'manage.py migrate fehlgeschlagen'; done
[[ "$(dbstate "$A_DATA/db.sqlite" | shasum -a 256)" == "$s0" ]] || fail 'Migration ist nicht idempotent (Schema oder Einträge geändert)'
# Vorhandene Inhalte in uploads/library bleiben bei erneuter Vorbereitung unangetastet, Modus wird auf 0700 zurückgesetzt
printf 'x\n' > "$A_DATA/library/probe"; chmod 755 "$A_DATA/library"
(. "$repo/scripts/lib-files.sh"; sl_prepare_data_dirs "$A_DATA") || fail 'erneute Vorbereitung der Datenverzeichnisse fehlgeschlagen'
[[ "$(cat "$A_DATA/library/probe")" == x && "$(stat -c %a "$A_DATA/library" 2>/dev/null || stat -f %Lp "$A_DATA/library")" == 700 ]] || fail 'Vorbereitung ist nicht idempotent oder berührt Inhalte'
rm -f "$A_DATA/library/probe"

# --- 4. Erneute Installation wird verweigert und lässt alles unverändert ---
before=$(tree "$root/a" | grep -v 'db.sqlite' | shasum -a 256)
if run install.sh "$repo" >/dev/null 2>&1; then fail 'Zweite Installation wurde nicht verweigert'; fi
[[ "$(tree "$root/a" | grep -v 'db.sqlite' | shasum -a 256)" == "$before" ]] || fail 'Verweigerte Installation hat Dateien verändert'

# --- 5. Neuinstallation ohne TLS: Paar wird erzeugt (Schlüssel 0600, Zertifikat lesbar) ---
paths "$root/b"
run install.sh "$repo" > "$root/b.out" 2>&1 || { cat "$root/b.out"; fail 'Neuinstallation ohne TLS fehlgeschlagen'; }
[[ -s "$ETC/tls.crt" && -s "$ETC/tls.key" ]] || fail 'TLS-Paar nicht erzeugt'
[[ "$(stat -c %a "$ETC/tls.key" 2>/dev/null || stat -f %Lp "$ETC/tls.key")" == 600 && "$(stat -c %a "$ETC/tls.crt" 2>/dev/null || stat -f %Lp "$ETC/tls.crt")" == 644 ]] || fail 'Rechte des neuen TLS-Paars falsch'
B_APP="$APP"
[[ ! -e "$ETC/veyon.json" ]] || fail 'Neuinstallation legt eine veyon.json an'
[[ -f "$DATA/db.sqlite" ]] || fail 'Datenbank wurde nicht angelegt'

# --- 6. Update auf einem Altbestand liefert exakt dieselbe Anwendungsdatei-Liste wie die Neuinstallation ---
paths "$root/c"; mkdir -p "$APP/static" "$DATA" "$(dirname "$UNIT")" "$(dirname "$LAUNCHER")"
printf 'old\n' > "$APP/app.py"; printf 'old unit\n' > "$UNIT"; printf 'old launcher\n' > "$LAUNCHER"
python3 -I - "$DATA/db.sqlite" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT,password TEXT); CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT,host TEXT,room TEXT); INSERT INTO users VALUES(1,'lehrer','hash'); INSERT INTO devices VALUES(7,'PC-7','10.1.1.195','Raum 1');"); c.commit(); c.close()
PY
run update.sh "$repo" > "$root/c.out" 2>&1 || { cat "$root/c.out"; fail 'Update auf Altbestand fehlgeschlagen'; }
C_APP="$APP"
tree "$A_APP" > "$root/tree.a"; tree "$B_APP" > "$root/tree.b"; tree "$C_APP" > "$root/tree.c"
diff "$root/tree.a" "$root/tree.b" >/dev/null || { diff "$root/tree.a" "$root/tree.b" | head; fail 'Zwei Neuinstallationen unterscheiden sich'; }
diff "$root/tree.a" "$root/tree.c" || fail 'Neuinstallation und Update liefern unterschiedliche Dateien (Liste oder Rechte)'

# --- 7. Update über eine Neuinstallation (Alltagsfall): Daten bleiben, gleiche Dateien, Rückbau bei Fehler ---
paths "$root/a"
python3 -I - "$DATA/db.sqlite" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("CREATE TABLE IF NOT EXISTS keep(x)"); c.execute("INSERT INTO keep VALUES('bleibt')"); c.commit(); c.close()
PY
printf '0.0.1\n' > "$APP/VERSION"
run update.sh "$repo" SCHULLINUX_ETC_DIR="$ETC" > "$root/u.out" 2>&1 || fail 'Update über Neuinstallation fehlgeschlagen'
grep -q 'agent.json fehlt' "$root/u.out" || fail 'Warnung zu fehlender agent.json fehlt'
printf '{}\n' > "$ETC/agent.json"
run update.sh "$repo" > "$root/u.out" 2>&1 || fail 'Update mit leerer agent.json fehlgeschlagen'
grep -q 'agent.json fehlt' "$root/u.out" || fail 'Warnung zu unwirksamer agent.json fehlt'
printf '{"enabled":true,"server_names":["127.0.0.1"]}\n' > "$ETC/agent.json"; printf 'alt\n' > "$APP/static/presentation.js"
run update.sh "$repo" > "$root/u.out" 2>&1 || fail 'Update mit agent.json fehlgeschlagen'
! grep -q 'agent.json fehlt' "$root/u.out" || fail 'Warnung trotz agent.json'
if [[ ! -e "$repo/static/presentation.js" ]]; then [[ ! -e "$APP/static/presentation.js" ]] || fail 'Altdatei presentation.js blieb liegen'; else cp "$repo/static/presentation.js" "$APP/static/presentation.js"; fi
rm -f "$ETC/agent.json"
tree "$APP" | diff - "$root/tree.a" || fail 'Update über Neuinstallation ändert die Dateiliste'
[[ "$(python3 -I -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("SELECT x FROM keep").fetchone()[0])' "$DATA/db.sqlite")" == bleibt ]] || fail 'Daten gingen beim Update verloren'
printf '0.0.1\n' > "$APP/VERSION"; printf 'lokale Aenderung\n' > "$APP/client/schullinux-agent"
snap=$(tree "$APP" | shasum -a 256)
if run update.sh "$repo" SCHULLINUX_FORCE_FAIL_AFTER_COPY=1 >/dev/null 2>&1; then fail 'Fehlerhaftes Update wurde nicht abgebrochen'; fi
[[ "$(tree "$APP" | shasum -a 256)" == "$snap" ]] || fail 'Rückbau nach Fehler stellt die Anwendung nicht wieder her'
[[ "$(python3 -I -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("SELECT x FROM keep").fetchone()[0])' "$DATA/db.sqlite")" == bleibt ]] || fail 'Daten nach Rückbau verändert'

# Release ohne static/presentation.js: die ausgelieferte Altdatei wird entfernt.
stage_release "$root/s-alt"; rm -f "$root/s-alt/static/presentation.js"; printf 'alt\n' > "$APP/static/presentation.js"
run update.sh "$root/s-alt" >/dev/null 2>&1 || fail 'Update ohne presentation.js fehlgeschlagen'
[[ ! -e "$APP/static/presentation.js" ]] || fail 'Altdatei presentation.js blieb liegen'

# --- 8. Unvollständige oder unsichere Releases ändern nichts am System ---
nothing_created(){ [[ ! -e "$1/opt" && ! -e "$1/var" && ! -e "$1/etc" ]] || fail "Abgebrochene Installation hat Pfade angelegt ($2)"; }
broken(){ # Name, Änderung an der Release-Kopie (Befehl); erwartet Abbruch ohne Spuren
 local name=$1; shift; stage_release "$root/s-$name"; (cd "$root/s-$name" && "$@")
 paths "$root/t-$name"; mkdir -p "$root/t-$name"
 if run install.sh "$root/s-$name" >/dev/null 2>&1; then fail "Installation trotz Fehler akzeptiert: $name"; fi
 nothing_created "$root/t-$name" "$name"
}
broken syntax sh -c 'printf "def kaputt(:\n" >> onboarding.py'
broken fehlt-client rm client/schullinux-unlock
broken fehlt-onboarding rm onboarding.py
broken fehlt-trust sh -c 'rm deployment/trust/*.pub'
broken symlink ln -s /etc/hosts static/verknuepfung
broken fehlt-storage rm storage.py
broken nicht-eingetragen sh -c 'printf "X = 1\n" > neues_modul.py'
# Verknüpfung im Datenverzeichnis: Installation bricht ab, das Ziel außerhalb bleibt unverändert, es wurde nichts installiert
for victim in library uploads uploads/.sessions; do
 paths "$root/d"; rm -rf "$root/d"; mkdir -p "$DATA" "$root/outside"; chmod 755 "$root/outside"
 case $victim in uploads/.sessions) mkdir -m 700 "$DATA/uploads"; ln -s "$root/outside" "$DATA/$victim";; *) ln -s "$root/outside" "$DATA/$victim";; esac
 if run install.sh "$repo" >/dev/null 2>"$root/d.err"; then fail "Installation mit Verknüpfung $victim akzeptiert"; fi
 grep -q 'Datenverzeichnis unsicher' "$root/d.err" || fail "Meldung zur Verknüpfung fehlt ($victim)"
 [[ "$(stat -c %a "$root/outside" 2>/dev/null || stat -f %Lp "$root/outside")" == 755 && -z "$(ls -A "$root/outside")" ]] || fail "Ziel der Verknüpfung $victim wurde verändert"
 [[ ! -e "$APP/app.py" && ! -e "$DATA/db.sqlite" ]] || fail "Installation hat trotz Verknüpfung $victim Dateien angelegt"
done
# update.sh verweigert dasselbe, ohne die bestehende Anwendung anzufassen
paths "$root/c"; snap=$(tree "$APP" | shasum -a 256)
stage_release "$root/s-update"; rm "$root/s-update/client/schullinux-session-agent"
printf '0.0.1\n' > "$APP/VERSION"; snap=$(tree "$APP" | shasum -a 256)
if run update.sh "$root/s-update" >/dev/null 2>&1; then fail 'Update mit unvollständigem Release akzeptiert'; fi
[[ "$(tree "$APP" | shasum -a 256)" == "$snap" ]] || fail 'Unvollständiges Release hat die Anwendung verändert'
stage_release "$root/s-nolib"; rm "$root/s-nolib/scripts/lib-files.sh"
if run update.sh "$root/s-nolib" >/dev/null 2>&1; then fail 'Update ohne lib-files.sh akzeptiert'; fi

# --- 9. Keine zweite Dateiliste mehr in den Skripten ---
grep -q 'lib-files.sh' scripts/install.sh && grep -q 'lib-files.sh' scripts/update.sh || fail 'install.sh/update.sh lesen lib-files.sh nicht ein'
! grep -nE 'install -m (644|755) (app\.py|client/|deployment/|"\$src/(app|client))' scripts/install.sh scripts/update.sh || fail 'Eine Skriptdatei führt wieder eine eigene Installationsliste'
echo 'Installations- und Dateilisten-Test erfolgreich.'
