# Entscheidungen
- Zentrale lokale Veyon-WebAPI, keine per-Client-WebAPI.
- Bestehendes HTTPS 8443 und TLS-Pfade erhalten.
- Profilreset per rsync vor LightDM statt ungetestetem Overlayroot.
- SFTP nur mit dediziertem Konto und verifizierten Hostkeys; sichere Synchronisation noch zu entwickeln.
- Gemeinsame Agentenregeln, getrennte Worktrees, explizite Release-Freigabe.