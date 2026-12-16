# Entscheidungen
- Zentrale lokale Veyon-WebAPI, keine per-Client-WebAPI.
- Bestehendes HTTPS 8443 und TLS-Pfade erhalten.
- Profilreset per rsync vor LightDM statt ungetestetem Overlayroot.
- SFTP nur mit dediziertem Konto und verifizierten Hostkeys; sichere Synchronisation noch zu entwickeln.
- Gemeinsame Agentenregeln, getrennte Worktrees, explizite Release-Freigabe.
- Server bleibt bei der Standardbibliothek: `wsgiref` mit `ThreadingMixIn` und Obergrenze statt eines zusätzlichen WSGI-Servers (keine neue Paketabhängigkeit, kein Eingriff in Installer und Unit).
- WebAPI-Leseverbindungen werden wiederverwendet; Befehle nutzen weiter je eine eigene Verbindung mit den bewährten Wartezeiten. Abschaltbar über `session_reuse`.
- Keine browserbasierte Fernsteuerung, solange die Veyon-WebAPI keinen Eingabe-Endpunkt hat.
- GitHub-Releases ohne Assets; Update-Weg ist der Git-Tag über den Deploy-Key.