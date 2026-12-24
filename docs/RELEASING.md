# Releases
Phase 1: exakte stabile Version, Repo/HEAD/Worktree prüfen, Versionsstellen und Changelog abgleichen, Tests und Migration/Rollback prüfen, PR und CI nur mit Freigabe. Bericht mit SHA, Ergebnissen und offenen Praxistests. Kein Tag, keine Veröffentlichung.
Phase 2: nur nach explizitem Auftrag für exakt diese Version und praktischer Abnahme des identischen main-SHA. Keine Tags überschreiben. Veröffentlichung ausschließlich über `.github/workflows/publish.yml` (manuell auf main; Eingaben: stabile Version, abgenommener 40-stelliger main-SHA, Bestätigung `veröffentlichen <Version>`). Der Workflow prüft SHA, VERSION, Changelog und vorhandene Tags, führt `scripts/test.sh` aus und erzeugt Tag und Release erst nach Freigabe der Umgebung `release` (Repository-Einstellung mit erforderlichen Prüfern). Keine manuelle Umgehung, keine überschriebenen Tags. Serverupdate ist separate Freigabe.
Signaturschlüssel (ab 0.15.1): Pakete und Installationspaket eines Releases werden mit dem **Release-Schlüssel** signiert; `python3 tools/agentpkg.py check --release` und `debcheck --release` müssen vor Phase 1 fehlerfrei laufen, `publish.yml` prüft beides erneut. Signiert wird nur von Andreas, nie in CI oder durch einen Agenten. Privater Schlüssel nie im Repository; Konzept, Fallen und Notfallwechsel: `docs/UPDATE_SECURITY.md`.

## Signieren (Andreas)

`tools/release_rotation.py` baut aus einem Commit in einem leeren Ordner außerhalb des Repositories, prüft mit `check`/`debcheck` und verändert das Repository nicht. Ergebnis: `ergebnis/` (neue Dateien) und `loeschen.txt`; die Ausgabe nennt die Befehle zur Übernahme. Die Agent-Version (`VERSION, PROTOCOL` in `client/schullinux-agent`, dazu die Erwartung in `tests/test_agent_client.py`) muss höher sein als jedes vorhandene Paket; das Werkzeug bricht sonst ab.

Vorbereitung (einmalig):

```
cd ~/Git/schullinux-management
K=~/.schullinux-signing
openssl ec -in $K/release-signing.key -pubout -out $K/release.pub   # nur der öffentliche Teil
```

**Stufe 1, Brücke** (mit dem Entwicklungsschlüssel, nur Teststellung). Agent-Version auf 0.9.16 setzen und committen (bis zur Übernahme melden `debcheck` und `scripts/test.sh` das `.deb` als veraltet), dann:

```
python3 tools/release_rotation.py bridge --key $K/update-signing.key --release-pub $K/release.pub --staging ~/slmc-bruecke
cp -R ~/slmc-bruecke/ergebnis/. .
git add agent-packages deployment/trust && bash scripts/test.sh
git commit -m "build: Brückenpaket 0.9.16 mit Release-Schlüssel"
```

Mit Reserveschlüssel: ein zweites `--release-pub RESERVE.pub` (Kennung vorher in `deployment/release-keys.txt`, committen).

Dann: Testserver auf diesen Stand, „Pakete prüfen“, 0.9.16 freigeben, an **alle** Geräte verteilen. Weiter erst, wenn jedes Gerät 0.9.16 meldet und `ls /etc/schullinux-update/trust` die Release-Kennung zeigt.

**Stufe 2, Release** (mit dem Release-Schlüssel). Agent-Version auf 0.9.17 setzen und committen, dann:

```
python3 tools/release_rotation.py release --key $K/release-signing.key --release-pub $K/release.pub --staging ~/slmc-release
cp -R ~/slmc-release/ergebnis/. .
git rm -r --quiet --pathspec-from-file="$HOME/slmc-release/loeschen.txt"
git add agent-packages deployment/trust
python3 tools/agentpkg.py check --release && python3 tools/agentpkg.py debcheck --release && bash scripts/test.sh
git commit -m "build: Release-Signatur, Entwicklungsschlüssel widerrufen"
```

Mit Reserveschlüssel dasselbe zweite `--release-pub` angeben. Danach Server-Update, „Pakete prüfen“ (merkt den Widerruf), 0.9.17 freigeben; anschließend Phase 1 und 2 wie oben. Spätere Releases: Agent-Version erhöhen, Phase `release` erneut (keine Brücke mehr nötig).

`release_rotation.py` führt `tools/agentpkg.py` **aus dem gewählten Commit** mit Zugriff auf den privaten Schlüssel aus: nur geprüfte Commits verwenden (vorher `git log` und `git diff <zuletzt geprüft> <Commit> -- tools client/schullinux-updater`).
