# Erstinstallation eines Xubuntu-Clients (ab 0.14.0)

Der Standardweg braucht kein Terminal und keine Anleitung außerhalb des Dashboards. Vertrauensmodell und Hintergründe: [ONBOARDING.md](ONBOARDING.md). Jeder Befehl sagt, wo er läuft.

## Standardweg
1. **Dashboard (Browser, Administrator):** Geräteeinrichtung → **Neues Gerät einrichten**. Schritte 1 bis 3 (Voraussetzungen, Gerät festlegen, Installationspaket).
2. **Am neuen Computer (Browser):** die im Assistenten angezeigte Adresse `https://SERVER:8443/setup` öffnen, Paket herunterladen, per Doppelklick installieren und das Administratorpasswort bestätigen. Zeigt der Browser eine Zertifikatswarnung: nicht fortfahren, stattdessen die Schulkonfiguration verwenden (siehe unten).
3. **Am neuen Computer:** Anwendungen → System → **SchulLinux Einrichtung** öffnen.
4. **Dashboard:** Schritt 4 → Code erzeugen. Der Code gilt 15 Minuten und nur einmal. **Am Computer** den Code eintragen. Das Programm bestätigt zuerst die Identität des Servers und sendet den Code erst danach.
5. **Dashboard:** Schritt 5 zeigt Fortschritt und Funktionsprüfung. Der Schüler meldet sich einmal an; erst dann startet der Sitzungsdienst.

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
Xubuntu/Ubuntu ab 22.04 (Debian ab 12), X11. Das .deb wurde unter macOS gebaut und strukturell geprüft, **nicht** mit `dpkg` installiert; das GTK-Einrichtungsprogramm wurde nie auf einem echten Desktop ausgeführt (PRAXISABNAHME_0.14.0.md).

## Zurück
`sudo apt remove schullinux-client` entfernt nur die Installationsdateien; der Agent bleibt. Agent wiederherstellen: Agenten und Updates → Vorherige Version wiederherstellen. Außerbetriebnahme: Hilfe „Gerät sicher außer Betrieb nehmen“ in Diagnose und Reparatur.
