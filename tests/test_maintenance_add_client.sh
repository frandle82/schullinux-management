#!/bin/bash
# Prueft deployment/server/maintenance-add-client.sh ohne echte Clients: ssh und ssh-keyscan sind Attrappen.
set -Eeuo pipefail
root=$(mktemp -d); trap 'rm -rf "$root"' EXIT
script="$PWD/deployment/server/maintenance-add-client.sh"
mkdir -p "$root/bin" "$root/ssh" "$root/client"
ssh-keygen -q -t ed25519 -N '' -f "$root/hostkey"; ssh-keygen -q -t ed25519 -N '' -f "$root/otherkey"
good="10.9.9.9 $(cut -d' ' -f1,2 "$root/hostkey.pub")"; other="10.9.9.9 $(cut -d' ' -f1,2 "$root/otherkey.pub")"
cat >"$root/bin/ssh-keyscan" <<STUB
#!/bin/bash
echo "# 10.9.9.9:22 SSH-2.0-Attrappe"; cat "$root/scan-line"
STUB
cat >"$root/bin/ssh" <<STUB
#!/bin/bash
echo "ssh \$*" >>"$root/calls.log"
case "\$*" in
 *"mktemp -d"*) echo /tmp/tmp.ABC123 ;;
 *" status"*) echo '{"ok": true, "hostname": "attrappe"}' ;;
esac
STUB
cat >"$root/bin/scp" <<STUB
#!/bin/bash
echo "scp \$*" >>"$root/calls.log"
STUB
chmod +x "$root/bin/ssh-keyscan" "$root/bin/ssh" "$root/bin/scp"
: >"$root/ssh/id_maint_ed25519"; : >"$root/ssh/id_maint_ed25519.pub"; : >"$root/ssh/known_hosts"
run() { SCHULLINUX_TEST_MODE=1 SCHULLINUX_SSH_DIR="$root/ssh" SCHULLINUX_CLIENT_DIR="$root/client" PATH="$root/bin:$PATH" bash "$script" "$@"; }
fp=$(ssh-keygen -lf "$root/hostkey.pub" | grep -o 'SHA256:[A-Za-z0-9+/]\{43\}')
echo "$good" >"$root/scan-line"

# 1. falscher Fingerabdruck: Fehler, nichts eingetragen
if echo 'SHA256:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA' | run --nur-vertrauen 10.9.9.9 >/dev/null 2>&1; then echo 'FEHLER: falscher Fingerabdruck wurde akzeptiert'; exit 1; fi
[[ ! -s "$root/ssh/known_hosts" ]]
# 2. leere Eingabe: Fehler
if echo '' | run --nur-vertrauen 10.9.9.9 >/dev/null 2>&1; then echo 'FEHLER: leere Eingabe akzeptiert'; exit 1; fi
[[ ! -s "$root/ssh/known_hosts" ]]
# 3. richtiger Fingerabdruck (auch als komplette ssh-keygen-Zeile): eingetragen, Kanal getestet
out=$(echo "256 $fp 10.9.9.9 (ED25519)" | run --nur-vertrauen 10.9.9.9 2>&1)
grep -q 'Wartungskanal OK' <<<"$out"; grep -q 'attrappe' <<<"$out"
[[ $(grep -c . "$root/ssh/known_hosts") == 1 ]]; grep -qxF "$good" "$root/ssh/known_hosts"
# 4. zweiter Lauf: kein Duplikat
echo "$fp" | run --nur-vertrauen 10.9.9.9 >/dev/null 2>&1
[[ $(grep -c . "$root/ssh/known_hosts") == 1 ]]
# 5. abweichender Schluessel fuer bekannten Host: nichts ueberschrieben
echo "$other" >"$root/scan-line"; ofp=$(ssh-keygen -lf "$root/otherkey.pub" | grep -o 'SHA256:[A-Za-z0-9+/]\{43\}')
if echo "$ofp" | run --nur-vertrauen 10.9.9.9 >/dev/null 2>&1; then echo 'FEHLER: abweichender Eintrag ueberschrieben'; exit 1; fi
grep -qxF "$good" "$root/ssh/known_hosts"; ! grep -qF "$(cut -d' ' -f3 "$root/otherkey.pub")" "$root/ssh/known_hosts"
# 6. ungueltiger Hostname und fehlende Argumente
if run --nur-vertrauen '$(touch x)' >/dev/null 2>&1; then echo 'FEHLER: ungueltiger Hostname akzeptiert'; exit 1; fi
if run >/dev/null 2>&1; then echo 'FEHLER: ohne Host kein Fehler'; exit 1; fi
# 7. Installation: Hostschluessel als Vertrauensanker, Skripte kopiert, Installer per sudo gestartet, Aufraeumen
: >"$root/ssh/known_hosts"; echo "$good" >"$root/scan-line"; : >"$root/calls.log"
for f in install-maintenance-client.sh schullinux-maint schullinux-maint-gate schullinux-internet; do echo x >"$root/client/$f"; done
printf '%s\nj\n' "$fp" | run -u testadmin 10.9.9.9 >"$root/out" 2>&1 || { cat "$root/out"; exit 1; }
grep -q 'Wartungskanal OK' "$root/out"
grep -q "sudo bash '/tmp/tmp.ABC123/install-maintenance-client.sh' '/tmp/tmp.ABC123/id_maint_ed25519.pub'" "$root/calls.log"
grep -q 'rm -rf' "$root/calls.log"; grep -q 'StrictHostKeyChecking=yes' "$root/calls.log"; grep -q 'testadmin@10.9.9.9' "$root/calls.log"
! grep -q 'StrictHostKeyChecking=no' "$root/calls.log"
# 8. Schueler angemeldet (Antwort n): nichts installiert
: >"$root/ssh/known_hosts"; : >"$root/calls.log"
if printf '%s\nn\n' "$fp" | run 10.9.9.9 >/dev/null 2>&1; then echo 'FEHLER: Installation trotz Antwort n'; exit 1; fi
! grep -q 'sudo bash' "$root/calls.log"
# 9. Schulnetz wird an den Installer durchgereicht, Unsinn abgelehnt
: >"$root/ssh/known_hosts"; : >"$root/calls.log"
printf '%s\nj\n' "$fp" | run -n 10.9.9.0/24 -n schule.lan 10.9.9.9 >/dev/null 2>&1
grep -q "id_maint_ed25519.pub' 10.9.9.0/24 schule.lan" "$root/calls.log"
if run -n '1.2.3.4/8;id' 10.9.9.9 >/dev/null 2>&1; then echo 'FEHLER: ungueltiges Netz akzeptiert'; exit 1; fi
echo 'maintenance-add-client OK'
