# Zentrale Agent-Updates: Ablauf

## Pakete
`tools/agentpkg.py build` erzeugt `agent-packages/VERSION/{manifest.json,manifest.sig,package.tar.gz}` (deterministisch, ECDSA P-256 mit SHA-256). Das Manifest nennt Version, Dateien mit SHA-256 und Größe, kompatible Serverversionen (`min_server`/`max_server`), Mindest-Agent, unterstützte Systeme, Schlüsselkennung und widerrufene Schlüssel. Der private Signaturschlüssel liegt nur auf dem Entwicklungsgerät (`~/.schullinux-signing/`), nie im Repository, nie auf Server oder Clients. Öffentliche Schlüssel: `deployment/trust/*.pub`. `python3 tools/agentpkg.py check` erkennt veraltete Pakete (Abweichung von `client/`).

## Server
`agent_update.py`: Paketverzeichnis einlesen, Freigabe, Verteilung (`agent_update_runs`/`agent_update_jobs`). Planer alle 5 s: höchstens 4 gleichzeitig je Verteilung (global 8), Pilotgerät, **Fehlerstopp** (3 Fehlschläge oder mehr als die Hälfte der abgeschlossenen), Zeitplan, Wiederzustellung nach 180 s (höchstens 3 Versuche), Verfall nach 7 Tagen, Neustart des Servers setzt unterbrochene Verteilungen fort (`recover`). Zustellung: Befehl `agent-update {id, version, manifest_sha256, server_version}` im Heartbeat.

## Client (Agent, nicht root)
Der Agent lädt `manifest.json`, `manifest.sig`, `package.tar.gz` über denselben mTLS-Kanal (`GET /v1/update/VERSION/DATEI`; nur für das Gerät mit zugestelltem Auftrag), prüft Signatur, SHA-256 des Manifests, Version, Kompatibilität und Platz und übergibt an den Root-Helfer (`agent-update`, feste Parameter: Auftrags-ID, Version, Serverversion). Der Helfer startet `schullinux-updater` als transiente systemd-Einheit `schullinux-agent-update` (überlebt den Neustart des Agenten).

## Updater (root, `/usr/local/libexec/schullinux-updater`)
Kopiert die Dateien in ein nur für root zugängliches Arbeitsverzeichnis, prüft Signatur gegen `/etc/schullinux-update/trust`, Manifest, Kompatibilität, Rückstufungsschutz und Platz, entpackt sicher (nur reguläre Dateien aus der Manifestliste, keine Links, keine Pfadsprünge), legt die Sicherung an (letzte 3), installiert atomar, startet neu, wartet auf `health.json` des neuen Agenten mit der erwarteten Version und **rollt bei jedem Fehler automatisch zurück**. Zustand in `/var/lib/schullinux-update/status.json` (überlebt den Neustart) und im Heartbeat (`update`).

## Fehlerbilder
| Anzeige | Ursache | Maßnahme |
| --- | --- | --- |
| Zurückgestellt: Prüfung läuft | Sperrgrund | wartet, kein Eingriff nötig |
| signature | Signatur oder Schlüssel unbekannt | Paket/Schlüssel prüfen (UPDATE_SECURITY.md) |
| not-newer / downgrade | Zielversion nicht neuer | Paket neu bauen mit höherer Version |
| space | zu wenig freier Speicher | Platz schaffen, wiederholen |
| failed + „Zurückgesetzt“ | Neuer Agent meldete sich nicht gesund | Rollback wurde ausgeführt; `journalctl -u schullinux-agent-update` am Client |
