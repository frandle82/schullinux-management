# Implementierungsplan

Verbindliche Übersicht über offene und erledigte Aufgaben ab v0.9.1. Status: `[ ]` offen, `[x]` umgesetzt und **automatisch** geprüft, `[P]` praktisch am Gerät bestätigt (nur durch einen Menschen, Protokoll in [archiv/PRAXISABNAHME.md](archiv/PRAXISABNAHME.md)). Ein `[x]` ist keine Abnahme.

Je Phase ein lokaler Branch. Push, Tag, Release und Installation nur nach ausdrücklicher Freigabe.

## Phase 1 – Stabilisierung und Datensicherheit (0.9.2)

Branch `feat/v0.9.2-stabilisierung`, Ausgang `5dec567` (0.9.1).

### Befunde aus der Quellcodeanalyse
| Nr | Befund | Folge |
| --- | --- | --- |
| B1 | `profilctl reset` prüft nur `pgrep`, vor der Sperre; crontab, `at` und linger können Prozesse starten | Boot-Reset scheitert (LightDM startet nicht) oder Prozess läuft gegen die root-Schritte im Home; ein gerade laufender Abgleich (euid Schüler) lässt den Reset scheitern |
| B2 | Reset löscht `~/Abgabe` und den Austauschordner `abgabe/` | Nicht eingesammelte Abgaben gehen verloren, auch die der letzten Minute und Unterordner |
| B3 | Der Server verwirft Abgaben mit Umlauten, Klammern u. ä. im Namen ohne Rückmeldung | Lehrkraft hält die Abgabe für vollständig |
| B4 | Ein Fehler bei einer Datei verwirft alle bereits geholten Dateien des Geräts | Lücken im ZIP |
| L1 | Der Agent wartet 8 s auf den Sitzungs-Agenten, dessen Aushandlung bis etwa 12 s dauern darf | Verbindung wird getrennt, alle Bilder enden |
| L2 | Ein einzelner Fehler beim Verlängern beendet die Ansicht | Abbruch bei kurzem WLAN-Aussetzer |
| L3 | Zustand `disconnected` wird nicht behandelt; die Versuche zählen nach Erfolg weiter | Standbild oder Ende trotz wiederkehrendem Netz |
| L4 | Löschen eines Benutzers und Passwortänderung beenden dessen Live-Sitzungen nicht (Abmelden tat es bereits) | Bild läuft bis zum Ablauf der Verlängerung |

### Aufgaben
- [x] **P1.1** Profilreset (B1): Sperre zuerst; crontab, `at`-Aufträge und linger entfernen und dauerhaft verweigern; Restprozesse beenden, bevor etwas geschrieben wird; Reset vor cron, atd und Anmeldungen. Manueller Reset bei angemeldetem Schüler weiterhin verweigert.
- [x] **P1.2** Abgaben sichern (B2): vor dem Reset `~/Abgabe` und `abgabe/` nach `/var/lib/schulprofil/abgaben/<Zeit>/` (root, 0700) verschieben; scheitert das, wird nichts gelöscht. 14 Tage Aufbewahrung, Löschung protokolliert (Entscheidung Andreas, 2026-12-16). Befehl zum Auflisten und Zurückholen in den Austauschordner.
- [x] **P1.3** Einsammeln (B3, B4): Unicode-Namen zulassen, nicht holbare Namen je Gerät melden, Teilergebnisse ins ZIP.
- [x] **P1.4** Liveansicht stabilisieren (L1–L4).
- [x] **P1.5** SFTP-Synchronisation unabhängig prüfen; Befunde beheben.
- [x] **P1.6** Regressionstests; Sicherheits- und QA-Prüfung.
- [x] **P1.7** Abnahmekriterien, Status, Roadmap, Handover, Änderungsprotokoll, Version 0.9.2.

### Prüfergebnis
Unabhängige Sicherheits- und QA-Prüfung: kein kritischer oder hoher Befund; die mittleren (volle Platte, hängender Boot-Reset, hängendes Einsammeln, Dateisystemprüfung, Upgrade-Anleitung) sind behoben. Offene niedrige Punkte in CURRENT_STATE.md. Ablauf der Abnahme: archiv/PRAXISABNAHME.md, Abschnitt P1 (noch offen).

### Abnahmekriterien (praktisch)
- Schüler mit `crontab` (@reboot), `at`-Auftrag und linger: Neustart → LightDM erscheint, kein Schülerprozess, Profil zurückgesetzt.
- Datei in `~/Abgabe` (auch mit Umlaut, in Unterordner), sofort Neustart → Datei in der Sicherung, nach `zurueckholen` im Dashboard einsammelbar; der nächste Schüler sieht sie nicht.
- Sicherung nicht möglich (Platte voll) → Home bleibt unverändert, Meldung im Journal.
- Liveansicht 10 min am iPad; WLAN 10 s aus → Bild kommt ohne Neuöffnen wieder; Abmelden beendet Hinweis am Client binnen 5 s.

## Phase 2 – Live-Dashboard (0.10.0)
- [x] P2.1 Vertrag: Modus `vorschau` neben `ansehen`, Fähigkeit `preview`, Grenzen je Lehrkraft und Gerät.
- [x] P2.2 Sitzungs-Agent: sparsames Profil, adaptive Auflösung und Bildrate, Einzelansicht hat Vorrang.
- [x] P2.3 Server: Sitzungsregeln, Vorrang, Audit.
- [x] P2.4 Dashboard (REA): höchstens 4 Kartenströme, Pause für unsichtbare Geräte und Tabs, Rückfall auf Veyon; Desktop und iPad.
- [x] P2.5 Automatische Tests und Lasttest-Szenarien.
- [x] P2.6 Sicherheits- und QA-Prüfung, Dokumentation.

Prüfung: Sicherheit und QA ohne kritische oder hohe Befunde; Befunde (Gerät deaktivieren, Startplätze, Ende der Verbindungsschleife, 403, 10-Minuten-Abbruch, Protokollflut) behoben. Offen (niedrig): Ein hängender Start blockiert die Meldeschleife des Agenten bis 15 s. Abnahme: archiv/PRAXISABNAHME.md P2 und LASTTEST.md.

## Phase 3 – Fernsteuerung (0.11.0)
- [x] P3.1 Bedrohungsmodell und Vertrag (Modus `steuern`, DataChannel, Zeit- und Gerätebindung).
- [x] P3.2 Client: Eingaben einspeisen, Prüfung jeder Nachricht, sichtbarer Hinweis, Tasten bei Ende loslassen.
- [x] P3.3 Server: Berechtigung, Begrenzung, Protokoll Beginn/Ende, Ende bei Abmeldung und Verbindungsverlust.
- [x] P3.4 Dashboard (REA): Maus, Tastatur, Touch-Bedienung iPad.
- [x] P3.5 Tests, unabhängige Sicherheitsprüfung, Abnahmekriterien.

Prüfung: Sicherheit ohne kritische oder hohe Befunde. Behoben: hängende Tasten nach Absturz, durch Text blockierte Wächter, ersetzbarer X-Fehlerbehandler, Strg+Alt+Entf. Offen (niedrig): Tastaturbelegung bei mehreren Layout-Gruppen, kein `XInitThreads`, ein Textstück mit sehr neuen Unicode-Zeichen kann ganz verworfen werden. Abnahme: archiv/PRAXISABNAHME.md P3 (offen).

## Phase 4 – Stabilisierung und Qualitätssicherung (0.11.1)
Branch `fix/v0.11.1-stabilisierung`, Ausgang `da95e92` (0.11.0 plus Dokumentation).
- [x] P4.1 Browsertest-Harness: Zeitgrenzen, Aufräumen, Diagnose, kein verdeckendes Wiederholen; 10 Läufe in Folge (`tests/browser_repeat.sh`).
- [x] P4.2 Fehlversuch-Sperre für Anmeldung und Passwortänderung; Tests für Sitzungsablauf und veraltetes CSRF-Token.
- [x] P4.3 Gerätekarte mit einheitlichen Angaben; Vollbild-Ersatz; Wiederaufnahme der Live-Ansicht.
- [x] P4.4 Updatepfade 0.11.0 → 0.11.1 samt Rollback und Rückstufungsschutz automatisch geprüft.
- [x] P4.5 Dokumentation bereinigt (Zustandsmatrix), Praxisabnahme: [archiv/PRAXISABNAHME_0.11.1.md](archiv/PRAXISABNAHME_0.11.1.md) (nicht ausgefüllt).

## Phase 5 – Agent-Aufträge statt Veyon (0.12.0)
Branch `feat/v0.12.0-agent-steuerung`, Ausgang 0.11.1.
- [x] P5.1 Vertrag [AGENT_JOBS.md](AGENT_JOBS.md): Aufträge, Rückmeldungen, Status, Betriebsarten.
- [x] P5.2 Server: Auftragsverwaltung, Betriebsarten, Katalog, API (backend-engineer).
- [x] P5.3 Client: Agent 0.6.0, Systemhelfer, Sitzungs-Agent (Sperren, Nachricht, Programm, URL), Installer mit Rückfall, Notfallfreigabe (deployment-engineer).
- [x] P5.4 Dashboard (REA): Ergebnisansicht, Bestätigungen, Katalog, Administration (frontend-engineer).
- [x] P5.5 Simulierter Lasttest, Sicherheitsprüfung, Dokumentation, Updatepfade.
- [ ] P5.6 Praxisabnahme mit Testclient ohne Veyon (archiv/PRAXISABNAHME_0.12.0.md), Last auf echter Hardware.

## Phase 6 – Server-Performance und Skalierung (0.15.0)
Ziel: 50 Clients und drei Lehrkräfte auf 4 Kernen und 4 GB RAM, ohne Funktions-, Sicherheits- oder Qualitätsverlust. Einzelheiten: PERFORMANCE_OPTIMIZATION.md.
- [x] P6.1 Bestandsaufnahme (Befunde P1–P10), reproduzierbare Messungen (`tools/loadtest_scale.py`, `tools/loadtest_tls.py`).
- [x] P6.2 SQLite WAL, weniger Verbindungen und Schreibvorgänge, ereignisbasierte Zustellung je Gerät, gemeinsame Pools, Übertragungsplätze.
- [x] P6.3 Optionaler asynchroner Agentenserver (`engine: async`), Kompatibilität mit registrierten Clients, kein Standard.
- [x] P6.4 Bereich „Systemzustand“ (`/api/system`, REA), Dokument SERVER_MONITORING.md.
- [x] P6.5 Installer-Dateiliste, Neuinstallation/Update/Rollback im Testmodus.
- [x] P6.6 Architektur- und Sicherheitsprüfung, Regressionstests (661 OK), simulierte Lasttests 10–200 Clients (LASTTEST_0.15.0.md).
- [ ] P6.7 Praxisabnahme auf echter Hardware, danach Entscheidung über Hardware-Mindestanforderungen und async als Standard (archiv/PRAXISABNAHME_0.15.0.md).
- [ ] P6.8 Zurückgestellt auf 0.16: persistente Agentenverbindung, ASGI, SSE.

## Phase 7 – Stabilisierung und persistenter Agentenkanal (0.15.1 / 0.16.0)
Ziel: zuverlässige und schnelle Agentenkommunikation bei weniger Serverlast (50 Clients, drei Lehrkräfte, 4 Kerne, 4 GB RAM), ohne Funktions-, Sicherheits- oder Bildqualitätsverlust; vollständig Veyon-freier Betrieb in `agent-only` bleibt erhalten; Präsentationsmodus bleibt zurückgestellt. Branch `fix/v0.15.1-stabilisierung` (Ausgang `ebbbde9`, 0.15.0), **nichts committet**.

**Entscheidung 0.15.1:** Ja, die Stabilisierung ist als eigene Version sinnvoll, weil sie weder Protokoll noch Datenbank noch das Agent-Paket berührt (Ausnahme: zwei Diagnosepunkte im Client-Setup, die nur das .deb betreffen) und sich allein zurückrollen lässt. Der Quellstand enthält beides; die Aufteilung in zwei Veröffentlichungen ist beim Commit möglich (Trennung nach den Abschnitten im CHANGELOG). Die Entscheidung über zwei Tags liegt bei Andreas.

### Stabilisierung (0.15.1)
- [x] **P7.1** Doppelte offene Agentenanfragen und Generationszähler (`agent_server.new_generation`, Test `test_aeltere_offene_meldung_stellt_nichts_zu_und_endet_sofort`).
- [x] **P7.2** Auftragsverlust bei Verbindungswechsel: Zurücklegen vor dem Senden (`settle`, `requeue_undelivered`).
- [x] **P7.3** Blockierende Datenbankoperationen im asynchronen Server: getrennte Pools für Abfragen, Schreibvorgänge, Dateien.
- [x] **P7.4** Abgleich der `update_keys` am Client (`schullinux-client-setup`, Code `update_keys_mismatch`, nie stille Übernahme).
- [x] **P7.5** Prozessdiagnose über `/proc` statt `pgrep -f` (Benutzer, Interpreter, Pfad, Besitzer der Datei).
- [x] **P7.6** Begrenzung der Registrierung je Adresse (`X-Real-IP` von Nginx, IPv6 je /64), Signierprozesse begrenzt, Protokoll gedrosselt mit Zählung.
- [x] **P7.7** Sichere Dateiübertragung: Prüfungsende sperrt trotz Einsammelfehler, atomare Verteilung, Upload ohne Reste, ZIP-Optimierung, Download mit `Range`.
- [x] **P7.8** Dateiübertragung (SICHERHEITSPRUEFUNG_0.16.0.md, Abschnitt C/F): Aufbewahrung 30/30/90 Tage (konfigurierbar, ohne Oberfläche), Mindestreserve, Überschreibschutz mit getrennten Verzeichnissen (Original/Arbeit/Abgabe), Prüfungsabschluss mit Manifest und Vollständigkeitsprüfung umgesetzt; **offen:** Praxisprüfung, Oberfläche (REA), Besitzer von Uploads (0.17.0).

### Persistenter Kanal (0.16.0)
- [x] **P7.9** Vergleich Langabfrage, HTTP-Keep-Alive, WebSocket mit `tools/loadtest_tls.py --transport` (LASTTEST_0.16.0.md). Ergebnis: WebSocket.
- [x] **P7.10** Server: `agent_channel.py` (Codec, Kanal, Registry), Einbindung in `agent_async.py`, Empfangsbestätigung (`apply_ack`), Widerruf, Ablösung, Ratenbegrenzung, Gegendruck, Sendefrist.
- [x] **P7.11** Agent 0.8.0: Kanal-Client mit Rückfall, dauerhaft gemerkte Auftrags-IDs, Empfangsbestätigung.
- [x] **P7.12** Neues signiertes Agentenpaket 0.8.0 und .deb (mit dem Entwicklungsschlüssel, siehe HANDOVER.md; Freigabe des Schlüssels durch Andreas offen).
- [x] **P7.13** Architektur- und Sicherheitsprüfung (SICHERHEITSPRUEFUNG_0.16.0.md), Befunde behoben oder dokumentiert.
- [ ] **P7.14** Zertifikatserneuerung der Clients: geprüft, **nicht vorhanden**, Entwurf liegt vor (SICHERHEITSPRUEFUNG_0.16.0.md, Abschnitt E), nicht implementiert (Zertifikate gelten 825 Tage). **Entscheidung Andreas: spätestens vor der Produktivfreigabe umzusetzen** (Ziel 0.17.0, Blocker).
- [ ] **P7.15** ASGI und Server-Sent Events: geprüft, nicht umgesetzt (kein nachgewiesener Nutzen, siehe PERFORMANCE_OPTIMIZATION.md und LASTTEST_0.16.0.md).
- [x] **P7.17** Release-Schlüssel: Übergang vom Entwicklungs- zum Release-Schlüssel am 24.12.2026 auf der Teststellung durchgeführt (PRAXISABNAHME_0.17.0.md, letzter Nachtrag).
- [ ] **P7.16** Praxisabnahme auf x86-64 und Raspberry Pi 5 (PRAXISABNAHME_0.16.0.md), danach Entscheidung über `async` + Kanal als Standard und über die Hardware-Mindestanforderungen.
- [ ] **P7.17** Dateiverwaltung: Übertragungswarteschlange mit Fortschritt und Wiederaufnahme von Uploads (asynchrones Auftragsmodell, Upload in Stücken) – für 0.17 vorgesehen; Download-Wiederaufnahme ist umgesetzt.

## 0.17.0 – Advanced File Management und Zertifikatslebenszyklus (Entwicklungsstand, Branch `feat/v0.17.0-dateiverwaltung`, Basis `049512f`)
Vertrag: [KONZEPT_0.17.0_ADVANCED_FILE_MANAGEMENT.md](KONZEPT_0.17.0_ADVANCED_FILE_MANAGEMENT.md) Abschnitt 8/9. VERSION bleibt 0.16.0. Thread-Server bleibt Standard (Entscheidung Andreas, 2026-12-19); Async/Kanal wird erst nach unabhängiger Abnahme durch Codex neu bewertet. Praktische Abnahme: Codex.

**Baseline (049512f, saubere Worktree-Kopie, macOS 27.2.1, Python 3.14.4, Node v26.7.0, LibreSSL 3.3.6, Chrome vorhanden):** `bash scripts/test.sh` Exit 0. Bestanden: 768 von 854 Python-Tests; übersprungen: 86 (47 „geerbt, kein Test des Kanals“, 39 „kein Test des Empfangs“; strukturelle Überspringungen geerbter Basisklassen, keine fehlenden Werkzeuge); fehlgeschlagen: 0; nicht ausgeführt: 0. Agentenpakete, `.deb`, Update-/Rollback-, Installations-, Wartungs-, Nginx-, Profilreset- und echter Chrome-Browsertest bestanden.

| Phase | Inhalt | Zuständig | Status |
| --- | --- | --- | --- |
| 0 | Branch, Worktrees, Baseline | Koordinator | erledigt |
| 1 | Architekturvertrag, Ursachenanalyse Zustellverzug (P0) | architecture-reviewer | erledigt (Konzept 8/9) |
| 2a | `storage.py`, `certlife.py`, zentrale Auth, Erneuerungsendpunkte | backend-engineer | erledigt |
| 2b | Agent 0.9.0 (Erneuerung, Zustellverzug), Abschluss-ID am Client | deployment-engineer | erledigt |
| 3 | `transfers.py`, `uploads.py`, `library.py`, `exams_close.py`, Aufbewahrung | backend-engineer | erledigt |
| 4 | Nginx-Route Chunk-Upload, Installer, Updater, Paketierung, Migration/Rollback | deployment-engineer | erledigt |
| 5 | Oberfläche (REA) | frontend-engineer | erledigt |
| 6 | Sicherheitsprüfung, Korrekturen, Nachprüfung | security-reviewer | erledigt |
| 7 | Lasttest 10/25/50/100/200 (Simulation), Release-/Rollback-Prüfung | qa-engineer, release-reviewer | erledigt |
| 8 | Dokumentation, Übergabe Codex, Abnahmekandidat (lokaler Commit, Patch, Archiv, SHA-256) | Koordinator | erledigt |

## 0.17.0 – Abschließende Stabilisierung (24.12.2026, `release/v0.17.0-rc`, Basis `e5267ff`)
`[x]` = umgesetzt und automatisch geprüft, nicht praktisch abgenommen.
- [x] C17-037: faire Schreibreihenfolge, fsync beim Ein-Anfrage-Upload. [ ] Nachweis auf ext4/Zielhardware.
- [x] C17-045: Werkzeug, Sperren, Workflow-Gate, Anleitung; Signieren durch Andreas und Schlüsselwechsel auf der Teststellung. [ ] Wechsel auf die Reserve erproben.
- [x] Release-Kandidat mit Übergabe. [ ] Unabhängige Prüfung durch Codex.
- [x] Vergleich Thread-/Async-Server (simuliert, ASYNC_SERVER.md). Standard unverändert.
- [x] Menü neu gruppiert (REA). [ ] Safari, iPad, Firefox mit neuem Menü.
- [x] Veyon-Altcode entfernt. [ ] Praxisprüfung Update eines Bestands; Entscheidung zu Agentenanweisungen.
- [x] Roadmap, Plan, Sicherheitsbericht, Zustandsmatrix konsolidiert.
- [x] Hardwareanforderungen bewertet: unverändert.
- [x] Vollständige automatisierte Regression.
