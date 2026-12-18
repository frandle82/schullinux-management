# Übergabe

## Verbindlicher Sitzungsstart
Vor der ersten fachlichen Anfrage die Skill-Prüfung gemäß `docs/SKILL_PREFLIGHT.md` durchführen. REA ist für UI-Arbeit verbindlich; ohne verifizierten Original-Skill keine UI-Implementierung. Fehlende Skills und Installationsbedarf ausdrücklich melden.
Start: Repository und Branch prüfen, AGENTS.md lesen, docs/CURRENT_STATE.md und ROADMAP.md abgleichen. Keine Installation oder Veröffentlichung ohne Freigabe.

## Nächster Schritt
0.15.0 (Server-Performance, Branch `feat/v0.15.0-performance`, Pull Request #42, **nicht veröffentlicht, kein Tag**): Quellcode, Tests (661 OK) und simulierte Lasttests fertig; `VERSION` bleibt 0.14.2 bis `/prepare-release`. Offen: Praxisabnahme (PRAXISABNAHME_0.15.0.md), Entscheidung zu Nginx `X-Accel`, Praxismessung vor einer Senkung der Hardware-Mindestanforderungen. Neue Konfiguration in `agent.json`: `engine`, `max_connections`, `per_address`; Datenbank läuft im WAL-Modus (Sicherung per `sqlite3 … ".backup"`, nicht per Dateikopie im laufenden Betrieb).

0.14.0 (Geräteeinrichtung, Branch `feat/v0.14.0-client-onboarding`, **nichts committet, kein Tag, kein Release**): Phase 1 der Releasevorbereitung ist technisch erledigt. Offen und freigabepflichtig: Commit, Push, Pull Request, Tag `v0.14.0`, Veröffentlichung über `.github/workflows/publish.yml`. Das Client-Paket `agent-packages/client/schullinux-client_0.14.0_all.deb` wurde mit dem Entwicklungsschlüssel `~/.schullinux-signing/update-signing.key` signiert (HANDOVER-Regel unten); vor einem Release entscheidet Andreas, ob dieser Schlüssel dafür gelten soll. Praktische Abnahme: PRAXISABNAHME_0.14.0.md (GTK-Programm bisher nie ausgeführt). Konzept und Lücken: docs/ONBOARDING.md, Anleitungen: docs/ANLEITUNGEN_0.14.0.md.

0.13.2 (Testversion; 0.13.1 behob Screenshot-/Live-Fehler und Neuregistrierung, 0.13.2 die Sicherheitsbefunde N1–N4, N8, B1–B4) abnehmen: PRAXISABNAHME_0.13.0.md. Signaturschlüssel: privat nur auf dem Entwicklungsgerät (`~/.schullinux-signing/update-signing.key`, Sicherung durch Andreas nötig; Verlust erzwingt die Neuinstallation der Clients, UPDATE_SECURITY.md). Neues Agent-Paket: Version in `client/schullinux-agent` erhöhen, `python3 tools/agentpkg.py build` und `deb`, committen. Die Aufgaben davor siehe unten.

0.11.1 und 0.12.0 (Testversionen) auf dem Testserver abnehmen (PRAXISABNAHME_0.11.1.md, PRAXISABNAHME_0.12.0.md mit einem Testclient ohne Veyon); Updates sind eigene Freigaben (`sudo schullinux-update v0.12.0`, danach Clients nach CLIENT_UPDATE.md). Notfallfreigabe von Sperren am Client: `sudo schullinux-unlock`. Aufgabenstand: IMPLEMENTATION_PLAN.md, Zustandsmatrix: CURRENT_STATE.md.

Entscheidungen (Andreas, 2026-12-16): gesicherte Abgaben werden nach 14 Tagen automatisch gelöscht. Entwicklungsauftrag 2026-12-17: 0.11.1 und 0.12.0 sind einschließlich Branches, Pull Requests, Tags und GitHub-Testreleases freigegeben; keine Installation auf Schulserver oder Schülerclients.

## Stand Wartung
Der Wartungskanal ist an einem Testclient praktisch abgenommen (siehe docs/CURRENT_STATE.md). Offen: weitere Clients mit `deployment/server/maintenance-add-client.sh` einrichten (erst an einem Client erproben). Der Server-Checkout unter `/opt/schullinux-repository` ist veraltet (v0.2.0) und enthält die Wartungsskripte nicht; sie kommen aus dem Repository-Stand oder von `/opt/schullinux/client/`.
## Agentenkoordination
Verbindliche Aufgabenverteilung, Modellwahl, Dateiverantwortung, Parallelisierung und Review-Gates: `docs/AGENT_ROUTING.md`. Keine parallelen Schreibzugriffe auf dieselbe Datei.

## Notzugang bei gesperrter Anmeldung (ab 0.11.1)
Die Sperre nach 5 Fehlversuchen gilt je Benutzername und nur im Speicher. Sie hebt sich nach 5 Minuten auf; sofort hilft `systemctl restart schullinux` (bestehende Sitzungen laufen weiter) oder die Anmeldung mit einem anderen Administratorkonto. Weil Nginx die Client-Adresse nicht weiterreicht, kann jemand mit Netzzugang bekannte Konten kurz sperren; eine Begrenzung je Adresse (`X-Real-IP`, `limit_req` in Nginx) ist vor der Produktivfreigabe zu entscheiden.

## Stand 0.15.1 (Vorbereitung, 18.12.2026)
Getrennt von 0.16.0 vorbereitet (Ausgang `ebbbde9`, nichts committet, `VERSION` bleibt 0.15.0): Stabilisierung des Servers (Generationszähler, Zurücklegen nicht zugestellter Aufträge, getrennte Pools im asynchronen Server, Registrierungsbegrenzung je Adresse mit vertrauenswürdigem Proxy, atomare Verteilung, Prüfungsende sperrt trotz Einsammelfehler), Nginx-Ergänzung `X-Real-IP` automatisiert (`deployment/server/nginx-real-ip.sh`, aufgerufen von `scripts/update.sh`), Release-Schlüsselsperren in `tools/agentpkg.py`, Browsertest ohne Browser = nicht bestanden. Befunde und Restrisiken: `docs/SICHERHEITSPRUEFUNG_0.15.1.md`. Client-Korrekturen wirken erst mit neuem Client-Paket (.deb bei `/prepare-release`). Agent-Paket bleibt 0.7.2, Datenbank unverändert.
