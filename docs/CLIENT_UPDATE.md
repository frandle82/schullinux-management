# Client-Update auf Agent 0.7.0 (gültig für 0.13.0)

**Einmaliger Schritt je vorhandenem Client (Agent 0.6.0 oder älter).** Diese Agenten kennen die zentrale Aktualisierung nicht und der Wartungskanal erlaubt bewusst keine freie Befehlsausführung; eine Fernübernahme gibt es deshalb nicht. Danach geschieht jedes weitere Update im Dashboard (Agent-Verwaltung).

Am Client (Terminal, Administratorkonto): Paket laden, Summe mit dem Dashboard (Registrierungen) vergleichen und installieren, danach die Übernahme (ohne neue Registrierung, Konfiguration und Abgaben bleiben):
```bash
curl -k -o schullinux-client.deb https://SERVER:8443/client/schullinux-client_0.13.0_all.deb
sha256sum schullinux-client.deb      # muss der Summe im Dashboard entsprechen
sudo apt-get install ./schullinux-client.deb
sudo schullinux-client-setup --migrate --server SERVER --fingerprint FINGERABDRUCK
```
Fallback ohne das Paket (wie bisher, siehe unten): die Installer aus dem Repository ausführen. Rückfall bei Problemen: `.bak`-Dateien neben den Programmen zurückkopieren, `sudo systemctl restart schullinux-agent`; Betriebsart `legacy` schaltet die Steuerung auf Veyon zurück.

---
Frühere Anleitung (0.12.0, weiterhin für die Einzelinstaller gültig):


**0.12.0 ändert Client-Dateien (Agent 0.6.0, Systemhelfer, Sitzungs-Agent, neues `schullinux-unlock`).** Ohne Client-Update funktionieren die neuen Agent-Aufträge nicht; der Server stellt sie nur Geräten zu, deren Heartbeat die Fähigkeit meldet, und fällt in der Betriebsart `agent-first` auf Veyon zurück. Ältere Agenten (0.5.x) laufen unverändert weiter. **0.11.1 ändert keine Client-Dateien.**

### Zusätzlich für 0.12.0
- Installer legt vor dem Ersetzen `.bak`-Kopien an und stellt sie automatisch wieder her, wenn `schullinux-agent` danach nicht startet.
- Notfallfreigabe der Sperren am Client: `sudo schullinux-unlock` (legt `/run/schullinux-unlock` an; der Sitzungs-Agent hebt Bildschirm- und Eingabesperre auf).
- Programmkatalog (Administration → Steuerung) bestimmt, welche Programm-IDs gestartet werden dürfen; der Client startet nur feste Aufrufe (`FIXED_APPS`), optional ergänzt durch `/etc/schullinux-apps.json` (nur von root beschreibbar).
- Prüfen nach dem Update: Dashboard zeigt die Fähigkeiten `screen-lock`, `input-lock`, `message`, `launch`, `open-url`, `user-info`, `logout`, `reboot`, `shutdown`; `systemctl status schullinux-agent`; `ls -l /usr/local/sbin/schullinux-unlock`.
- Rückfall bei Problemen: `.bak`-Dateien neben den Programmen (z. B. `/usr/local/libexec/schullinux-agent.bak`) zurückkopieren und `sudo systemctl restart schullinux-agent`; Betriebsart `legacy` im Dashboard schaltet auf Veyon zurück, ohne Client-Änderung.
- Sperren sind Unterrichtsmittel, keine Sicherheitsgrenze (SICHERHEITSPRUEFUNG_0.12.0.md, M3).

Anleitung für bereits eingerichtete Xubuntu-Clients. Ein Server-Update ändert die Clients nicht. Neue Clients: deployment/README.md. Danach die Abnahme nach [TESTPROZEDUR.md](TESTPROZEDUR.md).

Server und Client müssen auf demselben Stand sein. Zuerst den Server aktualisieren (`sudo schullinux-update v0.12.0`, eigene Freigabe), dann die Clients. Bis ein Client aktualisiert ist, läuft er mit dem alten Stand und bleibt auf dessen Sicherheitsstand (insbesondere ohne die Absicherung des Profilresets aus 0.9.2).

## Voraussetzungen
- Der Schüler ist abgemeldet; Arbeit als root.
- Die Client-Dateien im Stand `v0.12.0`: `client/` und `setup.sh` aus dem Release, oder vom aktualisierten Server aus `/opt/schullinux/client/` per `scp` in ein nur für Administratoren beschreibbares Verzeichnis (nicht `/tmp`). Mitzukopieren: alle Dateien in `client/`, bei Profilreset auch `setup.sh` und `deployment/client/`.
- Eine Kopie von `/etc/schullinux/tls.crt` des Servers (nur das Zertifikat, nie `tls.key`).
- Bei Bedarf Pakete (der Installer nennt fehlende):
  ```bash
  sudo apt-get install python3-gi gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gir1.2-gst-plugins-bad-1.0 \
    gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-x \
    gstreamer1.0-nice libx11-6 libxtst6 libxext6
  ```
  `libxtst6` und `gstreamer1.0-plugins-bad` (`sctpenc`, `sctpdec`) braucht nur die Fernsteuerung.

## Schritte
1. **Profilreset** (nur wenn eingerichtet; Voraussetzung für 0.9.2): `sudo bash setup.sh profil`
2. **Dateitransfer** (nur wenn eingerichtet), erst nach Schritt 1: `sudo bash client/install-transfer-client.sh /root/slmc-transfer.pub`
3. **Agent**: `sudo bash client/install-agent-client.sh https://SERVER:8443 tls.crt`
   Ein bereits registrierter Client braucht keinen Token („Bereits registriert; nur die Programme werden aktualisiert“). Neu registrieren nur mit `NEU=1` und einem Token aus dem Dashboard (Geräte → „Agent registrieren“).
4. **Fernsteuerung** (Standard: aus, nur auf Testclients freischalten):
   ```bash
   sudo FERNSTEUERUNG=1 bash client/install-agent-client.sh https://SERVER:8443 tls.crt   # freischalten
   sudo FERNSTEUERUNG=0 bash client/install-agent-client.sh https://SERVER:8443 tls.crt   # sperren
   ```
   Ohne `FERNSTEUERUNG` bleibt die Einstellung unverändert.
5. **Schüler neu anmelden**, damit der neue Sitzungs-Agent startet.

## Prüfen
- Dashboard: Client „online“, Fähigkeiten `live` und `preview`, bei Freischaltung auch `control`.
- `systemctl status schullinux-agent schullinux-transfer-sync.timer`
- `systemd-analyze verify /etc/systemd/system/schulprofil.service`; `journalctl -b | grep -i 'ordering cycle'` darf nichts liefern.
- Als Schüler: `journalctl --user -b | grep 'Live:'`
- Fernsteuerung: `ls -l /etc/schullinux-remote-control` (nur bei Freischaltung vorhanden).

## Zurück
- Fernsteuerung sofort sperren: `sudo rm /etc/schullinux-remote-control`
- Agent aus: `sudo systemctl disable --now schullinux-agent` (Veyon bleibt)
- Profilreset aus: `sudo schulprofil aus`
- Vor der Rückkehr auf einen älteren Client-Stand `/etc/schullinux-remote-control` entfernen.
