# Übergabe Abnahmekandidat 0.17.0 an die unabhängige Prüfung (Codex)

Stand: 24.12.2026, nach Schlüsselwechsel und Release-Signatur. **Nur Testserver. Nicht veröffentlicht, kein Tag, kein Pull Request, nicht praktisch abgenommen, nicht produktiv freigegeben.** Dieses Dokument ersetzt alle früheren Fassungen (Kandidaten `e3f84b6`, `4859807`, `c51f7ea`, `69033b41`, in der Git-Historie). Praktische Nachweise jener Stände gelten für diesen Kandidaten nicht ohne Wiederholung.

**Gesamturteil: BLOCKIERT** (`PRAXISABNAHME_0.17.0.md`).

## 1. Identität

| Merkmal | Wert |
| --- | --- |
| Repository | `frandle82/schullinux-management` |
| Branch | `release/v0.17.0-rc` |
| Basis der Stabilisierung | `e5267ff` |
| Zuvor von Codex geprüft | `e3f84b6` |
| **Inhaltscommit B** | `6a222e673b595faf7b84283dac39a1926a7e9a76` |
| Tree von B | `c6884df2e653332aa6fab028bedc6dca8d0c23ef` |
| Dateiliste von B (`git ls-tree -r B \| shasum -a 256`, 309 Einträge) | `f2755638e2a7baabf7eb6cb2839a5fdb4cc00ce4d2160ecfb29b4087f924f809` |
| **Kopf des Branches** | enthält nach B ausschließlich Dokumente. SHA in der Übergabemeldung und in `git log`. |

Der Branch ist mit Freigabe von Andreas nach `origin` gepusht (24.12.2026).

## 2. Prüfsummen (SHA-256, Stand B)

| Artefakt | SHA-256 |
| --- | --- |
| `VERSION` (0.17.0) | `02d38e98e88f4a8dc2ea40dbb769338601066fc94920b52882a14f21ad97f7ee` |
| `app.py` | `6c063ee1fd8d593d208085267c8fef4646a375ed04336869320d41bb989141de` |
| `agent-packages/0.9.17/package.tar.gz` | `47b3c3ed0b7b5d5dc3ea4d1a85c120d885a00585e968eb5fd422a8b2e2e1a369` |
| `agent-packages/0.9.17/manifest.json` | `9a468a1f5291e651805227622fbd3dcbe78ece1e730f47021ae628aa4d414a3a` |
| `agent-packages/0.9.17/manifest.sig` | `dfac86ef70e28f43363ba1ede4ff1b1b4f6fa5d58e73baa66ee7da3300163579` |
| `agent-packages/client/schullinux-client_0.17.0_all.deb` | `79652dbcdcf991b3e58c2038ba64dbc0b4d2f5c603c327739dc398917ef88ebc` |
| `agent-packages/client/schullinux-client_0.17.0_all.deb.sig` | `ced4ef4efa16a64f8159c4a449b44aec0a40e27f0aa11e621c3c052070d36b8a` |

Signatur: Release-Schlüssel `ab3e0e03b98a5a20` (von Andreas signiert). Vertrauensbasis: dieser und die Reserve `24632ace2c212a09`. 0.9.17 widerruft den Entwicklungsschlüssel `5ea374e86d65911c`. `agentpkg.py check --release` und `debcheck --release` bestehen. Ältere, dev-signierte Pakete sind aus dem Baum entfernt.

## 3. Inhalt der Stabilisierung seit `e5267ff`

**Neu seit `e3f84b6`:** Agent 0.9.16 und 0.9.17 (jeweils nur Versionsnummer), Reservekennung in `deployment/release-keys.txt`, öffentliche Release-Schlüssel in `deployment/trust/`, Entwicklungsschlüssel dort entfernt, neue Pakete und `.deb`. `tools/`, `app.py` und `client/schullinux-updater` sind unverändert.

| Aufgabe | Ergebnis | Nachweisgrenze |
| --- | --- | --- |
| 1 C17-037 Datenbanksperren | Faire Schreibreihenfolge (`WriteQueue` in `app.py`), `synchronous=FULL` unverändert; `fsync` vor der Buchung beim Ein-Anfrage-Upload | Reproduktion mit verzögertem Commit auf macOS (vorher 15–17 von 128 Schreibvorgängen `database is locked`, nachher 0). ext4 und Zielhardware offen |
| 2 C17-045 Signierung | `tools/release_rotation.py` (zweistufiger Schlüsselwechsel), Release-Sperre in `publish.yml`, `docs/RELEASING.md` | Signiert und auf der Teststellung gewechselt (`PRAXISABNAHME_0.17.0.md`, letzter Nachtrag); Reserve nicht erprobt |
| 3 Kandidat | dieses Dokument | |
| 4 Thread/Async-Vergleich | `ASYNC_SERVER.md`, `lasttest-0.17.0-engines.json`; Thread bleibt Standard | Simulation auf Apple M4, Stand `aa22d25` |
| 5 Menü | Gruppen Unterricht/Verwaltung/System, Knopf „Menü“ bis 800 px | Nur Chrome |
| 6 Veyon | Altcode, Fallback und Präsentationsmodus entfernt (`VEYON_DEPENDENCIES.md`) | Keine Geräteprüfung |
| 7 Dokumente | Roadmap, Plan, Sicherheitsbericht, Zustandsmatrix konsolidiert | |
| 8 Hardware | Bewertung in `HARDWARE_REQUIREMENTS.md`, keine Senkung | |
| 9 Regression | Abschnitt 5 | |

**Verhaltensänderungen:** Kein Rückfall auf Veyon. Geräte ohne funktionierenden Agenten sind nicht steuerbar (Wake-on-LAN ausgenommen). Kein Präsentationsmodus, kein freier Programmstart. Das Update warnt, wenn `agent.json` fehlt oder unwirksam ist. Das Prüfungsende nennt nicht gesperrte und unbestätigte Geräte.

## 4. Verifikation

Ohne Push oder Netzwerk, im gemeinsamen Repository (`git worktree add --detach <Pfad> release/v0.17.0-rc`) oder aus dem Bundle (`git bundle verify <Datei>`, `git clone <Datei> -b release/v0.17.0-rc <Ziel>`).

1. `git rev-parse '6a222e6^{tree}'` ergibt den Tree von B; `git merge-base --is-ancestor 6a222e6 HEAD` gelingt.
2. `git diff --name-only 6a222e6 HEAD` nennt nur Dateien unter `docs/`.
3. `git ls-tree -r 6a222e6 | shasum -a 256` ergibt die Dateilisten-Prüfsumme.
4. Prüfsummen aus Abschnitt 2 vergleichen; `python3 tools/agentpkg.py check --release` und `debcheck --release` ohne Fehler.
5. `bash scripts/test.sh`.

Bundle, Binärpatch (`git diff --binary e5267ff HEAD`) und `SHA256SUMS` liegen mit den Protokollen außerhalb des Repositories in `/Users/andreasgrundke/schullinux-uebergabe-2026-12-24/`.

## 5. Testprotokolle (macOS arm64, Apple M4)

| Datei | Inhalt | Ergebnis |
| --- | --- | --- |
| `testprotokoll-vollsuite-6a222e6.log` | Vollsuite, frischer Klon von B | 1353 Tests, 236 übersprungen, Exit 0, `check --release` und `debcheck --release` ok, Arbeitsbaum danach sauber |
| `testprotokoll-vollsuite-release.log` | Vollsuite beim Übernehmen der Signatur (vor dem Commit) | 1353 Tests, 236 übersprungen, Exit 0 |
| `testprotokoll-vollsuite-bruecke.log` | Vollsuite auf dem Brückenstand | 1353 Tests, 236 übersprungen, Exit 0 |
| `testprotokoll-vollsuite-A2.log` und älter | frühere Kandidaten | ersetzt |
| `testserver-update-d6376c6*.log`, `testserver-update-6a222e6.log` | Server-Updates für den Schlüsselwechsel | siehe Praxisabnahme |

**Nicht ausgeführt:** Unterrichtsfunktionen an echten Geräten mit diesem Stand, Zielhardware, `nginx -t` in der Vollsuite (am Testserver ok), Safari/iPad/Firefox mit dem neuen Menü, `publish.yml` auf GitHub, Wechsel auf die Reserve, Installation des release-signierten `.deb`, die Anleitung zur Rücksicherung in `deployment/README.md`.

## 6. Befunde

**R17-001 (P2, Prüfung von `e161ed2` durch Codex): behoben in A.** Die Vollsuite schlug dort fehl (1 Fehler), weil `QueueTest` vor dem Freigeben der Ausführer wartete und dann deren Verzeichnis löschte. Jetzt wird erst freigegeben, dann auf alle Ausführerfäden gewartet; eine Ausnahme darin lässt den Test scheitern. Gegenprobe ohne Freigabe: 2 Tests schlagen fehl. Kein Produktcode geändert. Nebenbefund, offen: `transfers.wait_idle` (nur Tests) kann zurückkehren, bevor der letzte `pump()` eines Fadens beendet ist; `test_exams_close` und `test_retention` nutzen es weiter.


| ID | Einstufung | Stand |
| --- | --- | --- |
| C17-045 | P1, nur Release | signiert, Wechsel auf der Teststellung beobachtet; Vertrauensordner der Geräte nach 0.9.17 laut Andreas nur noch mit Release und Reserve (nach der Prüfung durch Codex festgestellt); offen: Reserve |
| C17-054 | P1 | Prüfungsende und nicht gesperrte Geräte: behoben, laut Andreas praktisch in Ordnung |
| C17-037 | P2 | behoben in der Reproduktion, auf ext4/Zielhardware offen |
| C17-061 | P3, Betrieb | Eingesammelte Abgaben (3,0 GB) gehen in jede Update-Sicherung ein; Testserver-Platte auf 30 GB vergrößert, 8,3 GB frei |
| ohne ID | niedrig | `ResourceWarning`: Prüfungs- und Aufbewahrungstests schließen `.transfer.lock` nicht; `transfers.wait_idle` kann vor dem letzten `pump()` zurückkehren; laut Codex außerdem ungeschlossene Downloaddateien, SQLite-Verbindungen, Sockets und Async-Transporte in mehreren Testmodulen |
| C17-059 (Sicherheit S4) | P3 | Wartezeit auf die Schreibsperre im Grenzfall 30 s statt 15 s |
| C17-060 | P3 | `GET /api/exams` nimmt die Schreibsperre, solange Prüfungsaufträge offen oder `unknown` sind |
| C17-016 | P3 | Menü bei 390 px neu, am Gerät offen (Safari, iPad, Firefox laut Andreas in Ordnung) |
| C17-012, C17-013 | siehe Praxisabnahme | offen |
| ohne ID | Release | Überschrift im `CHANGELOG.md` muss vor dem Release exakt `## v0.17.0` lauten, sonst findet `publish.yml` den Abschnitt nicht |
| ohne ID | CI | `.github/workflows/stabilisierung.yml` läuft nur für den alten Branch `stabilisierung-0.4.1` |
| ohne ID | Regeln | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` und Skills erwähnen noch Veyon (Entscheidung Andreas) |

Weitere niedrige Restrisiken und fehlende Tests: `SICHERHEITSPRUEFUNG_0.17.0.md`. Praktische Pflichtnachweise einschließlich C17-002, C17-003 und der sechs Zusatzprüfungen: `PRAXISABNAHME_0.17.0.md`.

## 7. Auftrag an die Prüfung

Die früheren Prüfungen haben `e161ed2` (Identität, S1–S3 auf Code- und Testebene, Rücksicherung im temporären Verzeichnis) und `4b4c1c0` (R17-001 behoben, Vollsuite Exit 0) abgedeckt. Nachzuprüfen ist `e3f84b6..HEAD`.

1. Identität nach Abschnitt 4 bestätigen.
2. Signierten Stand prüfen: nur freigegebene Schlüssel in `deployment/trust/` und in den Paketen, Widerruf im Manifest, kein privater Schlüssel im Baum oder in der Historie seit `e5267ff`, Inhalt von Paket und `.deb` passt zu den Quellen, kein Verweis mehr auf entfernte Pakete.
3. Prüfen, ob die Dokumente dem Beobachteten entsprechen.
4. Vollsuite ausführen; Befunde mit Einstufung melden; nichts als bestanden werten, was nicht am echten Gerät beobachtet wurde.

**Grenzen:** kein Push, Tag, Release oder Produktivinstallation ohne Freigabe von Andreas. `~/.schullinux-signing/` nicht lesen, kopieren oder verwenden. Keine Passwörter, Schlüssel oder personenbezogenen Daten in Repository oder Protokolle. Änderungen an B außerhalb von `docs/` erzeugen einen neuen Kandidaten.

## 8. Ergebnis der Prüfung des signierten Stands (Codex, Kopf `87bdd22`, 24.12.2026)

Identität, Prüfsummen, Schlüssel, Widerruf, Paketinhalte und Private-Key-Suche bestätigt; Vollsuite Exit 0 (1353 Tests, 236 übersprungen). Keine neuen P1/P2. Gemeldet: veraltete Sätze in CHANGELOG, HANDOVER, ROADMAP und hier (P3/niedrig, danach korrigiert, nicht erneut geprüft) sowie weitere `ResourceWarning`s (unten). Nicht geprüft: Testserver, Geräte, Zielhardware, Bundle und externe Protokolle. **Gesamturteil: BLOCKIERT.**
