#!/bin/bash
# SchulLinux 0.15.0: Update des TESTSERVERS (nicht für Produktion).
# Als root auf dem Server ausführen:  sudo bash deployment/server/update-0.15.0.sh [--check]
# --check führt nur die Vorprüfung aus und ändert nichts.
# Das Skript nutzt ausschließlich den vorhandenen Launcher "schullinux-update" (Sicherung und automatischer Rückfall
# bei Fehlern sind dort enthalten) und legt vorher eine zusätzliche SQLite-Sicherung an.
set -u
VERSION_NEU=0.15.0
TAG=v$VERSION_NEU
DATA=${SCHULLINUX_DATA_DIR:-/var/lib/schullinux}
DB=$DATA/db.sqlite
SICHERUNG=/root/vor-$VERSION_NEU-$(date +%Y%m%d-%H%M%S).sqlite
HEALTH=https://127.0.0.1:8443/api/health
FEHLER=0
ok(){ echo "OK    $*"; }
warn(){ echo "WARN  $*"; }
fail(){ echo "FEHLER $*" >&2; FEHLER=1; }
health(){ curl -sk --max-time 10 "$HEALTH" 2>/dev/null; }

[[ $EUID -eq 0 ]] || { echo "Bitte als root ausführen (sudo)." >&2; exit 2; }
NUR_PRUEFEN=0; [[ ${1:-} == --check ]] && NUR_PRUEFEN=1

echo "== Vorprüfung =="
command -v schullinux-update >/dev/null && ok "Launcher schullinux-update vorhanden" || fail "schullinux-update nicht gefunden"
command -v sqlite3 >/dev/null && ok "sqlite3 vorhanden" || fail "sqlite3 fehlt (apt-get install sqlite3)"
command -v curl >/dev/null || fail "curl fehlt"
[[ -f $DB ]] && ok "Datenbank $DB" || fail "Datenbank $DB nicht gefunden"
for d in schullinux nginx; do systemctl is-active --quiet $d && ok "Dienst $d aktiv" || warn "Dienst $d nicht aktiv"; done
ALT=$(health | sed -n 's/.*"version" *: *"\([^"]*\)".*/\1/p')
echo "Aktuelle Version: ${ALT:-unbekannt}"
[[ $ALT == $VERSION_NEU ]] && warn "Version $VERSION_NEU läuft bereits"
FREI=$(df -Pk "$DATA" | awk 'NR==2{print int($4/1024)}'); GROESSE=$(du -sk "$DATA" | awk '{print int($1/1024)}')
echo "Datenverzeichnis: ${GROESSE} MB, frei: ${FREI} MB"
(( FREI > GROESSE * 3 + 200 )) && ok "Platz für Sicherungen ausreichend" || fail "zu wenig freier Platz für Sicherung und Update"
echo "Offene Aufträge (pending/delivered/running):"
sqlite3 "$DB" "SELECT status,COUNT(*) FROM agent_jobs WHERE status IN ('pending','delivered','running') GROUP BY status;" 2>/dev/null || warn "Auftragstabelle nicht lesbar"
echo "schullinux-update --check:"; schullinux-update --check 2>&1 | sed 's/^/  /'
(( FEHLER )) && { echo "Vorprüfung nicht bestanden, nichts geändert." >&2; exit 1; }
(( NUR_PRUEFEN )) && { echo "Vorprüfung bestanden (--check): nichts geändert."; exit 0; }

echo
echo "Es wird auf $TAG aktualisiert. Die Clients bleiben unverändert (Agent 0.7.2, Paket 0.14.2)."
echo "Laufende Unterrichtsaktionen und Prüfungen vorher beenden. Der Dienst ist kurz nicht erreichbar."
read -r -p "Zum Fortfahren exakt eingeben: aktualisieren $VERSION_NEU : " antwort
[[ $antwort == "aktualisieren $VERSION_NEU" ]] || { echo "Abgebrochen, nichts geändert."; exit 1; }

echo "== Sicherung =="
sqlite3 "$DB" ".backup '$SICHERUNG'" && chmod 600 "$SICHERUNG" && ok "SQLite-Sicherung: $SICHERUNG" || { fail "Sicherung fehlgeschlagen, Abbruch"; exit 1; }
[[ $(sqlite3 "$SICHERUNG" "PRAGMA integrity_check;") == ok ]] && ok "Sicherung geprüft" || { fail "Sicherung beschädigt, Abbruch"; exit 1; }

echo "== Update =="
if ! schullinux-update "$TAG"; then
  echo "Update fehlgeschlagen. update.sh hat den vorherigen Stand wiederhergestellt (siehe Meldung oben)." >&2
  echo "Zusätzliche Sicherung: $SICHERUNG  (Rückkehr: docs/PERFORMANCE_OPTIMIZATION.md, Abschnitt 4)" >&2
  health | sed 's/^/  health: /'; exit 1
fi

echo "== Nachprüfung =="
sleep 5
NEU=$(health | sed -n 's/.*"version" *: *"\([^"]*\)".*/\1/p')
[[ $NEU == $VERSION_NEU ]] && ok "/api/health meldet $NEU" || fail "/api/health meldet '${NEU:-nichts}', erwartet $VERSION_NEU"
for d in schullinux nginx; do systemctl is-active --quiet $d && ok "Dienst $d aktiv" || fail "Dienst $d nicht aktiv"; done
[[ $(sqlite3 "$DB" "PRAGMA journal_mode;") == wal ]] && ok "SQLite im WAL-Modus" || warn "WAL-Modus nicht aktiv"
[[ $(sqlite3 "$DB" "PRAGMA integrity_check;") == ok ]] && ok "Datenbankprüfung ok" || fail "Datenbankprüfung meldet Fehler"
echo "Geräte/Benutzer in der Datenbank: $(sqlite3 "$DB" "SELECT (SELECT COUNT(*) FROM devices)||' Geräte, '||(SELECT COUNT(*) FROM users)||' Benutzer';")"
journalctl -u schullinux --since "-2min" -p err --no-pager -q 2>/dev/null | tail -5 | sed 's/^/  Protokoll: /'
(( FEHLER )) && { echo "Nachprüfung mit Fehlern. Sicherung: $SICHERUNG" >&2; exit 1; }
cat <<EOT

Update auf $VERSION_NEU abgeschlossen. Als Nächstes (von Hand):
  1. Dashboard prüfen: Anmeldung, Geräteliste, Clients online, Nachricht an einen Testclient.
  2. Als Administrator "Systemzustand" am Desktop und am iPad öffnen.
  3. docs/PRAXISABNAHME_0.15.0.md abarbeiten und Ergebnisse eintragen.
  Asynchroner Agentenserver bleibt aus (engine: threads); Umschalten erst bei Szenario 10.
  Sicherung vor dem Update: $SICHERUNG
EOT
