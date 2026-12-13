#!/bin/bash
set -Eeuo pipefail
[[ $(id -un) == schueler && -n ${DISPLAY:-} ]]
setprop(){ xfconf-query -c "$1" -p "$2" -s "$4" 2>/dev/null || xfconf-query -c "$1" -p "$2" -n -t "$3" -s "$4"; }
setprop xsettings /Net/ThemeName string Arc
setprop xsettings /Net/IconThemeName string Papirus
setprop xsettings /Gtk/FontName string 'Liberation Sans 10'
setprop xfwm4 /general/theme string Arc
setprop xfwm4 /general/use_compositing bool false
setprop xfce4-keyboard-shortcuts '/commands/custom/<Super>e' string thunar
setprop xfce4-keyboard-shortcuts '/commands/custom/<Super>r' string xfce4-appfinder
