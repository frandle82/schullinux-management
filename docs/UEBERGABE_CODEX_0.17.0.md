# Übergabe Abnahmekandidat 0.17.0 an die unabhängige Prüfung (Codex)

Stand: 19.12.2026. **Testversion, nur Testserver, nicht veröffentlicht, kein Tag, kein Pull Request, nicht praktisch abgenommen, nicht produktiv freigegeben.** Dieses Dokument ersetzt die zuvor fehlende Übergabe (C17-001). Es nennt Identität, Prüfsummen, Testnachweise und den reproduzierbaren Übergabeweg. Jede weitere Änderung an Quellcode, Paketen oder Version erzeugt einen **neuen** Kandidaten mit neuer Übergabe; dieser Kandidat ist unveränderlich.

## 1. Identität
Eine Datei kann den Hash des Commits, der sie enthält, nicht selbst enthalten. Deshalb besteht der Kandidat aus zwei Commits mit klar getrennten Aufgaben:

| Merkmal | Wert |
| --- | --- |
| Repository | `frandle82/schullinux-management` (lokal, kein Push) |
| Branch | `t3/finalize-0-17-0-candidate` |
| Basis (Ausgangsversion) | Tag `v0.16.0`, Commit `cbaa6077788259703fae6b077805e1251aa3a27f` (Tag-Objekt `63ea94ad278004a719f39b4c63582c25f46b2bb8`) |
| Geprüfter Vorgängerstand (Codex, 19.12.2026) | `d53df43080db571d30f978adf6138cbcbd9263fd`, Tree `9cde2e507c6363e7aed8a0141533e18ea7db8cd7` (`VERSION` 0.16.0) |
| **Inhaltscommit A** (Code, Tests, Version, Pakete) | `c51f7eaac52e3ca30774457fcaefb49fead8d9e8`, Tree `14eba6920af2ce9a6a099d3d0f9de30f4015a50d`; Elternteil `d53df43` |
| **Übergabecommit B** (nur Dokumentation, enthält diese Datei) | Kopf des Branches (`git rev-parse t3/finalize-0-17-0-candidate`); Elternteil ist A. Die SHA von B steht in der Übergabemeldung und in `git log`, nicht hier. |
| Änderungen A gegenüber Basis `v0.16.0` | 37 Commits bis A, 90 Dateien (Stand der Zählung nach B: `git rev-list --count v0.16.0..HEAD`) |

**Regel für B:** `git diff --name-only c51f7ea HEAD` darf ausschließlich `docs/…` und `TESTING.md` nennen. Quellcode, Skripte, Tests, Pakete und `VERSION` von A sind in B bitgleich (Prüfung in Abschnitt 5). Alle Testnachweise gelten für A und damit für den Funktionsstand von B.

## 2. Versionsstellen (alle 0.17.0)
`VERSION`; `app.py` (`VERSION="0.17.0"`, `/api/health`); `README.md`; Abschnitt `## v0.17.0` im `CHANGELOG.md`; `tests/test_release.py` und `tests/test_app.py`; Agent-Paket 0.9.0 (Agentenversion bleibt 0.9.0, **Manifest `min_server` 0.17.0, `max_server` 0.116.0**); Installationspaket `schullinux-client_0.17.0_all.deb` (Control-Feld `Version: 0.17.0`). Das Paket `schullinux-client_0.16.0_all.deb` bleibt als Rückfallstand unverändert im Repository. Ein Test (`test_candidate_identity_is_consistent`) prüft die Übereinstimmung und `debcheck`.

## 3. Prüfsummen (SHA-256, Stand A)
| Artefakt | SHA-256 |
| --- | --- |
| `agent-packages/0.9.0/package.tar.gz` (unverändert gegenüber `d53df43`) | `1a50e6de81da16deffe1eea30de845d788500c1e3031c04177c661d1aec13bb5` |
| `agent-packages/0.9.0/manifest.json` | `9688f4e5b99280e000f442cdb04a61eb1d58e7d9eb17cae902aa8c70deaca5be` |
| `agent-packages/0.9.0/manifest.sig` | `b7672740aed36137039d17a2a7871959aa392aa6c5b4f2932d21ba88a999bf5f` |
| Manifest `total_sha256` (Paketinhalt) | `608e10d1b5f26aa2c4fc8950b471f808819f12dc9f948e715aad5f7c15a2dcaa` |
| `agent-packages/client/schullinux-client_0.17.0_all.deb` | `cec0017ce244b5d44cfd407bbe35744acf72d1f8dab40ce4e1bb38e2fba4943a` |
| `agent-packages/client/schullinux-client_0.17.0_all.deb.sig` | `43d466de2cb96245b7543789af0fb6b2145e0e85d8bb8ae66a94222f4603ae6f` |
| `VERSION` | `02d38e98e88f4a8dc2ea40dbb769338601066fc94920b52882a14f21ad97f7ee` |
| Dateiliste mit Blob-IDs (`git ls-tree -r c51f7ea \| shasum -a 256`, 316 Einträge) | `946f6171fb773281f72560ebdd07086d23d8cc80b14ea93d90808a245ed3abe0` |

Signatur: Entwicklungsschlüssel `5ea374e86d65911c` (Vertrauensanker `deployment/trust/5ea374e86d65911c.pub`, Liste `deployment/dev-keys.txt`). **Testartefakte; sie sind kein Release** (`agentpkg.py check --release` schlägt absichtlich fehl, `deployment/release-keys.txt` ist leer). Das Agent-Paketarchiv ist bitgleich mit dem bereits unabhängig berechneten Wert; neu sind nur Manifest und Signatur (`min_server`) und das Installationspaket.

## 4. Behandlung der Befunde der unabhängigen Prüfung
| Befund | Stand | Maßnahme / Nachweis |
| --- | --- | --- |
| C17-001 Version und Paketidentität, fehlende Übergabe | **behoben (technisch)**; Update-/Rollback am echten Server offen (C17-002) | Versionsstellen und Pakete wie Abschnitt 2, diese Übergabe, reproduzierbarer Weg Abschnitt 5. `update.sh` meldet im Test „Update unbekannt → 0.17.0 erfolgreich“; ein Tag existiert **nicht** (Veröffentlichung bleibt Phase 2 nach `docs/RELEASING.md`), `sudo schullinux-update v0.17.0` ist daher auf dem Testserver erst nach einer Freigabe möglich; der Testweg ist `scripts/update.sh` aus dem Checkout dieses Kandidaten. |
| C17-002 Praktische Pflichtnachweise | **offen, nicht lösbar durch Entwicklung** | Gegenstand der Abnahme (`docs/PRAXISABNAHME_0.17.0.md`). Hier gibt es nur automatische Tests und Simulation. |
| C17-003 Upload-Zeitlimits bei belegten Plätzen | **behoben in der Simulation**, Praxisprüfung offen | Reproduziert auf `d53df43` (100 und 200 Clients je zwei Zeitlimits, bei 200 zwei Einreichungen mit 429). Ursache: Aufträge hielten alle normalen Plätze. Korrektur: normale Aufträge höchstens `lanes − reserviert − 1` (Standard 2), dritter normaler Platz bleibt Upload-Abschnitten (`transfers.job_lanes`). Auf A: 0 Upload-Zeitlimits in allen Stufen 10–200. Kosten: weniger parallele Aufträge (Details und Grenzen in `docs/LASTTEST_0.17.0.md`, „Nachlauf C17-003“). Regressionstests: `test_long_jobs_leave_one_normal_lane_for_synchronous_chunks`, `test_job_lane_limit_follows_configuration`, angepasstes `test_priority_order_and_exam_reserved_lane`. |
| C17-004 versionierte Sperrdatei | **behoben** | `.transfer.lock` aus dem Repository entfernt, in `.gitignore`. Eigentliche Ursache: ein Test legte die Sperrdatei im Arbeitsverzeichnis an (`ChunkWaitTest`); jetzt temporäres Datenverzeichnis. Test `test_runtime_lock_file_is_not_a_source_artifact` (nicht versioniert, nicht in der Installationsdateiliste, ignoriert). Nach der Vollsuite ist der Arbeitsbaum sauber. Die Sperrdatei entsteht zur Laufzeit in `/var/lib/schullinux` und wird von Installer und Update nicht ausgeliefert; Installer-/Update-Test laufen ohne vorliegende Datei. |

## 5. Reproduzierbarer Übergabeweg und Verifikation
Voraussetzung: Zugriff auf dasselbe Git-Repository (der Branch liegt in der gemeinsamen Objektdatenbank der Arbeitsbäume) **oder** das Bundle aus Schritt 3. Ohne Push, Tag oder Netzwerk.

1. Eigenen isolierten Prüf-Arbeitsbaum vom Kopf des Branches anlegen (der Branch bleibt unverändert; der Prüf-Arbeitsbaum wird nicht beschrieben):
   `git worktree add --detach <Prüfpfad> t3/finalize-0-17-0-candidate`
2. Identität: `git rev-parse HEAD^{tree}` ist der Baum von B; A und seinen Baum prüfen: `git rev-parse c51f7eaac52e3ca30774457fcaefb49fead8d9e8^{tree}` muss `14eba6920af2ce9a6a099d3d0f9de30f4015a50d` ergeben; `git rev-parse HEAD^` muss A ergeben; `git merge-base --is-ancestor v0.16.0 HEAD` muss gelingen.
3. Nur Dokumentation in B: `git diff --name-only c51f7ea HEAD` darf nur `docs/…` und `TESTING.md` enthalten; `git diff --stat c51f7ea HEAD -- . ':!docs' ':!TESTING.md'` muss leer sein.
4. Prüfsummen: Tabelle in Abschnitt 3 mit `shasum -a 256 <Datei>` (bzw. `git show c51f7ea:<Pfad> | shasum -a 256`) vergleichen; `git ls-tree -r c51f7ea | shasum -a 256` muss die Dateilisten-Prüfsumme ergeben. Pakete: `python3 tools/agentpkg.py check` und `python3 tools/agentpkg.py debcheck` (beide fehlerfrei; `--release` schlägt mit dem Entwicklungsschlüssel absichtlich fehl).
5. Version: `cat VERSION` ergibt `0.17.0`; `.transfer.lock` ist weder versioniert (`git ls-files .transfer.lock` leer) noch vorhanden.
6. Tests: `bash scripts/test.sh` (Abschnitt 6).

**Bundle (Übergabe ohne gemeinsames Repository):** Der Übergeber legt außerhalb des Repositories `git bundle create <Datei>.bundle t3/finalize-0-17-0-candidate`, ein Binärpatch `git diff --binary v0.16.0 HEAD` und eine Prüfsummendatei an. Deren Prüfsummen stehen **nicht** in diesem Dokument (sie enthalten B), sondern in der Übergabemeldung und in der Prüfsummendatei im Übergabeverzeichnis. Verifikation beim Empfänger: `git bundle verify <Datei>.bundle`, `git clone <Datei>.bundle -b t3/finalize-0-17-0-candidate <Zielordner>`, danach Schritte 2–6.

## 6. Ausgeführte Tests auf A (19.12.2026, macOS arm64, Apple M4, Python 3.14.4, Chrome vorhanden)
| Test | Ergebnis |
| --- | --- |
| `bash scripts/test.sh` (Python-Syntax, `py_compile`, Python-Suite, Skript-Syntax, `agentpkg check`/`debcheck`, `tests/test_update.sh` mit Rollback, `test_install.sh`, `test_maintenance_add_client.sh`, `test_nginx_real_ip.sh`, `test_nginx_uploads.sh`, `test_profile_reset.sh`, `test_browser.sh`) | **bestanden**, Exit 0, rund 8 min |
| Python-Suite darin | 1212 Tests, 231 übersprungen (geerbte Basisklassen und Kanal-/Empfangstests ohne Gegenstelle, wie im unabhängigen Lauf auf `d53df43`: 1208/231), 0 Fehler, 171 s |
| Update- und Rollback-Test (Testmodus, Attrappen) | bestanden („Update unbekannt → 0.17.0“) |
| Chrome-Browsertest | bestanden; Firefox, Safari, iPadOS nicht automatisiert |
| `nginx -t` gegen echte Konfiguration | **nicht ausgeführt** (Nginx/OpenSSL nicht installiert); statische und Attrappenprüfung bestanden |
| Neue Regressionstests | `tests/test_transfers.py` (27, darunter 2 neu, 1 angepasst), `tests/test_release.py` (Identität, Sperrdatei) |
| Simulierter Lasttest `tools/loadtest_files.py --clients 10,25,50,100,200` | vollständig; 0 Upload-Zeitlimits, 0 Agentenfehler, Erneuerung vollständig (`docs/lasttest-0.17.0-kandidat-simuliert.json`, Meta `Git_HEAD` `c51f7ea`). **Simulation, keine Hardwareabnahme** |

Vor dem Commit wurde zusätzlich der unveränderte Vorgängerstand `d53df43` mit demselben Lasttest gemessen (C17-003 reproduziert, siehe Abschnitt 4). Auf B wurden die dokumentationsunabhängigen Prüfungen aus Abschnitt 5 und `tests/test_release.py` erneut ausgeführt.

## 7. Offene Einschränkungen
- **C17-002 bleibt offen:** keine Installation auf Debian 13, kein echter Nginx (`nginx -t`, Pufferung großer Uploads), kein echtes SFTP, keine echten Clients, kein Firefox/Safari/iPad, keine Zielhardware (x86-64 4 Kerne/4 GB, Raspberry Pi 5), keine echte Zertifikatsunterbrechung. Hardware-Mindestanforderungen bleiben unverändert.
- **Update- und Rollback-Nachweis 0.16.0 → 0.17.0 → 0.16.0 am echten Testserver** ist nur durch die Abnahme (PRAXISABNAHME_0.17.0.md, B1/B2) erbringbar. Es gibt keinen Tag `v0.17.0`; der Standardweg `schullinux-update <Tag>` steht bis zur Phase 2 nicht zur Verfügung (Entscheidung Andreas; kein Tag in diesem Auftrag).
- **Release-Schlüssel fehlt** (Blocker für ein Release, nicht für die Abnahme): Pakete sind mit dem Entwicklungsschlüssel signiert und für das Release neu zu bauen (`build --release`, `deb --release`). Danach ändern sich Paketprüfsummen, und ein neuer Kandidat ist nötig.
- C17-003: Die Korrektur ist nur simuliert belegt (Loopback, SFTP-Attrappe). Weniger parallele Aufträge senken den Verteildurchsatz; die 50-Clients/3-Lehrkräfte/30-Minuten-Prüfung auf Zielhardware (A9) bleibt maßgeblich. Die Warteschlangenbegrenzung (5 Aufträge je Benutzer, 20 gesamt) weist schnelle Folgeeinreichungen mit 429 ab (erwartet).
- Weitere in `SICHERHEITSPRUEFUNG_0.17.0.md` genannte niedrige und mittlere Restrisiken sind nicht als geschlossen zu übernehmen.
- Der Async-Server ist weiterhin **nicht** Standard (Entscheidung nach A12).

## 8. Korrekturstand nach Codex-Praxisabnahme

Dieser Nachtrag beschreibt den neuen Korrekturstand auf Basis des unveränderten Kandidaten `69033b41c5fc7e4f2e9777ecacb9ea0719c3aa53`. Der **Inhaltscommit C** lautet `8290dbd0bc3f4d8768b9409a1e88bad3c475cf73`; der darauf folgende Dokumentationscommit D ist der neue Abnahmekandidat und wird außerhalb dieser Datei mitgeteilt. Zwischen C und D darf nur diese Übergabedatei geändert sein.

| Befund | Ursache und Korrektur | Regression / Nachweis |
| --- | --- | --- |
| C17-005 | `restored` übernahm bei leerem Fehlerfeld den Standard `failed`. Wiederherstellungen speichern nun die erwartete Version der letzten erfolgreichen Aktualisierung und werden nur bei derselben Version als `restored` ohne Fehler beendet; jede Abweichung endet eindeutig als `failed/version`. | `tests/test_agent_update.py`: erfolgreiche Wiederherstellung, leere Fehlerfelder und falsche Zielversion. |
| C17-006 | Der untersuchte Risikopfad war die Kombination aus HTTP/1.1-Upstream-Keepalive und dem HTTP/1.0-`wsgiref`-Antwortabschluss. Die Konfiguration erzwingt für Abschnittsanfragen nun `Connection: close`; Request-Streaming, Content-Length, `Content-Range`, CSRF und die Prüfsumme bleiben unverändert. Der in der Praxis beobachtete 30-s-Timeout ließ sich im lokalen Nginx-Aufbau nicht erneut erzwingen. | Echter isolierter Nginx 1.31.11 mit TLS: Login, 1-MiB-Upload in zwei 512-KiB-Abschnitten, beide 200-Antworten, HEAD-Wiederaufnahme und finaler SHA-256-Abschluss. Die Nachprüfung auf Debian-Nginx bleibt Pflicht. |
| C17-007 | Nach Agentenneustart konnte ein verspätet verbundener Sitzungs-Agent bei fehlendem `/run/user` erst nach dem regulären 25-s-Takt gemeldet werden. Die ersten 15 s fragen höchstens sekündlich nach; bei geänderten Fähigkeiten folgt weiterhin sofort genau eine Meldung. | `tests/test_agent_client.py`: Socket nach 3 s, ohne `/run/user`-Marker; volle Fähigkeiten binnen höchstens 10 s. Genau-einmal-Schutz bleibt getestet. |
| SFTP-Größenlimit | Der Server prüfte die Größe erst nach dem vollständigen Download. Er liest sie jetzt vor `get` über `sftp ls -ln` und lehnt nicht lesbare Angaben geschlossen ab; der Nachcheck nach `get` schützt gegen einen Größenwechsel. | `tests/test_security_fixes.py`: übergroße Datei löst kein `get` aus. |

### Paketprüfsummen dieses Korrekturstands (Entwicklungsschlüssel `5ea374e86d65911c`, kein Release)

| Artefakt | SHA-256 |
| --- | --- |
| `agent-packages/0.9.0/package.tar.gz` | `9dbeae507ab2c15fedc079a57aa2867339fac8dfbf000a994b8ceca36d91e846` |
| `agent-packages/0.9.0/manifest.json` | `6ac678e7e7f1532a5e3d97b2cf806fbdb19b6d5243fb19880da57338e946d132` |
| `agent-packages/0.9.0/manifest.sig` | `9f5c43d0d4c08b9602bfa2d95effadd4fbd3a6b186b1e0889662adad5e1b240c` |
| `agent-packages/client/schullinux-client_0.17.0_all.deb` | `093bfc9799146f199b2b70034afbd4e9c3b98d8419370b7747f7af78d45781f0` |
| `agent-packages/client/schullinux-client_0.17.0_all.deb.sig` | `c750cf104de69eba771dec2dcf5166d4274ad97d5c8806e462ac997e974c24c7` |

`python3 tools/agentpkg.py check` und `debcheck` bestanden. Der Entwicklungsschlüssel bleibt ein Produktiv-Release-Blocker.

### Testnachweis dieses Korrekturstands

`bash scripts/test.sh` bestand auf macOS arm64 (Python 3.14.4, Chrome vorhanden) mit Exit 0: **1214 Tests bestanden, 231 erwartete Übersprünge, 0 Fehler**; enthalten sind Paket-/Installer-, Update-/Rollback-, Nginx-Konfigurations-, Profilreset- und Chrome-Browsertest. Der Nginx-Konfigurationstest mit auf dem Pfad installiertem Nginx bleibt dort übersprungen; der oben genannte isolierte TLS-Nginx-Lauf ergänzt ihn. Zusätzlich bestätigten die gezielten Sicherheitsprüfungen die Aufbewahrungssperre, die Prüfungsabgabe-Sperre und `/v1/renew` einschließlich Widerruf. Die allgemeine manuelle Einsammlung besitzt weiterhin keine Einzelprüfsumme; Prüfungsabgaben verwenden weiterhin die Manifest-Prüfsummen. Das ist kein in diesem Korrekturauftrag eingeführter Funktionsumfang und bleibt als Restrisiko dokumentiert.

## 9. Nachtrag: Nginx-Updatepfad (Befund der Codex-Praxisnachprüfung auf `dacae58`)

**Befund:** `scripts/update.sh` rief `deployment/server/nginx-uploads.sh` auf; auf dem Testserver stand noch der von einer früheren Version erzeugte Upload-Block mit `proxy_set_header Connection "";`. Das Skript lehnte den abweichenden Block mit Exit 4 ab, daher wurde `Connection "close"` (C17-006) im realen Updatepfad nicht ausgerollt.

**Korrektur (Inhaltscommit `ed63a75e2f179613df02598e3719ab80705f8638`, Basis `dacae58`):** Nur ein Block, dessen Direktiven **exakt** dem früheren SchulLinux-Block entsprechen (`LEGACY_BODY`), wird automatisch auf `Connection "close"` migriert (mit Sicherung, `nginx -t`, Rollback bei Fehler). Jede weitere Abweichung (zusätzlicher Header, `alias`, `root`, andere Werte, mehrere Blöcke) bleibt Exit 4 ohne Änderung.

**Regression:** `tests/test_nginx_uploads.sh` deckt Migration des Altblocks, Idempotenz danach und Ablehnung eines Altblocks mit lokalem Zusatz ab. Die reale Migration auf dem Testserver wurde von Codex durchgeführt (`nginx -t` bestanden, Sicherung angelegt).

**Test:** `bash scripts/test.sh` (macOS arm64, Chrome): Exit 0, Ran 1214 tests in 170.234s, Installer-, Update/Rollback-, Nginx-, Profilreset- und Browsertest bestanden. Paket- und Dateiprüfsummen unverändert gegenüber Abschnitt 8 (keine Änderung an `agent-packages`, `client`).

**Offen für die unabhängige Nachprüfung:** C17-005 und C17-007 praktisch (Clients waren 0.9.0 am Greeter bzw. 0.7.2), authentifizierter HTTPS-Upload mit gültigem Administratorzugang. Keine Veröffentlichung, kein Merge.
