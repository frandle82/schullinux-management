# Verbleibende Veyon-Abhängigkeiten (Stand 0.12.0)

Veyon wird weder automatisch deinstalliert noch umkonfiguriert. Das Ziel bleibt der Betrieb ohne installierte Veyon-Komponenten (spätere Entwicklungsphase).

| Funktion | Weg in 0.12.0 | Veyon nötig |
| --- | --- | --- |
| Sperren, Entsperren, Eingabesperre, Nachricht, Programm, Webseite, Benutzer, Abmelden, Neustart, Herunterfahren | Agent-Auftrag; Veyon nur bei `agent-first` ohne passende Agent-Fähigkeit oder `legacy` | nur für ältere Clients |
| Internetsperre | Agent (seit 0.7.0), Wartungskanal als Rückfall | nein |
| Live-Einzelansicht, bewegte Vorschauen, Fernsteuerung | Agent/WebRTC (seit 0.9.0 bis 0.11.0) | nein (Veyon-Standbild nur Rückfall) |
| Standbilder/Screenshots, Livebild-Rückfall | Veyon-WebAPI Framebuffer | ja |
| Prüfungsmodus (Sperren, Nachrichten beim Prüfungsende) und Präsentationsmodus | nutzen die Veyon-Pfade (`app.py`, FEATURES, DEMO) | ja |
| Benutzerabfrage im Dashboard (Sammelabfrage), Dateiverteilung/Einsammeln | SFTP bzw. Veyon-Benutzerabfrage | Abfrage ja, SFTP nein |
| Wake-on-LAN | serverseitig (Magic Packet) | nein |

Der Server arbeitet im Modus `agent-only` ohne erreichbare Veyon-WebAPI für die genannten Agent-Funktionen (automatisch getestet, `tests/test_jobs.py`).

## Stand 0.13.0
Ohne Veyon (`agent-only`): Online-Status, Benutzer, Einzel- und ZIP-Screenshots, Vorschaubild, Prüfungsnachricht und -sperre. Weiterhin Veyon-abhängig: Präsentationsmodus; in `agent-first` außerdem die Rückfälle bei Geräten ohne Agent. Details: VEYON_MIGRATION.md.
