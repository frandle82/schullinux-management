# Implementierungsplan

Verbindliche Übersicht über offene und erledigte Aufgaben ab v0.9.1. Status: `[ ]` offen, `[x]` umgesetzt und **automatisch** geprüft, `[P]` praktisch am Gerät bestätigt (nur durch einen Menschen, Protokoll in [PRAXISABNAHME.md](PRAXISABNAHME.md)). Ein `[x]` ist keine Abnahme.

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
Unabhängige Sicherheits- und QA-Prüfung: kein kritischer oder hoher Befund; die mittleren (volle Platte, hängender Boot-Reset, hängendes Einsammeln, Dateisystemprüfung, Upgrade-Anleitung) sind behoben. Offene niedrige Punkte in CURRENT_STATE.md. Ablauf der Abnahme: PRAXISABNAHME.md, Abschnitt P1 (noch offen).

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

Prüfung: Sicherheit und QA ohne kritische oder hohe Befunde; Befunde (Gerät deaktivieren, Startplätze, Ende der Verbindungsschleife, 403, 10-Minuten-Abbruch, Protokollflut) behoben. Offen (niedrig): Ein hängender Start blockiert die Meldeschleife des Agenten bis 15 s. Abnahme: PRAXISABNAHME.md P2 und LASTTEST.md.

## Phase 3 – Fernsteuerung (0.11.0)
- [x] P3.1 Bedrohungsmodell und Vertrag (Modus `steuern`, DataChannel, Zeit- und Gerätebindung).
- [x] P3.2 Client: Eingaben einspeisen, Prüfung jeder Nachricht, sichtbarer Hinweis, Tasten bei Ende loslassen.
- [x] P3.3 Server: Berechtigung, Begrenzung, Protokoll Beginn/Ende, Ende bei Abmeldung und Verbindungsverlust.
- [x] P3.4 Dashboard (REA): Maus, Tastatur, Touch-Bedienung iPad.
- [x] P3.5 Tests, unabhängige Sicherheitsprüfung, Abnahmekriterien.

Prüfung: Sicherheit ohne kritische oder hohe Befunde. Behoben: hängende Tasten nach Absturz, durch Text blockierte Wächter, ersetzbarer X-Fehlerbehandler, Strg+Alt+Entf. Offen (niedrig): Tastaturbelegung bei mehreren Layout-Gruppen, kein `XInitThreads`, ein Textstück mit sehr neuen Unicode-Zeichen kann ganz verworfen werden. Abnahme: PRAXISABNAHME.md P3 (offen).

## Phase 4 – Stabilisierung und Qualitätssicherung (0.11.1)
Branch `fix/v0.11.1-stabilisierung`, Ausgang `da95e92` (0.11.0 plus Dokumentation).
- [x] P4.1 Browsertest-Harness: Zeitgrenzen, Aufräumen, Diagnose, kein verdeckendes Wiederholen; 10 Läufe in Folge (`tests/browser_repeat.sh`).
- [x] P4.2 Fehlversuch-Sperre für Anmeldung und Passwortänderung; Tests für Sitzungsablauf und veraltetes CSRF-Token.
- [x] P4.3 Gerätekarte mit einheitlichen Angaben; Vollbild-Ersatz; Wiederaufnahme der Live-Ansicht.
- [x] P4.4 Updatepfade 0.11.0 → 0.11.1 samt Rollback und Rückstufungsschutz automatisch geprüft.
- [x] P4.5 Dokumentation bereinigt (Zustandsmatrix), Praxisabnahme: [PRAXISABNAHME_0.11.1.md](PRAXISABNAHME_0.11.1.md) (nicht ausgefüllt).

## Phase 5 – Agent-Aufträge statt Veyon (0.12.0)
Branch `feat/v0.12.0-agent-steuerung`, Ausgang 0.11.1.
- [x] P5.1 Vertrag [AGENT_JOBS.md](AGENT_JOBS.md): Aufträge, Rückmeldungen, Status, Betriebsarten.
- [x] P5.2 Server: Auftragsverwaltung, Betriebsarten, Katalog, API (backend-engineer).
- [x] P5.3 Client: Agent 0.6.0, Systemhelfer, Sitzungs-Agent (Sperren, Nachricht, Programm, URL), Installer mit Rückfall, Notfallfreigabe (deployment-engineer).
- [x] P5.4 Dashboard (REA): Ergebnisansicht, Bestätigungen, Katalog, Administration (frontend-engineer).
- [x] P5.5 Simulierter Lasttest, Sicherheitsprüfung, Dokumentation, Updatepfade.
- [ ] P5.6 Praxisabnahme mit Testclient ohne Veyon (PRAXISABNAHME_0.12.0.md), Last auf echter Hardware.

## Phase 6 – Server-Performance und Skalierung (0.15.0)
Ziel: 50 Clients und drei Lehrkräfte auf 4 Kernen und 4 GB RAM, ohne Funktions-, Sicherheits- oder Qualitätsverlust. Einzelheiten: PERFORMANCE_OPTIMIZATION.md.
- [x] P6.1 Bestandsaufnahme (Befunde P1–P10), reproduzierbare Messungen (`tools/loadtest_scale.py`, `tools/loadtest_tls.py`).
- [x] P6.2 SQLite WAL, weniger Verbindungen und Schreibvorgänge, ereignisbasierte Zustellung je Gerät, gemeinsame Pools, Übertragungsplätze.
- [x] P6.3 Optionaler asynchroner Agentenserver (`engine: async`), Kompatibilität mit registrierten Clients, kein Standard.
- [x] P6.4 Bereich „Systemzustand“ (`/api/system`, REA), Dokument SERVER_MONITORING.md.
- [x] P6.5 Installer-Dateiliste, Neuinstallation/Update/Rollback im Testmodus.
- [x] P6.6 Architektur- und Sicherheitsprüfung, Regressionstests (661 OK), simulierte Lasttests 10–200 Clients (LASTTEST_0.15.0.md).
- [ ] P6.7 Praxisabnahme auf echter Hardware, danach Entscheidung über Hardware-Mindestanforderungen und async als Standard (PRAXISABNAHME_0.15.0.md).
- [ ] P6.8 Zurückgestellt auf 0.16: persistente Agentenverbindung, ASGI, SSE.
