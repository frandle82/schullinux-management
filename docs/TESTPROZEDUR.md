# Testprozedur: praktische Abnahme 0.9.2 bis 0.11.0

Diese Prozedur führt die Praxisabnahme in einer festen Reihenfolge durch. Die Einzelschritte mit Erwartung stehen in [archiv/PRAXISABNAHME.md](archiv/PRAXISABNAHME.md) (P1 bis P3), die Lastszenarien in [LASTTEST.md](LASTTEST.md), der Vertrag der Fernsteuerung in [REMOTE_CONTROL.md](REMOTE_CONTROL.md). Hier stehen Reihenfolge, Vorbereitung, Prüfbefehle, Abbruchregeln und die Freigabeentscheidung.

Die automatischen Tests (`scripts/test.sh`) laufen nur gegen Attrappen. **Ein bestandener Lauf ersetzt keinen Schritt dieser Prozedur.** Ergebnisse werden von einem Menschen eingetragen; ein Schritt ohne Eintrag gilt als nicht geprüft.

## 0. Rahmen

| Punkt | Vorgabe |
| --- | --- |
| Stand | Ein einziger `main`-SHA für den ganzen Lauf; im Protokoll notieren (`git rev-parse HEAD`). Wird er geändert, beginnt der Lauf von vorn. |
| Geräte | Testserver (Debian 13), mindestens 2 Testclients (Xubuntu/Ubuntu 26.04, X11-Sitzung), ein Terra-Gerät (N4000) für Last, ein iPad (Safari), ein Desktop-Browser. Für Abschnitt 6 zusätzlich 20 Clients oder entsprechend viele virtuelle. |
| Daten | Keine Schülerdaten, keine echten Passwörter. Testkonten `schueler` und ein Lehrer-/Admin-Testkonto. |
| Wer | Eine Person führt aus und protokolliert, eine zweite beobachtet das Schülergerät (empfohlen bei 4.x und 5.x). |
| Dauer | Etwa 1 Arbeitstag ohne Lastszenarien S6/S7, mit Last zusätzlich etwa 3 Stunden. |

**Abbruchregeln.** Sofort anhalten, Zustand sichern (Journal, Screenshot) und nicht weitertesten bei: Verlust oder Beschädigung echter Dateien, Schülerkonto mit unerwarteten Rechten, Client ohne Anmeldebildschirm (LightDM startet nicht), hängende Eingabe am Client, die sich nicht durch Abmelden lösen lässt. Notfallwege: Abschnitt 8.

**Keine** produktive Installation, kein Tag, kein Release auf Grundlage dieser Prozedur ohne ausdrückliche Freigabe (RELEASING.md, Phase 2).

## 1. Vorbereitung Server

1. Stand auf dem Testserver prüfen: `git -C CHECKOUT rev-parse HEAD`, `cat CHECKOUT/VERSION` (erwartet `0.11.0`).
2. Eigene Testinstanz neben der laufenden Installation starten (siehe archiv/PRAXISABNAHME.md, „Testinstanz“), danach `ssh -L 8001:127.0.0.1:8001 ADMIN@SERVER`. Alternativ den Testserver direkt aktualisieren (`sudo schullinux-update v0.11.0` nur auf dem Testserver und nur nach Freigabe; Sicherung wird automatisch angelegt).
3. `systemctl status schullinux` ist aktiv; `journalctl -u schullinux -n 50` ohne Tracebacks; `/etc/schullinux/agent.json` vorhanden, TCP 8444 aus dem Schulnetz erreichbar.
4. Dashboard-Anmeldung als Admin und als Lehrkraft funktioniert (Schritt 1.1 in archiv/PRAXISABNAHME.md).

## 2. Vorbereitung Clients

Je Testclient als root, Schüler abgemeldet, mit Dateien aus dem **gleichen** Stand:

```bash
sudo bash setup.sh profil                                        # Profilreset, Voraussetzung für P1
sudo bash client/install-transfer-client.sh /root/slmc-transfer.pub
sudo bash client/install-agent-client.sh https://SERVER:8443 tls.crt   # Token nur bei Erstregistrierung
sudo FERNSTEUERUNG=1 bash client/install-agent-client.sh https://SERVER:8443 tls.crt   # nur Testclients für P3
```

Danach prüfen:

```bash
systemd-analyze verify /etc/systemd/system/schulprofil.service
systemctl status schullinux-agent schullinux-transfer-sync.timer
journalctl -b | grep -i 'ordering cycle'          # darf nichts liefern
dpkg -l libxtst6 gstreamer1.0-plugins-bad | grep ^ii
gst-inspect-1.0 sctpenc sctpdec | head            # beide Elemente vorhanden (nur für P3)
ls -l /etc/schullinux-remote-control                # nur bei Freischaltung vorhanden
```

Der Schüler meldet sich neu an (Sitzungs-Agent 0.11.0). Im Dashboard ist der Client „online“ und zeigt die Fähigkeiten `live`, `preview`, und nur mit Freischaltung `control`. Ein Client, der nicht neu installiert wurde, muss mit den Funktionen seines bisherigen Agenten weiter bedienbar sein (kein Veyon-Rückfall), das ist Teil von P2.4.

## 3. Regression: bisherige Funktionen (Rauchtest)

Zuerst, damit Fehler nicht neuen Funktionen angelastet werden. Reihenfolge laut archiv/PRAXISABNAHME.md, Abschnitte 1 bis 4a, mindestens:

1. Anmeldung, Geräteliste, Vorschaubild (1.1, 1.2).
2. Unterrichtsaktionen je ein Mal: Sperren/Entsperren, Nachricht, Webseite, Programm (2.x). Herunterfahren und Neustart zuletzt.
3. Datei verteilen und einsammeln (4.x).
4. Internetsperre ein und aus (4a), mit Schulnetz-Einstellung.

Erwartung: kein Unterschied zu 0.9.1. Jede Abweichung ist ein Fehler, auch wenn sie unwichtig wirkt.

## 4. Phase 1: Datensicherheit (P1)

Nur an Testgeräten. Tabelle P1.1 bis P1.11 in archiv/PRAXISABNAHME.md. Konkrete Hilfen:

```bash
# P1.1  als schueler (Konsole oder ssh), danach neu starten
crontab -l; echo '@reboot sleep 999' | crontab -
echo 'sleep 999' | at now + 1 hour
loginctl enable-linger schueler                  # muss abgelehnt werden
# nach dem Neustart, als Admin:
pgrep -u schueler -a ; sudo crontab -u schueler -l ; journalctl -u schulprofil -b

# P1.3/P1.4  Abgabe sichern und zurückholen
sudo schulprofil abgaben                         # Ordner und Dateizahl
sudo schulprofil zurueckholen ORDNER             # danach im Dashboard einsammeln

# P1.5  volle Platte: Test-VM, kleine Partition für /var/lib/schulprofil füllen
journalctl -u schulprofil -b | tail

# P1.6  Aufbewahrung: nur auf Test-VM. Uhr vorstellen (timedatectl set-ntp false; date -s ...),
# an drei verschiedenen Tagen resetten, danach Uhr zurückstellen (set-ntp true)
sudo schulprofil abgaben; journalctl -u schulprofil | grep -i gelöscht

# P1.8  Symlink-Test: Link auf /etc/shadow in ~/Abgabe, Datei über 100 MiB
journalctl -u schullinux-transfer-sync -n 50
```

Zusätzlich prüfen, was die Tabelle nicht fragt: Der Reset darf **keine** Datei verlieren, die der Schüler in der letzten Minute abgelegt hat. Dazu in `~/Abgabe` eine Datei anlegen und sofort `sudo reboot`; sie muss in `schulprofil abgaben` auftauchen.

**Bestanden**, wenn P1.1 bis P1.8 `ok` sind. P1.9 bis P1.11 (Live-Ansicht) gelten zusammen mit P2.

## 5. Phase 2: Live-Dashboard (P2)

Tabelle P2.1 bis P2.7. Dazu am Client während der Übersicht:

```bash
journalctl --user -f | grep 'Live:'              # als schueler: Stufenwechsel und Fehler
top -b -d 5 -n 12 | grep -E '^%Cpu'              # CPU
```

Am Server: `journalctl -u schullinux -f | grep -i live`. Erwartung: pro Lehrkraft nie mehr als 4 bewegte Karten, die Einzelansicht pausiert die übrigen, Protokolleintrag `live_vorschau` höchstens einmal je Lehrkraft, Gerät und 10 Minuten.

Browserabdeckung: Desktop (Chrome/Firefox), iPad hoch und quer, iPad im Stromsparmodus (P2.6). Beim iPad immer prüfen, ob „Live“ wirklich bewegt ist: Ein eingefrorenes Bild mit „Live“-Kennzeichnung ist ein Fehler.

Danach die Lastszenarien S0 bis S5 (LASTTEST.md). S6 bis S10 nur mit genügend Clients; fehlen sie, im Protokoll als „nicht geprüft“ eintragen und im Abnahmebericht nennen.

## 6. Phase 3: Fernsteuerung (P3)

Nur an Testclients mit `FERNSTEUERUNG=1`. Tabelle P3.1 bis P3.13. Zusätzliche Prüfbefehle:

```bash
# am Client, laufende Steuerung
pgrep -af 'schullinux-session-agent'             # Eltern- und Kindprozess (--child)
xinput list; xset q | grep -i 'caps'
journalctl --user -b | grep -i 'steuern\|X-Fehler'

# P3.8  Kind hart beenden, während Strg gehalten wird (zweite Person hält Strg im Browser)
pkill -9 -f 'session-agent.*--child'
# erwartet: Neustart des Kindes, keine hängende Taste, neue Steuerung möglich

# P3.11
sudo FERNSTEUERUNG=0 bash client/install-agent-client.sh https://SERVER:8443 tls.crt   # Ende innerhalb 35 s
```

Ablauf mit Beobachter am Schülergerät:

1. Roter Hinweis erscheint **vor** der ersten wirksamen Eingabe; Klicks im Hinweisbereich gehen zum Fenster darunter.
2. Zeigerposition stimmt in den vier Bildecken (auch bei abweichendem Seitenverhältnis des Clients, z. B. 1366x768).
3. Eingabe: `äöüß @ € { } [ ] \ |`, ein Emoji, Strg+C/V in einem Texteditor, Mausrad, Rechtsklick, Ziehen.
4. Gesperrte Kombinationen ohne Wirkung am Gerät: Strg+Alt+F1, Strg+Alt+Entf, Strg+Alt+Rücktaste, Super allein.
5. Abbrüche, jeweils mit gehaltener Strg-Taste und Maustaste: Tab wechseln, Browser schließen, iPad sperren, WLAN am iPad aus, Schüler meldet sich ab, Netzwerkkabel/WLAN am Client aus. Nach jedem Abbruch am Client prüfen: Hinweis weg, keine Taste hängt (Texteditor öffnen und tippen), keine veränderte Tastaturbelegung (`xmodmap -pke | grep -c NoSymbol` vorher/nachher gleich).
6. Zeitgrenzen: 5 Minuten Höchstdauer, 2 Minuten ohne Eingabe, 6 Sekunden ohne Browser-Lebenszeichen.
7. iPad: Tippen, langes Halten (Rechtsklick), Ziehen, Zweifinger-Scrollen, Bildschirmtastatur, Strg/Alt rastend, Esc/Tab/Enter/Pfeile.
8. Während der Steuerung die Internetsperre ein- und ausschalten (P3.9) und eine Unterrichtsaktion auslösen: weder die Sperre noch die Steuerung dürfen hängen bleiben.
9. Berechtigung: Gerät ohne Freischaltung und Client mit alter Version dürfen keine Steuerung starten; eine zweite Lehrkraft darf ein bereits gesteuertes Gerät nicht übernehmen.
10. Protokoll im Dashboard: Beginn und Ende je mit Lehrkraft, Gerät, Zeit; **keine** Eingaben.

Sicherheitsstichprobe (Schülerrolle): Als `schueler` am Client `kill` auf den Sitzungs-Agenten, ein zweites Programm mit Fenster über den roten Hinweis legen (bekannte Grenze, nur dokumentieren), prüfen, dass der Browser das Ende der Steuerung sofort anzeigt.

**Bestanden**, wenn P3.1 bis P3.12 `ok` sind und bei Schritt 5 in keinem Fall eine Taste hängen bleibt.

## 7. Auswertung und Freigabeentscheidung

Pro Schritt `ok`, `Fehler: …` oder `nicht geprüft`. Fehler mit SHA, Gerät, Browser und Journalauszug (ohne Schülernamen und Passwörter) im Protokoll ablegen.

| Ergebnis | Folge |
| --- | --- |
| Alle Pflichtschritte `ok` (4: P1.1–P1.8, 5: P2.1–P2.5, 6: P3.1–P3.12, 3: Rauchtest) | Abnahmebericht mit SHA; Freigabe zur Veröffentlichung kann beantragt werden (RELEASING.md, Phase 2). |
| Fehler mit Datenverlust, Rechteausweitung oder hängender Eingabe | Kein Release. Fehler beheben, neuen SHA, Lauf ab Abschnitt 2 wiederholen. |
| Sonstige Fehler | Im Abnahmebericht mit Schweregrad; Entscheidung durch Andreas, ob blockierend. |
| Schritte `nicht geprüft` | Im Bericht nennen; kein „bestanden“ für den Gesamtumfang. |

## 8. Notfall und Rückbau am Client

```bash
sudo rm /etc/schullinux-remote-control                    # Fernsteuerung sofort sperren
sudo FERNSTEUERUNG=0 bash client/install-agent-client.sh https://SERVER:8443 tls.crt
sudo /usr/local/libexec/schullinux-internet off           # Internetsperre aufheben
sudo systemctl restart lightdm
sudo schulprofil aus                                      # Profilreset abschalten
sudo systemctl disable --now schullinux-agent             # Agent ganz aus (ohne Agent keine Steuerung)
```

Server: `sudo schullinux-update` legt vorher eine Sicherung an; Rückkehr auf die vorige Version über den Rollback des Update-Skripts (docs/RELEASING.md, scripts/update.sh). Vor einer Rückkehr eines Clients auf einen älteren Stand `/etc/schullinux-remote-control` entfernen.

## 9. Protokollvorlage

```
Datum: ________   Prüfer: ________   Beobachter: ________
main-SHA: ____________________________________________
Server (OS/Version): ________   Clients (Anzahl/OS/Modell): ________
iPad (Modell/iPadOS): ________  Desktop-Browser: ________

Abschnitt 3 Rauchtest      ok / Fehler / nicht geprüft   Bemerkung:
Abschnitt 4 P1.1–P1.11     ...
Abschnitt 5 P2.1–P2.7, S0–S10 ...
Abschnitt 6 P3.1–P3.13     ...
Offene Fehler (Nr, Schweregrad, Beschreibung):
Entscheidung (Andreas): freigeben / nachbessern / verschieben
```
