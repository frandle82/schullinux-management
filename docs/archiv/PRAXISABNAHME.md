# Praxisabnahme: Veyon-Funktionen, Dateien, Last

Automatische Tests laufen nur gegen Attrappen. Diese Liste ist mit echtem Server und echten Clients abzuarbeiten. Ergebnis je Zeile: `ok`, `Fehler: …` oder `nicht geprüft`. Keine Schülernamen, Passwörter oder Schlüssel eintragen.

Stand (SHA): ____________  Datum: ________  Clients (Anzahl/OS): ____________  Veyon-Version: ________

## Testinstanz (ohne die laufende Installation zu ändern)

Auf dem Server als root, im Checkout des zu prüfenden Stands (für den Dienstbenutzer lesbar):

```bash
install -d -o schullinux -g schullinux -m 700 /tmp/slmc-abnahme
run() { runuser -u schullinux -- env SCHULLINUX_DATA_DIR=/tmp/slmc-abnahme SCHULLINUX_DB=/tmp/slmc-abnahme/db.sqlite SCHULLINUX_TEST_INSECURE_COOKIE=1 "$@"; }
run python3 manage.py create-admin abnahme
run python3 manage.py serve --bind 127.0.0.1 --port 8001
```

Vom Arbeitsplatz: `ssh -L 8001:127.0.0.1:8001 ADMIN@SERVER`, dann `http://127.0.0.1:8001`. Die Testinstanz nutzt dieselbe Veyon-WebAPI wie die laufende Installation; beide zählen auf deren Verbindungsgrenze. Danach beenden und `/tmp/slmc-abnahme` löschen.

## P1. Stabilisierung und Datensicherheit (0.9.2)

Nur an Testgeräten ohne echte Schülerdaten. Vorher je Client: `setup.sh profil`, Transfer-Installer, Agent-Installer erneut ausführen; `systemd-analyze verify /etc/systemd/system/schulprofil.service` und im Boot-Journal nach „ordering cycle“ suchen.

| Nr | Schritt | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| P1.1 | Als schueler `crontab` mit `@reboot sleep 999`, einen `at`-Auftrag und `loginctl enable-linger` versuchen; neu starten | enable-linger abgelehnt; LightDM erscheint; kein Prozess des Schülers aus den Aufträgen; `crontab` danach verweigert | |
| P1.2 | Bei angemeldetem Schüler `sudo schulprofil reset` | Verweigert, nichts verändert | |
| P1.3 | In `~/Abgabe` „Lösung (1).odt“ und eine Datei in einem Unterordner anlegen, sofort neu starten | `schulprofil abgaben` zeigt die Sicherung; neue Sitzung sieht die Dateien nicht | |
| P1.4 | `schulprofil zurueckholen ORDNER`, im Dashboard einsammeln | Beide Dateien mit Präfix `frueher-` im ZIP | |
| P1.5 | Reset bei voller Platte (Test-VM) | Home unverändert, Meldung im Journal, Admin-Anmeldung möglich | |
| P1.6 | Alte Sicherung (Testuhr) und Resets an drei Tagen | Gelöscht, Journal nennt Ordner und Anzahl | |
| P1.7 | Abgabe mit `;` im Namen und Datei mit Umlaut einsammeln, auch als Prüfungsende | Umlautdatei im ZIP; die andere wird im Dashboard als nicht eingesammelt genannt | |
| P1.8 | Abgleich: Link in `~/Abgabe` auf `/etc/shadow`, Datei über 100 MiB | Nichts davon wird übertragen | |
| P1.9 | Live-Ansicht 10 Minuten am iPad | Bild bleibt, Ende nach 10 Minuten mit Meldung | |
| P1.10 | Während der Ansicht WLAN 10 s aus: erst iPad, dann Client | Bild kommt ohne Neuöffnen wieder | |
| P1.11 | Während der Ansicht abmelden | Hinweis am Client verschwindet binnen 5 s | |

## P2. Live-Dashboard (0.10.0)

Vorher Agent-Installer erneut ausführen und Schüler neu anmelden (Agent 0.4.0). Last und Dauer: [LASTTEST.md](../LASTTEST.md).

| Nr | Schritt | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| P2.1 | Übersicht am Desktop und am iPad (hoch und quer) | Sichtbare Karten bewegen sich und sind mit „Live“ gekennzeichnet, am Client erscheint der Hinweis | |
| P2.2 | Scrollen, Tab wechseln, iPad sperren | Hinweis am nicht sichtbaren Client verschwindet binnen 5 s; danach wieder Bild | |
| P2.3 | Einzelansicht per Knopf öffnen (iPad) und per Doppelklick (Desktop) | Einzelansicht in höherer Auflösung, übrige Karten pausieren | |
| P2.4 | Gerät mit altem Agenten | Standbild über Veyon wie bisher | |
| P2.5 | „Bewegte Vorschauen“ ausschalten, Seite neu laden | Bleibt aus, nur Standbilder | |
| P2.6 | iPad im Stromsparmodus | Bild oder gekennzeichnetes Standbild, kein eingefrorenes „Live“-Bild | |
| P2.7 | Prüfung mit Aufsicht | Höchstens 4 bewegte Bilder | |

## P3. Fernsteuerung (0.11.0)

Nur an Testgeräten. Vorher je Client `FERNSTEUERUNG=1` mit dem Agent-Installer, danach Schüler neu anmelden (Agent 0.5.0). Vertrag: [REMOTE_CONTROL.md](../REMOTE_CONTROL.md).

| Nr | Schritt | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| P3.1 | Am Client `echo $XDG_SESSION_TYPE`, `gst-inspect-1.0 sctpenc sctpdec` | `x11`, beide Elemente vorhanden | |
| P3.2 | Gerät ohne Freischaltung im Dashboard | Kein Steuern möglich | |
| P3.3 | Steuerung starten, Maus und Klicks auch im Bereich des Hinweises | Roter Hinweis sichtbar, Klicks gehen hindurch, Zeiger trifft genau | |
| P3.4 | Text mit `äöüß @ € {}` und Emoji; AltGr (Windows), Option (Mac) | Zeichen kommen richtig an | |
| P3.5 | iPad (Safari): Tippen, lang halten, ziehen, zwei Finger, Bildschirmtastatur, Strg/Alt | Wie in REMOTE_CONTROL.md, „Bedienung“ | |
| P3.6 | Strg+Alt+F1, Strg+Alt+Entf, Strg+Alt+Rücktaste | Keine Wirkung am Gerät | |
| P3.7 | Strg gehalten: WLAN aus, Tab wechseln, abmelden (einzeln) | Steuerung endet bzw. Strg ist losgelassen; Hinweis weg | |
| P3.8 | Strg gehalten, am Client das Kind beenden: `pkill -9 -f 'session-agent --child'` | Neustart, keine Taste hängt, neue Steuerung möglich | |
| P3.9 | Internetsperre während der Steuerung schalten | Sperre wirkt, Steuerung endet oder läuft sauber weiter | |
| P3.10 | 5 Minuten steuern; 2 Minuten ohne Eingabe | Ende mit Meldung | |
| P3.11 | `FERNSTEUERUNG=0` während der Steuerung | Ende innerhalb 35 s | |
| P3.12 | Protokoll im Dashboard | Beginn und Ende mit Lehrkraft und Gerät, keine Eingaben | |
| P3.13 | 10 Minuten am Terra-Gerät arbeiten, `journalctl` prüfen | Bedienbar, keine X-Fehler oder Abstürze | |

## 1. Live-Bild

| Nr | Schritt | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| 1.1 | Gerät online, Übersicht offen | Vorschaubild erscheint | |
| 1.2 | Am Client ein Fenster öffnen | Änderung spätestens nach dem eingestellten Intervall sichtbar | |
| 1.3 | „Live-Ansicht“, dann Vollbild | Bild erneuert sich alle 5 s; Hinweis „Nur Ansicht“ | |
| 1.4 | Screenshot einzeln und ZIP für 2 Geräte | Bilder korrekt, Zeitpunkt im Dateinamen stimmt | |
| 1.5 | Client ausschalten, während die Vorschau läuft | Karte wird „Offline“; kein altes Bild erscheint als Live-Bild | |
| 1.6 | Client wieder einschalten | Bild kommt ohne Neuladen der Seite zurück | |
| 1.7 | Veyon-Dienst am Client stoppen | „Kein Bild: …“ mit wachsendem Abstand (30, 60, 120 … s) | |
| 1.8 | Veyon-WebAPI am Server neu starten | Bilder kommen ohne Neustart von SchulLinux zurück | |
| 1.9 | 5 Minuten nicht zugreifen, dann Übersicht öffnen | Bilder erscheinen normal | |

## 2. Aktionen (jeweils am Client beobachten)

| Nr | Aktion | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| 2.1 | Sperren / Entsperren | Bildschirm gesperrt, bleibt gesperrt, wieder frei | |
| 2.2 | Nachricht | Text erscheint | |
| 2.3 | Programm starten (z. B. `firefox`) | Programm startet in der Schülersitzung | |
| 2.4 | Webseite öffnen (`https://…`) | Seite öffnet sich im Browser | |
| 2.5 | Eingaben sperren / freigeben | Maus und Tastatur gesperrt, dann wieder frei | |
| 2.6 | Abmelden | Sitzung wird beendet | |
| 2.7 | Angemeldete Benutzer anzeigen | richtiger Benutzer bzw. „Niemand angemeldet“ | |
| 2.8 | Einschalten (Wake-on-LAN, MAC hinterlegt) | Client startet | |
| 2.9 | Neustart, Herunterfahren | wird ausgeführt | |
| 2.10 | Aktion auf mehrere Geräte, eines davon aus | alle anderen führen sie aus; Meldung nennt den Fehler | |

## 3. Präsentation und Prüfung

| Nr | Schritt | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| 3.1 | Präsentation Vollbild und Fenster starten | Empfänger zeigen die Quelle | |
| 3.2 | 2 Minuten warten | Präsentation läuft noch | |
| 3.3 | Präsentation beenden | Empfänger normal | |
| 3.4 | Prüfung mit Datei starten | Datei in `Unterricht`, Nachricht mit Dauer | |
| 3.5 | Aufsicht und Hinweis | Bilder sichtbar, Hinweis kommt an | |
| 3.6 | Prüfung beenden mit Einsammeln und Sperre | ZIP vollständig, Geräte gesperrt | |
| 3.7 | Prüfung mit 5 Minuten und automatischem Ende, kurz vor Schluss am Client speichern, Seite schließen | etwa 75 s nach Ablauf beendet, letzte Datei im ZIP, Geräte gesperrt | |

## 4. Dateien und Profil

| Nr | Schritt | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| 4.1 | Anmeldung über `https://SERVER:8443` (nach Update) | klappt | |
| 4.2 | Datei an mehrere Geräte verteilen, auch eine große | vollständig angekommen | |
| 4.3 | Abgaben einsammeln | ZIP vollständig, Originale bleiben | |
| 4.4 | Profil-Reset, danach 4.2 und 4.3 erneut | funktioniert | |

## 4a. Internetsperre (Client mit nftables und Schulnetz eingerichtet)

| Nr | Schritt | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| 4a.1 | Sperren ohne Freigaben, Firefox als Schüler | keine Internetseite, Seite im Schulnetz erreichbar, Admin hat Internet | |
| 4a.2 | `wikipedia.org` freigeben, erneut sperren | Wikipedia lädt, andere Seiten nicht | |
| 4a.3 | `ping 1.1.1.1`, `curl --resolve` mit fremder IP, `curl -6` als Schüler | kein Zugriff auf nicht freigegebene Ziele | |
| 4a.3b | `getent hosts example.org` und `dig @1.1.1.1 example.org` als Schüler; Schulserver per Name | fremde Namen nicht auflösbar, Schulserver schon | |
| 4a.4 | Neustart während der Sperre | Sperre besteht vor der Anmeldung | |
| 4a.5 | `systemctl stop schullinux-internet.socket schullinux-internet.service` als Admin | Internet bleibt gesperrt | |
| 4a.5b | `systemctl restart nftables` während der Sperre (falls aktiv) | Sperre besteht wieder | |
| 4a.5c | Als Schüler `nmcli connection add type vpn …`; `ping -6` ins Schulnetz während der Sperre | abgelehnt; IPv6 im Schulnetz funktioniert | |
| 4a.5d | Installer bei aktiver Sperre und angemeldetem Schüler erneut ausführen | Sitzung bleibt bestehen | |
| 4a.6 | Freigeben | Internet wie vorher, keine Tabelle in `nft list ruleset` | |
| 4a.7 | Veyon-Bild und Dateiübertragung während der Sperre | unverändert | |

## 5. Viele Geräte

Vorher die Verbindungsgrenze anpassen (deployment/README.md, „Viele Geräte“). Zahlen notieren; „geht“ reicht nicht.

| Nr | Messung | Ergebnis |
| --- | --- | --- |
| 5.1 | Geräte online / gleichzeitig sichtbare Vorschauen | |
| 5.2 | Sekunden vom Öffnen der Übersicht bis alle sichtbaren Bilder da sind | |
| 5.3 | Sekunden für „Sperren“ auf alle Geräte | |
| 5.4 | Fehlermeldungen mit HTTP 429 (`journalctl -u schullinux`) | |
| 5.5 | Last und Speicher am Server, CPU an einem Client bei offener Übersicht | |
| 5.6 | Zweite Lehrkraft gleichzeitig: Oberfläche bleibt bedienbar | |

## Rückfall ohne neues Release

In `/etc/schullinux/veyon.json`, danach `systemctl restart schullinux`:
- `"session_reuse": false` baut wie 0.6.1 für jeden Bildabruf eine neue Verbindung auf (2 s / 5 s). Verwenden, wenn 1.x mit der Vorgabe fehlschlägt, und beide Ergebnisse notieren.
- `"preview_width": 640` (nur zum Testen verkleinerter Vorschauen, Standard aus). Bei fehlenden Bildern wieder entfernen.

## Agent und gemeinsame Auswahl

| Nr | Schritt | Erwartet | Ergebnis |
| --- | --- | --- | --- |
| A.1 | Update ohne `agent.json` | Dashboard wie bisher, Port 8444 zu | |
| A.2 | `agent.json` anlegen, Client registrieren | nach 30 s „Agent verbunden“ | |
| A.3 | Token ein zweites Mal verwenden | Ablehnung | |
| A.4 | Client neu starten, später Server-Dienst neu starten | wird ohne Eingriff wieder verbunden (bis 5 Minuten) | |
| A.5 | „Agent sperren“ | „Agent gesperrt“, Meldungen werden abgelehnt | |
| A.6 | Am iPad: Geräte aus zwei Räumen wählen, Ansichten wechseln, neu anmelden | Leiste nennt Anzahl und Räume, Auswahl bleibt | |
| A.7 | Filter eingerichtet: über den Agenten sperren, am Client freigegebene und gesperrte Seite, Schulserver und IPv6 prüfen | wie bei der Sperre über den Wartungskanal; Karte „Internet gesperrt“ | bestanden¹ |
| A.8 | Client neu starten | Sperre besteht, Status wird gemeldet | bestanden¹ |
| A.9 | Client ausschalten, sperren, nach mehr als 2 Minuten einschalten | keine nachträgliche Sperre | bestanden¹ |
| A.10 | Freigeben | Internet wieder erreichbar | bestanden¹ |

¹ Andreas, 16. Dezember 2026, Testserver mit 0.7.0 und ein Xubuntu-Testclient. Der nftables-Kettenname war auf dem Client von Hand korrigiert.
