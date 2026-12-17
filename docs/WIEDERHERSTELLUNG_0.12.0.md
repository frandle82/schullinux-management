# Wiederherstellung (0.12.0)

**Server (automatisch):** `sudo schullinux-update vX.Y.Z` sichert Anwendung und Datenbank, prüft nach dem Update `/api/health` auf die Zielversion und stellt bei Fehlschlag den vorherigen Stand selbsttätig wieder her. Downgrades verweigert der Updater; ein Rückgang auf 0.11.1 erfolgt über die Sicherung (`/var/backups/schullinux-XXXXXXXX`, Pfad siehe `scripts/update.sh`), nicht über den Updater. Die neuen Tabellen (`agent_jobs`, `settings`, `app_catalog`) stören 0.11.1 nicht.

**Betrieb ohne Agent-Aufträge (ohne Software-Rückgang):** Dashboard → Administration → Steuerung → Betriebsart `legacy`. Das schaltet Sperren, Nachrichten usw. wieder vollständig auf Veyon.

**Client:** Installer legt `.bak` an und stellt bei Startfehler des Agenten selbst wieder her. Manuell: `.bak`-Dateien in `/usr/local/libexec/` zurückkopieren, `sudo systemctl restart schullinux-agent`. Aus dem Agent aussteigen: `sudo systemctl disable --now schullinux-agent` (Veyon bleibt).

**Festhängende Sperre am Schüler-PC:** `sudo schullinux-unlock`, sonst Neustart des Clients (Sperren überleben keinen Neustart).

**Hängende Aufträge:** Dashboard → Aufträge → Abbrechen (nur `pending`). Zugestellte Aufträge werden nach 90 s `unknown` und nie automatisch wiederholt.
