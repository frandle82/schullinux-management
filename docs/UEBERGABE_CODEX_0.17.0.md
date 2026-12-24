# Übergabe Abnahmekandidat 0.17.0 an die unabhängige Prüfung (Codex)

Stand: 24.12.2026, nach der abschließenden Stabilisierung. **Testversion, nur Testserver. Nicht veröffentlicht, nicht gepusht, kein Tag, kein Pull Request, nicht praktisch abgenommen, nicht produktiv freigegeben.** Dieses Dokument ersetzt alle früheren Fassungen (Kandidaten `c51f7ea`, `69033b41` und Korrekturstände, in der Git-Historie). Praktische Nachweise jener Stände gelten für diesen Kandidaten nicht ohne Wiederholung.

**Gesamturteil: BLOCKIERT** (`PRAXISABNAHME_0.17.0.md`).

## 1. Identität

| Merkmal | Wert |
| --- | --- |
| Repository | `frandle82/schullinux-management` (nur lokal) |
| Branch | `release/v0.17.0-rc` |
| Basis der Stabilisierung | `e5267ff` |
| **Inhaltscommit A** | `e3f84b68f102233df5e58b8fb56ad221cf52ab34` |
| Tree von A | `cddca6de2bbbec02bd2267c59aa2ba9ee36d7a85` |
| Dateiliste von A (`git ls-tree -r A \| shasum -a 256`, 365 Einträge) | `a2fd4e1b5d36f9a424fe8926dee1f4e2a2608c98264fb5274f7f874ac49760d8` |
| **Kopf des Branches** | enthält nach A ausschließlich Dokumente (Übergabe und Nachträge). SHA in der Übergabemeldung und in `git log`. |

Der letzte Commit mit Änderungen am Produktcode ist `87fdf40`. Danach folgen Dokumente und in A eine Testkorrektur (`tests/test_transfers.py`, R17-001). Der frühere Kandidat `4859807`/`e161ed2` ist damit ersetzt.

## 2. Prüfsummen (SHA-256, Stand A)

| Artefakt | SHA-256 |
| --- | --- |
| `VERSION` (0.17.0) | `02d38e98e88f4a8dc2ea40dbb769338601066fc94920b52882a14f21ad97f7ee` |
| `app.py` | `6c063ee1fd8d593d208085267c8fef4646a375ed04336869320d41bb989141de` |
| `agent-packages/0.9.15/package.tar.gz` | `6a7e479717282a09bf44291570286284a9aa17683fb0641cff4e491278b824c1` |
| `agent-packages/0.9.15/manifest.json` | `e47ae0b8d875ab2c894894c12c66b1242c0b1b6f8df0af686451cbd7e32e4637` |
| `agent-packages/0.9.15/manifest.sig` | `a138b3d51faf6976183d60eaf006702f8da71e37a58eb10aacef0b213033f087` |
| `agent-packages/client/schullinux-client_0.17.0_all.deb` | `478a4fed46a398631e2ddbb3f8a8f235a299ade108a5b76dca878251ab97462a` |
| `agent-packages/client/schullinux-client_0.17.0_all.deb.sig` | `6738500a708fa015a490a16965f062d382c6704a52a89a02671a5c627c7eb9a3` |

Signatur: Entwicklungsschlüssel `5ea374e86d65911c`. `client/` ist seit `e5267ff` unverändert, die Pakete wurden nicht neu gebaut. `agentpkg.py check --release` und `debcheck --release` schlagen absichtlich fehl (Exit 1): **kein Release**.

## 3. Inhalt der Stabilisierung seit `e5267ff`

| Aufgabe | Ergebnis | Nachweisgrenze |
| --- | --- | --- |
| 1 C17-037 Datenbanksperren | Faire Schreibreihenfolge (`WriteQueue` in `app.py`), `synchronous=FULL` unverändert; `fsync` vor der Buchung beim Ein-Anfrage-Upload | Reproduktion mit verzögertem Commit auf macOS (vorher 15–17 von 128 Schreibvorgängen `database is locked`, nachher 0). ext4 und Zielhardware offen |
| 2 C17-045 Signierung | `tools/release_rotation.py` (zweistufiger Schlüsselwechsel), Release-Sperre in `publish.yml`, `docs/RELEASING.md` | **Nichts signiert.** Nur mit Wegwerfschlüsseln getestet |
| 3 Kandidat | dieses Dokument | |
| 4 Thread/Async-Vergleich | `ASYNC_SERVER.md`, `lasttest-0.17.0-engines.json`; Thread bleibt Standard | Simulation auf Apple M4, Stand `aa22d25` |
| 5 Menü | Gruppen Unterricht/Verwaltung/System, Knopf „Menü“ bis 800 px | Nur Chrome |
| 6 Veyon | Altcode, Fallback und Präsentationsmodus entfernt (`VEYON_DEPENDENCIES.md`) | Keine Geräteprüfung |
| 7 Dokumente | Roadmap, Plan, Sicherheitsbericht, Zustandsmatrix konsolidiert | |
| 8 Hardware | Bewertung in `HARDWARE_REQUIREMENTS.md`, keine Senkung | |
| 9 Regression | Abschnitt 5 | |

**Verhaltensänderungen:** Kein Rückfall auf Veyon. Geräte ohne funktionierenden Agenten sind nicht steuerbar (Wake-on-LAN ausgenommen). Kein Präsentationsmodus, kein freier Programmstart. Das Update warnt, wenn `agent.json` fehlt oder unwirksam ist. Das Prüfungsende nennt nicht gesperrte und unbestätigte Geräte.

## 4. Verifikation

Ohne Push oder Netzwerk, entweder im gemeinsamen Repository (`git worktree add --detach <Pfad> release/v0.17.0-rc`) oder aus dem Bundle (`git bundle verify <Datei>`, `git clone <Datei> -b release/v0.17.0-rc <Ziel>`).

1. `git rev-parse 'e3f84b6^{tree}'` ergibt den Tree von A; `git merge-base --is-ancestor e3f84b6 HEAD` gelingt.
2. `git diff --name-only e3f84b6 HEAD` nennt nur Dateien unter `docs/`.
3. `git ls-tree -r e3f84b6 | shasum -a 256` ergibt die Dateilisten-Prüfsumme.
4. Prüfsummen aus Abschnitt 2 vergleichen; `python3 tools/agentpkg.py check` und `debcheck` ohne Fehler.
5. `bash scripts/test.sh`.

Bundle, Binärpatch (`git diff --binary e5267ff HEAD`) und `SHA256SUMS` liegen mit den Protokollen außerhalb des Repositories in `/Users/andreasgrundke/schullinux-uebergabe-2026-12-24/`.

## 5. Testprotokolle (macOS arm64, Apple M4)

| Datei | Inhalt | Ergebnis |
| --- | --- | --- |
| `testprotokoll-ausgangsstand-e5267ff.log` | Vollsuite auf der Basis | 1335 Tests, 236 übersprungen, Exit 0 |
| `testprotokoll-vollsuite.log` | Vollsuite, frischer Klon von `5fe582d` | Exit 0, 236 übersprungen; **enthält die Fadenausnahme aus R17-001** |
| `testprotokoll-vollsuite-A.log` | Vollsuite, frischer Klon von `4859807` | 1353 Tests, Exit 0 (ersetzter Kandidat) |
| `testprotokoll-vollsuite-A2.log` | Vollsuite, frischer Klon von A | 1353 Tests, 236 übersprungen, Exit 0, keine Ausnahme in Hintergrundfäden, Arbeitsbaum danach sauber |
| `testprotokoll-pakete.log` | `check`, `debcheck` (Exit 0); `--release` (Exit 1, erwartet) | wie erwartet |
| `testprotokoll-python313.log` | `tests.test_lock_diagnostics` unter Python 3.13 | Exit 0 |
| `engines-run1.json`, `engines-run2.json`, `engines-channel.json` | Lasttest Thread/Async | 0 Fehler nach Korrektur des Lastwerkzeugs |

**Nachtrag Testserver (nach der Prüfung durch Codex):** Update auf A und Stoßtest C17-037 ausgeführt, siehe `PRAXISABNAHME_0.17.0.md`, letzter Nachtrag. Kein `database is locked`; C17-037 bleibt für die Zielhardware offen.

**Nicht ausgeführt:** Funktionen an echten Geräten, Zielhardware, `nginx -t` in der Vollsuite (Nginx lokal nicht installiert; am Testserver ok), Safari/iPad/Firefox mit dem neuen Menü, `publish.yml` auf GitHub, Signieren mit echten Schlüsseln, die neue Anleitung zur Rücksicherung in `deployment/README.md`.

## 6. Befunde

**R17-001 (P2, Prüfung von `e161ed2` durch Codex): behoben in A.** Die Vollsuite schlug dort fehl (1 Fehler), weil `QueueTest` vor dem Freigeben der Ausführer wartete und dann deren Verzeichnis löschte. Jetzt wird erst freigegeben, dann auf alle Ausführerfäden gewartet; eine Ausnahme darin lässt den Test scheitern. Gegenprobe ohne Freigabe: 2 Tests schlagen fehl. Kein Produktcode geändert. Nebenbefund, offen: `transfers.wait_idle` (nur Tests) kann zurückkehren, bevor der letzte `pump()` eines Fadens beendet ist; `test_exams_close` und `test_retention` nutzen es weiter.


| ID | Einstufung | Stand |
| --- | --- | --- |
| C17-045 | P1, nur Release | Release-Signierung vorbereitet, nicht durchgeführt; Entwicklungsschlüssel noch Vertrauensanker |
| C17-054 | P1 | Prüfungsende und nicht gesperrte Geräte: behoben, praktisch offen |
| C17-037 | P2 | behoben in der Reproduktion, auf ext4/Zielhardware offen |
| C17-061 | P3, Betrieb | Eingesammelte Abgaben (3,0 GB) gehen in jede Update-Sicherung ein; am Testserver wird der Platz knapp |
| ohne ID | niedrig | `ResourceWarning`: Prüfungs- und Aufbewahrungstests schließen `.transfer.lock` nicht; `transfers.wait_idle` kann vor dem letzten `pump()` zurückkehren |
| C17-059 (Sicherheit S4) | P3 | Wartezeit auf die Schreibsperre im Grenzfall 30 s statt 15 s |
| C17-060 | P3 | `GET /api/exams` nimmt die Schreibsperre, solange Prüfungsaufträge offen oder `unknown` sind |
| C17-016 | P3 | Menü bei 390 px neu, am Gerät offen |
| C17-012, C17-013 | siehe Praxisabnahme | offen |
| ohne ID | Release | Überschrift im `CHANGELOG.md` muss vor dem Release exakt `## v0.17.0` lauten, sonst findet `publish.yml` den Abschnitt nicht |
| ohne ID | CI | `.github/workflows/stabilisierung.yml` läuft nur für den alten Branch `stabilisierung-0.4.1` |
| ohne ID | Regeln | `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` und Skills erwähnen noch Veyon (Entscheidung Andreas) |

Weitere niedrige Restrisiken und fehlende Tests: `SICHERHEITSPRUEFUNG_0.17.0.md`. Praktische Pflichtnachweise einschließlich C17-002, C17-003 und der sechs Zusatzprüfungen: `PRAXISABNAHME_0.17.0.md`.

## 7. Auftrag an die Prüfung

Die erste Prüfung (`e161ed2`) hat Identität, Prüfsummen, S1–S3 auf Code- und Testebene und die Rücksicherung in einem temporären Verzeichnis bestätigt. Nachzuprüfen sind die Unterschiede `e161ed2..HEAD` und die Vollsuite.

1. Identität nach Abschnitt 4 bestätigen.
2. Änderungen `e5267ff..HEAD` unabhängig prüfen, vor allem die Korrekturen der Sicherheitsbefunde S1–S3 (`87fdf40`, noch ohne zweite Prüfung), `WriteQueue`, die Schlüsselrotation und die Rücksicherungsanleitung.
3. Befunde mit Einstufung melden; nichts als bestanden werten, was nicht am echten Gerät beobachtet wurde.

**Grenzen:** kein Push, Tag, Release oder Produktivinstallation ohne Freigabe von Andreas. `~/.schullinux-signing/` nicht lesen, kopieren oder verwenden. Keine Passwörter, Schlüssel oder personenbezogenen Daten in Repository oder Protokolle. Änderungen an A erzeugen einen neuen Kandidaten.
