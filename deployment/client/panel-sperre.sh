#!/bin/bash
set -Eeuo pipefail
[[ $EUID == 0 ]]
p=/etc/xdg/xfce4/kiosk/kioskrc
install -d "$(dirname "$p")"
[[ ! -e $p ]] || { echo 'Bestehende kioskrc manuell prüfen'; exit 1; }
printf '[xfce4-panel]\nCustomizePanel=NONE\n' > "$p"
