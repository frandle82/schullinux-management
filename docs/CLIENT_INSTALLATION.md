# Erstinstallation eines Xubuntu-Clients (ab 0.14.0)

Der Standardweg braucht kein Terminal und keine Anleitung außerhalb des Dashboards. Vertrauensmodell und Hintergründe: [ONBOARDING.md](ONBOARDING.md). Jeder Befehl sagt, wo er läuft.

## Standardweg
1. **Dashboard (Browser, Administrator):** Geräteeinrichtung → **Neues Gerät einrichten**: Voraussetzungen und Gerät festlegen, dann in Schritt 3 **Code erzeugen**. Der Code gilt 15 Minuten und nur einmal.
2. **Am neuen Computer (Browser):** die angezeigte Adresse `https://SERVER:8443/setup` öffnen, den Code eingeben, **Setup-Paket laden**, die Datei doppelklicken und installieren. Der Computer richtet sich selbst ein. Zum Vertrauensmodell (Zertifikatswarnung) siehe [ONBOARDING.md](ONBOARDING.md).
3. **Dashboard:** Schritt 3 zeigt den Fortschritt, Schritt 4 die Funktionsprüfung. Der Schüler meldet sich einmal an; erst dann startet der Sitzungsdienst.

## Schulkonfiguration (Methode B, ohne Browserwarnung und für Images)
Dashboard → Geräteeinrichtung → Installationspakete → **Schulkonfiguration herunterladen** (`schulkonfiguration.json`) und auf einem Datenträger zum Computer bringen. Im Programm „SchulLinux Einrichtung“ die Datei auswählen. Alternativ im Terminal:

| Ausführungsort | Benutzer | Berechtigung | Befehl |
| --- | --- | --- | --- |
| Xubuntu-Schülercomputer | Administrator des Computers | sudo | `sudo schullinux-client-setup --config /pfad/zu/schulkonfiguration.json` |

## Terminal-Alternative zur Installation
| Ausführungsort | Benutzer | Berechtigung | Befehl |
| --- | --- | --- | --- |
| Xubuntu-Schülercomputer | Administrator des Computers | sudo | `cd "$(xdg-user-dir DOWNLOAD 2>/dev/null \|\| echo "$HOME/Downloads")"` und `sudo apt install ./schullinux-client_<Version>_all.deb` |

Es gibt keinen Befehl der Form „Skript aus dem Netz direkt an die Shell“. Die Befehle in den Dashboard-Hilfen lassen sich kopieren, aber nicht aus dem Dashboard ausführen.

## Expertenweg (Methode C)
Dashboard → Installationspakete zeigt den Fingerabdruck des Serverzertifikats. Am Computer: `sudo schullinux-client-setup --server SERVER --fingerprint FINGERABDRUCK` (Erweiterte Einrichtung im Programm). Nur für Ausnahmen.

## Bestehende Clients (0.12.0 oder älter) übernehmen
Paket wie oben installieren, dann (Registrierung und Zertifikat bleiben, keine neue Registrierung):

| Ausführungsort | Benutzer | Berechtigung | Befehl |
| --- | --- | --- | --- |
| Xubuntu-Schülercomputer | Administrator des Computers | sudo | `sudo schullinux-client-setup --migrate --config /pfad/zu/schulkonfiguration.json` |

Danach aktualisiert Geräteeinrichtung → Agenten und Updates zentral. Ein bereits registrierter Computer wird **nie** stillschweigend neu registriert: Ohne `--migrate`, `--repair` oder `--reenroll` bricht das Programm mit einer Erklärung ab.

## Nach der Einrichtung
- **Der Schüler meldet sich einmal ab und wieder an.** Erst dann startet der Sitzungsdienst. Bis dahin steht in der Funktionsprüfung „Der Sitzungsdienst wird nach der nächsten Anmeldung des Schülers verfügbar“.
- Ein im Dashboard gelöschtes Gerät wird nicht wiederverwendet; „Sperren“ statt „Löschen“ zum Aufräumen. Kontrolliert wiederholen: Dashboard → Diagnose und Reparatur → Gerät neu registrieren.
- Dateiübertragung und Wartung erscheinen im Assistenten nur dann als wählbar, wenn der Server den jeweiligen Schlüssel hat (Voraussetzungen, Schritt 1).

## Voraussetzungen und Grenzen
Xubuntu/Ubuntu ab 22.04 (Debian ab 12), X11. Das .deb wurde unter macOS gebaut und strukturell geprüft, **nicht** mit `dpkg` installiert; das GTK-Einrichtungsprogramm wurde nie auf einem echten Desktop ausgeführt (archiv/PRAXISABNAHME_0.14.0.md).

## Zurück
`sudo apt remove schullinux-client` entfernt nur die Installationsdateien; der Agent bleibt. Agent wiederherstellen: Agenten und Updates → Vorherige Version wiederherstellen. Außerbetriebnahme: Hilfe „Gerät sicher außer Betrieb nehmen“ in Diagnose und Reparatur.
