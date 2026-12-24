# Gemeinsame Dateiliste von scripts/install.sh und scripts/update.sh (wird mit "source" eingelesen, nicht ausführen).
# Eine neue Anwendungsdatei wird NUR HIER eingetragen; Neuinstallation und Update behandeln sie dann gleich.
# Neue Python-Module der Version 0.17.0 (transfers.py, uploads.py, library.py, exams_close.py) werden von ihrem Branch in beide Listen eingetragen; sl_check_release verweigert ein Release mit nicht eingetragenem *.py.
# Alle Pfade sind relativ zur Release-Wurzel. Kompatibel mit Bash 3.2 (keine assoziativen Arrays, keine leeren Arrays).

# Python-Module des Dienstes (werden vor jeder Änderung am System auf Syntaxfehler geprüft).
SL_PY_MODULES=(app.py manage.py agent_server.py agent_update.py onboarding.py sysmon.py agent_async.py agent_channel.py storage.py certlife.py library.py uploads.py transfers.py exams_close.py client/schullinux_school.py)
# Anwendungsdateien unter APP/ (Modus 644). onboarding.py wird von app.py und agent_server.py importiert.
SL_CODE_FILES=(app.py manage.py agent_server.py agent_update.py onboarding.py sysmon.py agent_async.py agent_channel.py storage.py certlife.py library.py uploads.py transfers.py exams_close.py VERSION)
# Client-Programme und -Installer unter APP/client/ (Modus 755); der Server liefert sie an Clients aus.
SL_CLIENT_SCRIPTS=(install-transfer-client.sh schullinux-transfer-sync install-maintenance-client.sh schullinux-maint schullinux-maint-gate schullinux-internet install-agent-client.sh schullinux-agent schullinux-helper schullinux-session-agent schullinux-unlock schullinux-updater schullinux-client-setup schullinux-setup-helper schullinux-setup-gui)
# Client-Dateien ohne Ausführungsrecht unter APP/client/ (Modus 644); onboarding.py lädt schullinux_school.py von dort.
SL_CLIENT_DATA=(schullinux_school.py)
# Pflichtdateien der Oberfläche; das Verzeichnis static/ wird vollständig kopiert.
SL_STATIC_REQUIRED=(index.html style.css app.js preview.js live.js streams.js control.js setup.html)
# Weitere Pflichtdateien im Release (Server-Einrichtungsskripte, Unit, Updater-Launcher).
SL_RELEASE_REQUIRED=(deployment/server/transfer-key.sh deployment/server/maintenance-key.sh systemd/schullinux.service scripts/schullinux-update)
# Verzeichnisse, deren Inhalt vollständig übernommen wird; je Muster muss mindestens eine Datei passen.
SL_RELEASE_GLOBS=('client/desktop/*' 'client/units/*' 'deployment/trust/*.pub' 'deployment/server/*.sh')

# Prüft das Release im aktuellen Verzeichnis (Release-Wurzel). Gibt bei Fehlern den ersten Mangel auf stderr aus.
sl_check_release() {
 local f g
 for f in "${SL_PY_MODULES[@]}" "${SL_CODE_FILES[@]}" "${SL_RELEASE_REQUIRED[@]}"; do [[ -f $f ]] || { echo "Release unvollständig: $f fehlt" >&2; return 1; }; done
 for f in "${SL_CLIENT_SCRIPTS[@]}" "${SL_CLIENT_DATA[@]}"; do [[ -f client/$f ]] || { echo "Release unvollständig: client/$f fehlt" >&2; return 1; }; done
 for f in "${SL_STATIC_REQUIRED[@]}"; do [[ -f static/$f ]] || { echo "Release unvollständig: static/$f fehlt" >&2; return 1; }; done
 for g in "${SL_RELEASE_GLOBS[@]}"; do compgen -G "$g" >/dev/null || { echo "Release unvollständig: $g fehlt" >&2; return 1; }; done
 # Ein Python-Modul in der Release-Wurzel, das nicht in beiden Listen steht, würde stillschweigend nicht installiert (Import-Fehler erst im Betrieb).
 for f in *.py; do
  [[ -e $f ]] || continue
  [[ " ${SL_PY_MODULES[*]} " == *" $f "* && " ${SL_CODE_FILES[*]} " == *" $f "* ]] || { echo "Release unvollständig: $f ist nicht in scripts/lib-files.sh eingetragen (SL_PY_MODULES und SL_CODE_FILES)" >&2; return 1; }
 done
 for f in "${SL_PY_MODULES[@]}" "${SL_CODE_FILES[@]}"; do [[ ! -L $f ]] || { echo "Release enthält Symlinks ($f); Abbruch" >&2; return 1; }; done
 # Der Installer läuft als root: Verknüpfungen im Release würden beim Kopieren aufgelöst oder unverändert mitgenommen.
 if [[ -n $(find static client deployment systemd scripts nginx agent-packages -type l -print -quit 2>/dev/null) ]]; then echo 'Release enthält Symlinks; Abbruch' >&2; return 1; fi
 if ! compgen -G 'agent-packages/client/schullinux-client_*_all.deb' >/dev/null; then echo 'Hinweis: agent-packages/client/ enthält kein Client-Paket (.deb); die Geräteregistrierung meldet dies, bis es bereitgestellt ist.' >&2; fi
}

# Übersetzt alle Module, ohne __pycache__ ins Release zu schreiben (Release-Wurzel als Arbeitsverzeichnis).
sl_compile() {
 local tmp; tmp=$(mktemp -d) || return 1
 python3 -I - "$tmp" "${SL_PY_MODULES[@]}" <<'PY' || { rm -rf "$tmp"; return 1; }
import os, py_compile, sys
for i, name in enumerate(sys.argv[2:]):
    py_compile.compile(name, cfile=os.path.join(sys.argv[1], "%d.pyc" % i), doraise=True)
PY
 rm -rf "$tmp"
}

# Legt das Release (Quelle $1) unter dem Anwendungsverzeichnis $2 ab. Bestehende agent-packages bleiben erhalten.
sl_install_release() {
 local src=$1 dest=$2 f
 install -d -m 755 "$dest" "$dest/static" "$dest/client" "$dest/client/desktop" "$dest/client/units" "$dest/deployment/trust" "$dest/deployment/server" "$dest/agent-packages"
 for f in "${SL_CODE_FILES[@]}"; do install -m 644 "$src/$f" "$dest/$f"; done
 cp -a "$src/static/." "$dest/static/"
 for f in "${SL_CLIENT_SCRIPTS[@]}"; do install -m 755 "$src/client/$f" "$dest/client/$f"; done
 for f in "${SL_CLIENT_DATA[@]}"; do install -m 644 "$src/client/$f" "$dest/client/$f"; done
 install -m 644 "$src"/client/desktop/* "$dest/client/desktop/"
 install -m 644 "$src"/client/units/* "$dest/client/units/"
 install -m 644 "$src"/deployment/trust/*.pub "$dest/deployment/trust/"
 # Die Prüfschlüssel unter APP sind Teil des Releases: Ein entfernter (widerrufener) Schlüssel darf nicht liegen bleiben, sonst vertraut ihm der Server weiter
 # und nennt ihn in der Schulkonfiguration. Eigene Schlüssel gehören nach /etc/schullinux/update-trust.
 for f in "$dest"/deployment/trust/*.pub; do
  [[ -e $f || -L $f ]] || continue
  [[ -f $src/deployment/trust/${f##*/} ]] || { rm -f -- "$f"; echo "Prüfschlüssel ist nicht mehr Teil des Releases und wurde entfernt: ${f##*/}"; }
 done
 install -m 755 "$src"/deployment/server/*.sh "$dest/deployment/server/"
 [[ ! -d $src/agent-packages ]] || cp -a "$src/agent-packages/." "$dest/agent-packages/"
 # Der Dienst läuft als eigener Benutzer und muss alles lesen, aber nichts ändern können (auch bei restriktiver umask des Aufrufers).
 chmod -R u+rwX,go+rX,go-w "$dest/static" "$dest/agent-packages"
 # cp -a übernimmt den Eigentümer der Quelle: gehört das Release einem anderen Konto, dürfte dieses sonst die ausgelieferten Skripte ändern.
 [[ $EUID != 0 ]] || chown -R root:root "$dest"
}

# Systemd-Unit ($2) und Updater-Launcher ($3) aus dem Release ($1) installieren.
sl_install_system() {
 install -d -m 755 "$(dirname "$2")" "$(dirname "$3")"
 install -m 644 "$1/systemd/schullinux.service" "$2"
 install -m 755 "$1/scripts/schullinux-update" "$3"
}

# Legt die Datenverzeichnisse für den Upload in Stücken und die Bibliothek an: uploads (Bestand der 0.16.0), uploads/.sessions und library, je Modus 0700.
# $1 = Datenverzeichnis, $2 = Dienstbenutzer (leer: Eigentümer nicht ändern, Testmodus). Läuft als root: jede Ebene wird relativ zum geöffneten Elternverzeichnis
# mit O_NOFOLLOW angelegt/geöffnet und über den Dateideskriptor gesetzt (fchmod/fchown); eine vom Dienst untergeschobene Verknüpfung oder Datei bricht mit Fehler ab,
# ohne dass ein Ziel außerhalb verändert wird. Vorhandene Inhalte bleiben unangetastet (nur Verzeichnismodus und Eigentümer). Idempotent.
sl_prepare_data_dirs() {
 python3 -I - "$1" "${2:-}" <<'PY' || return 1
import os, pwd, sys
data, owner = sys.argv[1:3]
uid = gid = -1
if owner and os.geteuid() == 0:
    entry = pwd.getpwnam(owner); uid, gid = entry.pw_uid, entry.pw_gid
FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
def step(parent, name, shown):
    try: os.mkdir(name, 0o700, dir_fd=parent)
    except FileExistsError: pass
    try: fd = os.open(name, FLAGS, dir_fd=parent)
    except OSError as e:
        print("Datenverzeichnis unsicher (Verknüpfung oder kein Verzeichnis): %s (%s); nichts verändert." % (shown, e.strerror), file=sys.stderr); sys.exit(1)
    os.fchmod(fd, 0o700)
    if uid >= 0:
        st = os.fstat(fd)
        if (st.st_uid, st.st_gid) != (uid, gid): os.fchown(fd, uid, gid)
    return fd
root = os.open(data, FLAGS)
for rel in ("uploads", "uploads/.sessions", "library"):
    fd, shown = root, data
    for part in rel.split("/"):
        shown += "/" + part; nxt = step(fd, part, shown)
        if fd != root: os.close(fd)
        fd = nxt
    os.close(fd)
PY
}

# Konsistente Sicherung der Datenbank ($1) nach $2 mit der SQLite-Backup-Schnittstelle (Dienst gestoppt; ergänzt die Dateikopie des Datenverzeichnisses).
# Die Zieldatei darf nicht existieren (0600, O_EXCL); danach wird sie mit PRAGMA integrity_check geprüft.
sl_backup_db() {
 python3 -I - "$1" "$2" <<'PY' || return 1
import os, sqlite3, sys
src, dst = sys.argv[1:3]
os.close(os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600))
a = sqlite3.connect(src, timeout=15); b = sqlite3.connect(dst)
try:
    a.backup(b); b.commit()
    result = b.execute("PRAGMA integrity_check").fetchone()[0]
finally:
    a.close(); b.close()
if result != "ok": sys.exit("Sicherung der Datenbank fehlerhaft: " + str(result))
PY
}
