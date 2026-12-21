#!/bin/bash
# Profilreset ohne Root: eine Kopie von profilctl mit umgeschriebenen Pfaden läuft in einem
# Wegwerfverzeichnis; Systembefehle sind Attrappen. Das Originalskript wird nie ausgeführt.
set -Eeuo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
base=$(cd "$(mktemp -d)" && pwd -P)
trap 'rm -rf "$base"' EXIT
ME=$(id -un); MYUID=$(id -u)
JETZT=1798000000 # nach der Mindestzeit des Skripts
TAG=86400
T=''

fail() { echo "FEHLER: $*" >&2; [[ ! -f $T/out ]] || cat "$T/out" >&2; exit 1; }

stub() { cat >"$T/bin/$1"; chmod +x "$T/bin/$1"; }

neu() { # frische Umgebung
 T=$base/$1
 mkdir -p "$T"/{bin,etc,home/schueler,opt/schule/musterprofil,run,libexec} \
  "$T"/srv/schullinux-transfer/{abgabe,unterricht} \
  "$T"/var/spool/cron/{crontabs,atjobs,atspool} "$T"/var/lib/systemd/linger "$T"/var/lib/schulprofil/abgaben
 sed -e '/^\[\[ \$EUID == 0 \]\]$/d' -e "s#^u=schueler\$#u=$ME#" \
  -e "s#/home/schueler#$T/home/schueler#g" -e "s#/opt/schule#$T/opt/schule#g" \
  -e "s#/srv/schullinux-transfer#$T/srv/schullinux-transfer#g" -e "s#/etc/#$T/etc/#g" \
  -e "s#/var/lib/schulprofil#$T/var/lib/schulprofil#g" -e "s#/var/lib/systemd#$T/var/lib/systemd#g" \
  -e "s#/var/lib/schullinux-transfer#$T/var/lib/schullinux-transfer#g" \
  -e "s#/var/spool/cron#$T/var/spool/cron#g" -e "s#/run/schullinux-transfer#$T/run/schullinux-transfer#g" \
  -e "s#/usr/local/libexec#$T/libexec#g" "$repo/deployment/client/profilctl" >"$T/schulprofil"
 # Sicherheitsnetz: kein Systempfad darf übrig sein.
 ! sed -e '1d' -e '/^ *#/d' -e "s#$T[^ \"':)]*##g" "$T/schulprofil" | grep -nE '(^|[ ="'"'"'(>])/(home|opt|srv|etc|run|var|usr)/' || fail 'Pfad nicht ersetzt'
 chmod +x "$T/schulprofil"
 : >"$T/log"; : >"$T/sessions"; : >"$T/mounts"
 echo "$JETZT" >"$T/now"
 echo muster >"$T/opt/schule/musterprofil/muster.txt"; touch "$T/opt/schule/profil-bereit"
 printf 'gast' >"$T/etc/cron.deny" # ohne Zeilenende
 printf 'games\n' >"$T/etc/at.deny"
 stub getent <<S
#!/bin/bash
echo "$ME:x:$MYUID:20::$T/home/schueler:/bin/bash"
S
 stub findmnt <<S
#!/bin/bash
if [[ \$1 == -n ]]; then echo ext4; else cat "$T/mounts"; fi
S
 stub flock <<S
#!/bin/bash
echo flock >>"$T/log"
S
 stub pgrep <<S
#!/bin/bash
echo pgrep >>"$T/log"
[[ -e "$T/busy" ]]
S
 stub pkill <<S
#!/bin/bash
echo "pkill \$1" >>"$T/log"
[[ \$1 != -KILL || -e "$T/unsterblich" ]] || rm -f "$T/busy"
S
 stub systemctl <<S
#!/bin/bash
echo "systemctl \$*" >>"$T/log"
if [[ \$1 == is-active ]]; then [[ ! -e "$T/ohne-logind" ]]; fi
S
 stub loginctl <<S
#!/bin/bash
if [[ \$1 == list-sessions ]]; then cat "$T/sessions"; elif [[ \$4 == State ]]; then cat "$T/state"; else cat "$T/class"; fi
S
 stub runuser <<'S'
#!/bin/bash
shift 3; exec "$@"
S
 stub rsync <<'S'
#!/bin/bash
src=${@: -2:1}; dst=${@: -1}
find "$dst" -mindepth 1 -delete; cp -R "$src". "$dst"
S
 stub date <<S
#!/bin/bash
if [[ \$1 == -u ]]; then echo 20261223T080000Z; else cat "$T/now"; fi
S
 stub sleep <<'S'
#!/bin/bash
S
}

lauf() { PATH="$T/bin:$PATH" bash "$T/schulprofil" "$@" >"$T/out" 2>&1; }
ok() { lauf "$@" || fail "schulprofil $* sollte gelingen"; }
nein() { ! lauf "$@" || fail "schulprofil $* sollte scheitern"; }
ordner() { find "$T/var/lib/schulprofil/abgaben" -mindepth 1 -maxdepth 1 -type d | sort; }
modus() { python3 -I -c 'import os,sys; print(oct(os.lstat(sys.argv[1]).st_mode & 0o777))' "$1"; }

schuelerdaten() {
 local h=$T/home/schueler
 mkdir -p "$h/Abgabe/Teil zwei"
 echo eins >"$h/Abgabe/Lösung (1).txt"; echo zwei >"$h/Abgabe/Teil zwei/b.txt"
 echo eingesammelt >"$T/srv/schullinux-transfer/abgabe/c.txt"
 echo blatt >"$T/srv/schullinux-transfer/unterricht/blatt.txt"
 echo rest >"$h/rest.txt"
 echo '@reboot x' >"$T/var/spool/cron/crontabs/$ME"
 echo job >"$T/var/spool/cron/atjobs/a0001"
 touch "$T/var/lib/systemd/linger/$ME"
}
unveraendert() {
 [[ -f "$T/home/schueler/rest.txt" && -f "$T/home/schueler/Abgabe/Lösung (1).txt" &&
    -f "$T/srv/schullinux-transfer/abgabe/c.txt" && -f "$T/srv/schullinux-transfer/unterricht/blatt.txt" &&
    ! -e "$T/home/schueler/muster.txt" ]] || fail 'Daten wurden verändert'
}

# Normaler Reset
neu normal; schuelerdaten; ok reset
h=$T/home/schueler; b=$(ordner)
[[ $(cat "$b/home/Lösung (1).txt") == eins && $(cat "$b/home/Teil zwei/b.txt") == zwei && $(cat "$b/austausch/c.txt") == eingesammelt ]] || fail 'Abgaben nicht gesichert'
[[ $(modus "$b") == 0o700 && ${b##*/} == 20261223T080000Z-?????? ]] || fail "Sicherungsordner $b"
[[ -f $h/muster.txt && ! -e $h/rest.txt && -d $h/Abgabe && -z $(ls -A "$h/Abgabe") ]] || fail 'Profil nicht zurückgesetzt'
[[ -z $(ls -A "$T/srv/schullinux-transfer/abgabe") && -z $(ls -A "$T/srv/schullinux-transfer/unterricht") ]] || fail 'Austauschordner nicht leer'
[[ ! -e $T/var/spool/cron/crontabs/$ME && ! -e $T/var/spool/cron/atjobs/a0001 && ! -e $T/var/lib/systemd/linger/$ME ]] || fail 'Zeitaufträge/linger'
[[ $(cat "$T/etc/cron.deny") == "gast"$'\n'"$ME" && $(cat "$T/etc/at.deny") == "games"$'\n'"$ME" ]] || fail 'Sperrlisten'
[[ $(head -1 "$T/log") == flock ]] || fail 'Sperre nicht vor den Prüfungen'
grep -q "systemctl stop user@$MYUID.service user-$MYUID.slice" "$T/log" || fail 'Benutzerdienst nicht gestoppt'
grep -q 'Abgaben gesichert: .* (3 Dateien)' "$T/out" || fail 'Meldung zur Sicherung'
marke=$T/var/lib/schulprofil/abgaben-reset
[[ $(cat "$marke") =~ ^[0-9]+$ ]] || fail 'Reset mit Abgaben nicht vermerkt'
! grep -q 'Lösung' "$T/out" || fail 'Dateinamen im Protokoll'
# Wiederholung: nichts Neues, alte Sicherung bleibt, keine doppelten Einträge; ein leerer Reset ändert die Marke nicht
echo 1 >"$marke"; ok reset
[[ $(cat "$marke") == 1 ]] || fail 'Leerer Reset überschreibt die Marke'
[[ $(ordner) == "$b" && -f "$b/home/Lösung (1).txt" && $(grep -c "^$ME\$" "$T/etc/cron.deny") == 1 ]] || fail 'Wiederholter Reset'
# Neue Abgabe mit gleichem Zeitstempel überschreibt nichts
echo neu >"$h/Abgabe/Lösung (1).txt"; ok reset
[[ $(ordner | wc -l | tr -d ' ') == 2 && $(cat "$b/home/Lösung (1).txt") == eins ]] || fail 'Sicherung überschrieben'
ok abgaben
grep -q "${b##*/}  3 Dateien" "$T/out" || fail 'Liste'

# Erlaubnislisten; at ohne Listen bleibt ohne Listen (sonst dürften plötzlich alle anderen)
neu listen; rm "$T/etc/at.deny"; printf 'lehrer\n%s\n' "$ME" >"$T/etc/cron.allow"; ok reset
[[ ! -e $T/etc/at.deny && $(cat "$T/etc/cron.allow") == lehrer && $(cat "$T/etc/cron.deny") == gast ]] || fail 'Erlaubnisliste'
neu ohnelisten; rm "$T/etc/cron.deny"; ok reset
[[ $(cat "$T/etc/cron.deny") == "$ME" && $(modus "$T/etc/cron.deny") == 0o644 ]] || fail 'cron.deny anlegen'
[[ -z $(ordner) ]] || fail 'leere Sicherung angelegt'

# Angemeldeter Schüler: nichts wird angefasst
neu sitzung; schuelerdaten; echo "7 $MYUID $ME seat0 tty7" >"$T/sessions"; echo active >"$T/state"; echo user >"$T/class"
nein reset; unveraendert
[[ -e $T/var/spool/cron/crontabs/$ME && $(cat "$T/etc/cron.deny") == gast ]] || fail 'Änderung trotz Anmeldung'
! grep -q -e pkill -e 'systemctl stop' "$T/log" || fail 'Prozesse trotz Anmeldung beendet'
# Beendete Sitzung oder Verwaltungssitzung von linger blockiert nicht
echo closing >"$T/state"; ok reset
neu linger; schuelerdaten; echo "c1 $MYUID $ME" >"$T/sessions"; echo active >"$T/state"; echo manager >"$T/class"; ok reset
# Beim Booten (logind noch nicht aktiv) keine Sitzungsabfrage
neu boot; schuelerdaten; touch "$T/etc/schulprofil-aktiv" "$T/ohne-logind"; echo 'exit 1' >>"$T/bin/loginctl"; ok boot
[[ -f $T/home/schueler/muster.txt ]] || fail 'Boot-Reset'

# Restprozesse: TERM, dann KILL
neu prozesse; schuelerdaten; touch "$T/busy"; ok reset
[[ $(grep pkill "$T/log" | tr '\n' ' ') == 'pkill -TERM pkill -TERM pkill -KILL pkill -KILL ' ]] || fail 'Reihenfolge TERM/KILL'
neu unsterblich; schuelerdaten; touch "$T/busy" "$T/unsterblich"; nein reset; unveraendert
neu pgrepfehler; schuelerdaten; printf '#!/bin/bash\nexit 3\n' >"$T/bin/pgrep"; nein reset; unveraendert
neu mount; schuelerdaten; echo "$T/home/schueler/netz" >"$T/mounts"; nein reset; unveraendert

# Sichern fehlgeschlagen: nichts löschen
neu voll; schuelerdaten; rmdir "$T/var/lib/schulprofil/abgaben"; touch "$T/var/lib/schulprofil/abgaben"; nein reset; unveraendert
grep -q 'nichts gelöscht' "$T/out" || fail 'Meldung bei Sicherungsfehler'
neu umbenennen; schuelerdaten; printf '#!/bin/bash\nexit 1\n' >"$T/bin/python3"; chmod +x "$T/bin/python3"; nein reset; unveraendert

# Mengengrenze der Sicherung: flache und kleine Dateien zuerst, Rest gemeldet
neu grenze; sed -i.bak 's/^max_sicherung=.*/max_sicherung=10/' "$T/schulprofil"
mkdir -p "$T/home/schueler/Abgabe/unter"; printf 'abc' >"$T/home/schueler/Abgabe/klein"
printf '%0100d' 0 >"$T/home/schueler/Abgabe/riesig"; printf 'xy' >"$T/home/schueler/Abgabe/unter/tief"; ok reset
b=$(ordner); [[ -f $b/home/klein && -f $b/home/unter/tief && ! -e $b/home/riesig ]] || fail 'Grenze je Sicherung'
grep -q '1 Dateien wurden nicht gesichert' "$T/out" || fail 'Meldung zur Grenze'
# Gesamtgrenze: ältere weichen, die neue bleibt
neu gesamt; sed -i.bak 's/^max_gesamt_kb=.*/max_gesamt_kb=1/' "$T/schulprofil"
mkdir -p "$T/var/lib/schulprofil/abgaben/20261201T000000Z-aaaaaa/home" "$T/home/schueler/Abgabe"
head -c 8192 /dev/zero >"$T/var/lib/schulprofil/abgaben/20261201T000000Z-aaaaaa/home/x"; echo neu >"$T/home/schueler/Abgabe/a"; ok reset
[[ $(ordner | wc -l | tr -d ' ') == 1 && -f $(ordner)/home/a ]] || fail 'Gesamtgrenze'
neu mountpunkt; schuelerdaten; echo "$T/home/schueler" >"$T/mounts"; nein reset; unveraendert

# Ohne Dateitransfer
neu ohnetransfer; rm -r "$T/srv/schullinux-transfer"; mkdir "$T/home/schueler/Abgabe"; echo x >"$T/home/schueler/Abgabe/a"; ok reset
[[ -f $(ordner)/home/a ]] || fail 'Sicherung ohne Transfer'

# Links werden nie verfolgt
neu link; mkdir "$T/geheim"; echo geheim >"$T/geheim/s"; ln -s "$T/geheim" "$T/home/schueler/Abgabe"; ok reset
[[ -f $T/geheim/s && -z $(ordner) && ! -L $T/home/schueler/Abgabe ]] || fail 'Link als Abgabeordner'
neu linkdrin; mkdir -p "$T/geheim" "$T/home/schueler/Abgabe"; echo geheim >"$T/geheim/s"
ln -s "$T/geheim" "$T/home/schueler/Abgabe/ordner"; ln -s "$T/geheim/s" "$T/srv/schullinux-transfer/abgabe/datei"; ok reset
[[ $(cat "$T/geheim/s") == geheim && -L $(ordner)/home/ordner && -L $(ordner)/austausch/datei ]] || fail 'Links in der Abgabe'

# Arbeitsdateien und Manifest: gesichert bzw. entfernt, nie still gelöscht
neu arbeit; schuelerdaten; h=$T/home/schueler; mkdir -p "$h/Arbeitsdateien/Teil" "$T/var/lib/schullinux-transfer"
echo mein >"$h/Arbeitsdateien/Teil/a.txt"; echo '{"version":1}' >"$T/srv/schullinux-transfer/abgabe/.manifest.json"
echo '{}' >"$T/srv/schullinux-transfer/abgabe/.manifest-tmp"; echo '{}' >"$T/var/lib/schullinux-transfer/state.json"
ok reset; b=$(ordner)
[[ $(cat "$b/arbeit/Teil/a.txt") == mein && $(cat "$b/home/Lösung (1).txt") == eins && $(cat "$b/austausch/c.txt") == eingesammelt ]] || fail 'Arbeitsdateien nicht gesichert'
[[ -z $(find "$b" -name '.manifest*') ]] || fail 'Manifest in der Sicherung'
[[ -z $(ls -A "$T/srv/schullinux-transfer/abgabe") && ! -e $T/var/lib/schullinux-transfer/state.json ]] || fail 'Manifest/Zustand nicht entfernt'
[[ -d $h/Arbeitsdateien && -z $(ls -A "$h/Arbeitsdateien") && -d $h/Unterricht && -d $h/Abgabe ]] || fail 'Ordner nach dem Reset'
grep -q 'Abgaben gesichert: .* (4 Dateien)' "$T/out" || fail 'Zahl mit Arbeitsdateien'
neu nurmanifest; echo '{}' >"$T/srv/schullinux-transfer/abgabe/.manifest.json"; ok reset
[[ -z $(ordner) && ! -e $T/srv/schullinux-transfer/abgabe/.manifest.json ]] || fail 'Manifest allein löst eine Sicherung aus'
neu leerarbeit; mkdir "$T/home/schueler/Arbeitsdateien"; ok reset; [[ -z $(ordner) ]] || fail 'leere Arbeitsdateien gesichert'
neu arbeitlink; mkdir "$T/geheim"; echo geheim >"$T/geheim/s"; ln -s "$T/geheim" "$T/home/schueler/Arbeitsdateien"; ok reset
[[ -f $T/geheim/s && -z $(ordner) && ! -L $T/home/schueler/Arbeitsdateien ]] || fail 'Link als Arbeitsdateien'
neu arbeitdrin; mkdir -p "$T/geheim" "$T/home/schueler/Arbeitsdateien"; echo geheim >"$T/geheim/s"; ln -s "$T/geheim/s" "$T/home/schueler/Arbeitsdateien/l"; ok reset
[[ $(cat "$T/geheim/s") == geheim && -L $(ordner)/arbeit/l ]] || fail 'Link in Arbeitsdateien'
# Arbeitsdateien verdrängen bei Platzmangel nie Abgaben
neu arbeitgrenze; sed -i.bak 's/^max_sicherung=.*/max_sicherung=4/' "$T/schulprofil"
mkdir -p "$T/home/schueler/Abgabe" "$T/home/schueler/Arbeitsdateien"; printf 'abc' >"$T/home/schueler/Abgabe/klein"; printf 'xy' >"$T/home/schueler/Arbeitsdateien/w"; ok reset
b=$(ordner); [[ -f $b/home/klein && ! -e $b/arbeit/w ]] || fail 'Abgabe verdrängt'
grep -q '1 Dateien wurden nicht gesichert' "$T/out" || fail 'Meldung Arbeitsdateien verworfen'
# Das Muster enthält keine Arbeitsdateien
grep -q -- "--exclude='/Arbeitsdateien/'" "$repo/deployment/client/profilctl" || fail 'Muster schließt Arbeitsdateien nicht aus'

# Aufbewahrung
alt() { # name zeitpunkt...
 local d=$T/var/lib/schulprofil/abgaben/$1; shift
 mkdir -p "$d/home"; echo x >"$d/home/geheimer-name"; printf '%s\n' "$@" >"$d/gesehen"
}
da() { [[ -d $T/var/lib/schulprofil/abgaben/$1 ]]; }
A=20261201T000000Z-aaaaaa; B=20261201T000000Z-bbbbbb; C=20261201T000000Z-cccccc; D=20261201T000000Z-dddddd
neu frist; J=$((JETZT+40*TAG)); echo $J >"$T/now"
alt $A $((J-20*TAG)) $((J-19*TAG))      # alt, an drei Tagen gesehen
alt $B $((J-13*TAG)) $((J-12*TAG))      # noch keine 14 Tage
alt $C 946684800                        # mit falsch gestellter (früher) Uhr angelegt
alt $D $((J-20*TAG))                    # Uhr springt nach vorn: erst zwei Tage gesehen
mkdir "$T/var/lib/schulprofil/abgaben/eigener-ordner"
ok reset
! da $A || fail 'alte Sicherung nicht gelöscht'
da $B && da $C && da $D && da eigener-ordner || fail 'zu früh gelöscht'
grep -q "gelöscht: $A (1 Dateien)" "$T/out" && ! grep -q geheimer-name "$T/out" || fail 'Protokoll der Löschung'
echo $((J+TAG)) >"$T/now"; ok reset
da $C || fail 'früh angelegte Sicherung nach einem Tag gelöscht'
! da $D || fail 'am dritten Tag nicht gelöscht'
# Mehrere Resets am selben Tag zählen einmal
neu selbertag; alt $A $((JETZT-30*TAG)); ok reset; ok reset; ok reset; da $A || fail 'Tage mehrfach gezählt'
# Uhr steht vor der Mindestzeit: nichts löschen
neu fruehe_uhr; echo 946684800 >"$T/now"; alt $A 1 100000 200000; ok reset; da $A || fail 'Löschen trotz falscher Uhr'

# Sichern des Musters: Sperre zuerst, laufende Prozesse verweigern
neu muster; touch "$T/busy"; nein sichern
[[ $(head -1 "$T/log") == flock && -e $T/opt/schule/profil-bereit ]] || fail 'sichern bei laufenden Prozessen'
! grep -q pkill "$T/log" || fail 'sichern beendet Prozesse'

# Zurückholen
neu holen; alt $A $JETZT
for n in '' '..' '../etc' "$A/.." "$B" 'x'; do nein zurueckholen "$n"; done
nein zurueckholen "$A"; grep -q 'nicht installiert' "$T/out" || fail 'ohne Transfer'
printf '#!/bin/bash\necho alt\n' >"$T/libexec/schullinux-transfer-sync"; chmod +x "$T/libexec/schullinux-transfer-sync"
nein zurueckholen "$A"; grep -q 'Transfer-Installer' "$T/out" || fail 'alter Abgleich'
printf '#!/bin/bash\n# --zurueckholen\necho "$@"\n' >"$T/libexec/schullinux-transfer-sync"
ok zurueckholen "$A"; [[ $(cat "$T/out") == "--zurueckholen $A" ]] || fail 'Aufruf'

# Reihenfolge beim Booten und Voraussetzung im Installer
unit=$repo/deployment/client/schulprofil.service
grep -q '^TimeoutStartSec=15min$' "$unit" || fail 'Zeitlimit'
for s in lightdm cron atd systemd-logind systemd-user-sessions; do grep -q "^Before=.*$s.service" "$unit" || fail "Before=$s"; done
grep -q "grep -q 'zurueckholen' /usr/local/sbin/schulprofil" "$repo/client/install-transfer-client.sh" || fail 'Installer prüft Profilwerkzeug nicht'
grep -q "grep -q 'Arbeitsdateien' /usr/local/sbin/schulprofil" "$repo/client/install-transfer-client.sh" || fail 'Installer verlangt Profilwerkzeug mit Arbeitsdateien nicht'
echo 'Profilreset-Tests erfolgreich.'
