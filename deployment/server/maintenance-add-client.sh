#!/bin/bash
# Richtet den Wartungskanal auf weiteren Clients ein. Aufruf auf dem Server als root:
#   sudo bash maintenance-add-client.sh [-u ADMIN] [--nur-vertrauen] [-n SCHULNETZ]... [-f DATEI] HOST...
# Je Client: 1. Hostschluessel pruefen (Fingerabdruck von der Client-Konsole eintippen),
# 2. in known_hosts eintragen, 3. Wartungskanal per Administrator-SSH installieren, 4. Kanal testen.
# Der Hostschluessel wird nie ungeprueft uebernommen und ein bestehender abweichender Eintrag nie ueberschrieben.
set -Eeuo pipefail
SSH_DIR=${SCHULLINUX_SSH_DIR:-/var/lib/schullinux/ssh}
CLIENT_DIR=${SCHULLINUX_CLIENT_DIR:-/opt/schullinux/client}
TEST_MODE=${SCHULLINUX_TEST_MODE:-0}
KEY="$SSH_DIR/id_maint_ed25519"; KNOWN="$SSH_DIR/known_hosts"
ADMIN=schuladmin; ONLY_TRUST=0; LIST=; NET=; HOSTS=()

usage() {
 cat >&2 <<'EOF'
Verwendung: sudo bash maintenance-add-client.sh [-u ADMIN] [--nur-vertrauen] [-f DATEI] HOST...
  -u ADMIN          Administratorkonto auf den Clients (Standard: schuladmin)
  --nur-vertrauen   nur Hostschluessel eintragen und Kanal testen, nichts auf dem Client installieren
  -n SCHULNETZ      Internetsperre einrichten, z. B. 10.1.1.0/24; mehrfach fuer weitere
                    Netze oder interne Namensendungen (schule.lan)
  -f DATEI          Hosts aus Datei lesen (eine Adresse je Zeile, # beginnt einen Kommentar)
Der Fingerabdruck wird an der Konsole des Clients abgelesen:
  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
EOF
 exit 2
}
fail() { echo "FEHLER: $*" >&2; return 1; }
as_service() { if [[ $TEST_MODE == 1 ]]; then "$@"; else runuser -u schullinux -- "$@"; fi; }
fingerprint() { ssh-keygen -lf "$1" 2>/dev/null | grep -o 'SHA256:[A-Za-z0-9+/]\{43\}' | head -n1 || true; }

while (($#)); do
 case $1 in
  -u) [[ $# -ge 2 ]] || usage; ADMIN=$2; shift 2 ;;
  -n) [[ $# -ge 2 && $2 =~ ^([0-9a-fA-F.:]+/[0-9]{1,3}|[a-z0-9][a-z0-9.-]*)$ ]] || usage; NET+=" $2"; shift 2 ;;
  -f) [[ $# -ge 2 ]] || usage; LIST=$2; shift 2 ;;
  --nur-vertrauen) ONLY_TRUST=1; shift ;;
  -h|--help) usage ;;
  -*) usage ;;
  *) HOSTS+=("$1"); shift ;;
 esac
done
if [[ -n $LIST ]]; then
 [[ -r $LIST ]] || { echo "Datei nicht lesbar: $LIST" >&2; exit 2; }
 while IFS= read -r line; do line=${line%%#*}; line=${line//[[:space:]]/}; [[ -z $line ]] || HOSTS+=("$line"); done <"$LIST"
fi
((${#HOSTS[@]})) || usage
[[ $EUID == 0 || $TEST_MODE == 1 ]] || { echo 'Als root ausfuehren' >&2; exit 1; }
[[ $ADMIN =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || { echo 'Ungueltiger Administratorname' >&2; exit 2; }
[[ -f $KEY && -f $KEY.pub ]] || { echo "Schluessel fehlt: zuerst maintenance-key.sh ausfuehren ($KEY)" >&2; exit 1; }
[[ -f $KNOWN ]] || { echo "known_hosts fehlt: zuerst maintenance-key.sh ausfuehren ($KNOWN)" >&2; exit 1; }
for h in "${HOSTS[@]}"; do [[ $h =~ ^[A-Za-z0-9]([A-Za-z0-9._-]{0,251}[A-Za-z0-9])?$ ]] || { echo "Ungueltiger Hostname: $h" >&2; exit 2; }; done

work=$(mktemp -d); trap 'rm -rf "$work"' EXIT

# Prueft den Hostschluessel gegen den eingegebenen Fingerabdruck, legt ihn in "$work/hk-HOST" ab und traegt ihn in known_hosts ein.
trust_host() {
 local host=$1 scan="$work/hk-$1" typed expected actual line
 ssh-keyscan -T 10 -t ed25519 "$host" 2>/dev/null | grep -v '^#' >"$scan" || true
 [[ -s $scan ]] || { fail "$host: kein Hostschluessel abrufbar (SSH-Server erreichbar?)"; return 1; }
 [[ $(grep -c . "$scan") == 1 ]] || { fail "$host: unerwartete Antwort von ssh-keyscan"; return 1; }
 echo
 echo "== $host =="
 echo "Fingerabdruck an der Konsole des Clients ablesen und hier eingeben:"
 echo "  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub"
 read -r -p "Fingerabdruck von $host: " typed || { fail "$host: keine Eingabe"; return 1; }
 expected=$(grep -o 'SHA256:[A-Za-z0-9+/]\{43\}' <<<"$typed" | head -n1 || true)
 [[ -n $expected ]] || { fail "$host: keine gueltige Eingabe (erwartet SHA256:...)"; return 1; }
 actual=$(fingerprint "$scan")
 [[ -n $actual && $expected == "$actual" ]] || { fail "$host: Fingerabdruck STIMMT NICHT. Nichts eingetragen. Verbindung nicht vertrauenswuerdig, Netzwerk und Client pruefen."; return 1; }
 line=$(cat "$scan")
 if grep -qxF -- "$line" "$KNOWN"; then
  echo "$host: Hostschluessel bereits eingetragen."
 elif ssh-keygen -F "$host" -f "$KNOWN" >/dev/null 2>&1; then
  fail "$host: In known_hosts steht bereits ein abweichender Schluessel. Nicht ueberschrieben. Bei neu installiertem Client: ssh-keygen -R $host -f $KNOWN, dann erneut ausfuehren."
  return 1
 else
  printf '%s\n' "$line" | as_service tee -a "$KNOWN" >/dev/null || { fail "$host: known_hosts nicht beschreibbar"; return 1; }
  echo "$host: Hostschluessel geprueft und eingetragen."
 fi
}

# Installiert den Wartungskanal per Administrator-SSH. Vertrauensanker ist der soeben gepruefte Hostschluessel.
install_on_client() {
 local host=$1 scan="$work/hk-$1" stage="$work/stage-$1" f ans rd rc=0 ctl="$work/c-$1"
 local opts=(-o UserKnownHostsFile="$scan" -o StrictHostKeyChecking=yes -o HostKeyAlgorithms=ssh-ed25519 -o ConnectTimeout=10 -o ControlPath="$ctl")
 for f in install-maintenance-client.sh schullinux-maint schullinux-maint-gate schullinux-internet; do
  [[ -f $CLIENT_DIR/$f ]] || { fail "Fehlt: $CLIENT_DIR/$f"; return 1; }
 done
 read -r -p "Ist auf $host kein Schueler angemeldet? [j/N] " ans || ans=
 [[ $ans == j || $ans == J ]] || { fail "$host: Installation uebersprungen"; return 1; }
 mkdir -m 700 "$stage" || return 1
 for f in install-maintenance-client.sh schullinux-maint schullinux-maint-gate schullinux-internet; do cp "$CLIENT_DIR/$f" "$stage/$f" || return 1; done
 cp "$KEY.pub" "$stage/id_maint_ed25519.pub" || return 1
 echo "$host: Anmeldung als $ADMIN (Passwort wird einmal abgefragt) ..."
 ssh "${opts[@]}" -o ControlMaster=yes -o ControlPersist=300 -N -f "$ADMIN@$host" || { fail "$host: Administrator-Anmeldung fehlgeschlagen"; return 1; }
 rd=$(ssh "${opts[@]}" "$ADMIN@$host" 'mktemp -d') || rc=1
 [[ $rd =~ ^/[A-Za-z0-9._/-]+$ ]] || rc=1
 if ((rc == 0)); then
  scp -q "${opts[@]}" "$stage"/* "$ADMIN@$host:$rd/" || rc=1
 fi
 if ((rc == 0)); then
  ssh -t "${opts[@]}" "$ADMIN@$host" "sudo bash '$rd/install-maintenance-client.sh' '$rd/id_maint_ed25519.pub'$NET" || rc=1
 fi
 [[ $rd =~ ^/[A-Za-z0-9._/-]+$ ]] && ssh "${opts[@]}" "$ADMIN@$host" "rm -rf '$rd'" || true
 ssh "${opts[@]}" -O exit "$ADMIN@$host" 2>/dev/null || true
 ((rc == 0)) || { fail "$host: Installation auf dem Client fehlgeschlagen"; return 1; }
}

test_channel() {
 local host=$1 out
 out=$(as_service ssh -i "$KEY" -o UserKnownHostsFile="$KNOWN" -o StrictHostKeyChecking=yes -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=10 -o LogLevel=ERROR "slmc-maint@$host" status 2>/dev/null </dev/null) || true
 if grep -q '"ok": *true' <<<"$out"; then
  echo "$host: Wartungskanal OK ($(grep -o '"hostname": *"[^"]*"' <<<"$out" | head -n1))"
 else
  fail "$host: Wartungskanal antwortet nicht mit ok (siehe deployment/README.md, Zentrale Wartung)"; return 1
 fi
}

ok=(); bad=()
for h in "${HOSTS[@]}"; do
 if trust_host "$h" && { ((ONLY_TRUST)) || install_on_client "$h"; } && test_channel "$h"; then ok+=("$h"); else bad+=("$h"); fi
done
echo
echo "Fertig: ${#ok[@]} eingerichtet, ${#bad[@]} mit Fehler."
((${#bad[@]} == 0)) || { echo "Fehlgeschlagen: ${bad[*]}" >&2; exit 1; }
