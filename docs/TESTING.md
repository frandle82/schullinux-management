# Tests
Im isolierten Entwicklungscheckout: python3 -m py_compile app.py manage.py; python3 -m unittest -v tests/test_app.py tests/test_release.py; bash -n für jedes geänderte Shellskript. Vollsuite: bash scripts/test.sh (enthält Update-Testmodus und Browsertests; vorher Testskripte auf Isolation und Abhängigkeiten prüfen). Node-Syntaxcheck: node --check static/app.js.
Migrationen mit temporärer SQLite-Kopie und alten Schemas testen; keine Produktionsdaten verwenden. Veyon mocken, Authentifizierung und reale Aktionen separat am Testclient abnehmen. SFTP Symlink/Race/Reset, Raumfilter, Rechte, CSRF, XSS, Rollback und parallele Zugriffe prüfen. Keine echten Shutdowns oder Root-Installer in CI. Ergebnisse und übersprungene Checks nennen.

0.11.0 (2026-12-17): `bash scripts/test.sh` mit Attrappen für X11, GStreamer und WebRTC. Nicht geprüft: echtes X11/XTEST, Safari am iPad, Schülergerät; `shellcheck` nicht installiert.
