# Erstinstallation eines Xubuntu-Clients (ab 0.13.0)

Alle Befehle sagen, wo sie laufen. Der Befehl ersetzt die bisherige Handarbeit (Repository, Zertifikatskopie, vier Skripte).

## 1. Im Dashboard (Browser, Administrator)
Registrierungen → **Neues Gerät registrieren** (Name, Raum, Funktionen) → Code, Fingerabdruck und Befehl notieren. Dort steht auch der Download und die SHA-256-Summe des Installationspakets.

## 2. Auf dem neuen Xubuntu-Client (Terminal, ein Administratorkonto mit sudo)
```bash
curl -k -o schullinux-client.deb https://SERVER:8443/client/schullinux-client_0.13.0_all.deb
sha256sum schullinux-client.deb          # muss genau der SHA-256-Summe im Dashboard entsprechen
sudo apt-get install ./schullinux-client.deb
sudo schullinux-client-setup --server SERVER --fingerprint FINGERABDRUCK
```
`-k` ist hier nur zulässig, weil die Summe gegen das Dashboard geprüft wird; die Serveridentität für den Code prüft das Programm danach selbst über den Fingerabdruck. Das Programm fragt den Code verdeckt ab und zeigt je Schritt OK oder FEHLER mit dem tatsächlichen Ergebnis: Betriebssystem, Voraussetzungen (inkl. GStreamer-Pakete), Serveridentität, Geräteschlüssel und -zertifikat, Agent und Sitzungs-Agent, Dateiübertragung, Wartung/Internetsperre, Meldung des Agenten beim Server. Bei einem Fehler endet es mit Fehlercode und meldet keinen Erfolg.

## Bestehende Clients (0.12.0 oder älter) übernehmen
Auf dem Client, wie oben bis zur Installation des Pakets, dann:
```bash
sudo schullinux-client-setup --migrate --server SERVER --fingerprint FINGERABDRUCK
```
Die Registrierung und das Gerätezertifikat bleiben (keine neue Registrierung), vorhandene Konfiguration, Abgaben und Fernsteuerungsfreigabe bleiben unverändert. Es werden Agent 0.7.0, Updater, Vertrauensschlüssel und Dienstdateien installiert; danach aktualisiert die Agent-Verwaltung zentral. Eine Fernübernahme über den bestehenden Wartungskanal ist nicht umgesetzt: Der Kanal erlaubt nur feste Aktionen (Status, Updates, Neustart) und bewusst keine freie Befehlsausführung.

## Voraussetzungen und Grenzen
Xubuntu/Ubuntu ab 22.04 (Debian ab 12), X11. Der Test auf echter Hardware steht aus (PRAXISABNAHME_0.13.0.md). Das .deb wurde unter macOS gebaut und strukturell geprüft, **nicht** mit `dpkg` installiert; die CI prüft es mit `dpkg-deb`.

## Zurück
`sudo apt-get remove schullinux-client` entfernt nur die Installationsdateien; der Agent bleibt. Agent wiederherstellen: Agent-Verwaltung → Vorherige Version wiederherstellen.
