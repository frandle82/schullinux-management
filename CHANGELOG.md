# Änderungsprotokoll

## v0.17.0

**Testversion, keine Produktivfreigabe.** Die praktische Abnahme ist nicht vollständig (Urteil BLOCKIERT, `docs/PRAXISABNAHME_0.17.0.md`). Offen und bis zum Ende von 0.20 zurückgestellt: Lasttest und Datenbanksperren (C17-037) auf Zielhardware, weitere praktische Pflichtnachweise (`docs/ROADMAP.md`).

**Achtung, neuer Signaturschlüssel:** Geräte, die nur dem Entwicklungsschlüssel früherer Versionen vertrauen (bis 0.16.0), lehnen die Agent-Pakete dieser Version ab. Sie brauchen am Gerät das neue `.deb` und `sudo schullinux-client-setup --migrate` (`docs/UPDATE_SECURITY.md`).

### Stabilisierung (24.12.2026, Zweig `release/v0.17.0-rc`)
**Achtung beim Update:** Geräte ohne registrierten Agenten sind danach nicht mehr steuerbar; ohne wirksame `/etc/schullinux/agent.json` gibt es keine Gerätesteuerung.

- **Entfernt:** Veyon-Anbindung (WebAPI, Betriebsarten `agent-first`/`legacy`, „Mit Veyon wiederholen“, Standbild-Rückfall), Präsentationsmodus (ohne Ersatz) und freier Programmaufruf (nur noch Katalog). Vorhandene Veyon-Installationen und Daten bleiben unangetastet.
- **Menü:** Gruppen Unterricht, Verwaltung, System; auf schmalen Fenstern Menüknopf (C17-016). „Steuerung“ heißt „Programme“.
- **Datenbanksperren (C17-037):** Schreibvorgänge des Dienstes kommen der Reihe nach an die Sperre; `synchronous=FULL` und alle `fsync` unverändert. Nachweis nur mit künstlich verzögertem Commit, Zielhardware offen.
- **Datensicherheit (C17-057):** Der Ein-Anfrage-Upload wird vor der Buchung auf den Datenträger geschrieben.
- **Prüfungsende (C17-054):** Nicht gesperrte und noch nicht bestätigte Geräte werden genannt; das Protokoll zählt Sperrfehler.
- **Verbindungen (C17-055)** werden ab Python 3.13 wieder zuverlässig geschlossen; die Update-Warnung erkennt auch eine unwirksame `agent.json` (C17-056).
- **Release-Signierung vorbereitet (C17-045):** `tools/release_rotation.py` für Brücken- und Release-Pakete; `check|debcheck --release` und `publish.yml` lassen nur freigegebene Release-Schlüssel zu; das Server-Update entfernt nicht mehr ausgelieferte Prüfschlüssel.
- **Agent 0.9.16 (Brückenversion, C17-045):** Nur die Versionsnummer; das Paket verteilt den öffentlichen Release-Schlüssel an Testgeräte. Am 2026-12-24 auf beiden Testgeräten installiert.
- **Agent 0.9.17 (Release-Signatur, C17-045):** Nur die Versionsnummer; erstes mit dem Release-Schlüssel zu signierendes Paket, widerruft den Entwicklungsschlüssel. Am 2026-12-24 signiert.
- **Messwerkzeug:** simulierter Kanal-Client beantwortet das PING; Thread-/Async-Vergleich in `docs/ASYNC_SERVER.md`.

### Funktionsstand

**Advanced File Management und Lebenszyklus der Client-Zertifikate.** Entwicklung auf `feat/v0.17.0-dateiverwaltung` (Basis `049512f`); praktische Abnahme durch Codex (docs/UEBERGABE_CODEX_0.17.0.md). Der Thread-Server bleibt Standard (docs/ASYNC_SERVER.md).

- **Update-Sicherungen (C17-053):** `update.sh` behält nach erfolgreichem Update nur die zwei neuesten eigenen Sicherungen, prüft vor dem Kopieren den freien Platz und entfernt unvollständige Sicherungen.
- **Setup-Paket:** Auf `/setup` den Code eingeben, das Paket laden, doppelklicken. Der Computer richtet sich ohne Terminal und ohne Fingerabdruck selbst ein; dasselbe Paket repariert. Voraussetzung: Installationspaket neu gebaut.
- **Assistent:** vier statt fünf Schritte. In Schritt 3 wird zuerst der Code erzeugt, dann folgen Adresse, Code und Installation in der Reihenfolge der Handgriffe.
- **Veraltetes Profilwerkzeug:** Das Setup-Paket ersetzt ein vorhandenes altes `schulprofil` selbst (Schüler abgemeldet, vorherige Fassung unter `/var/lib/schulprofil/vorher-…`). Ob der Reset ein- oder ausgeschaltet ist, bleibt unverändert; ohne vorhandenes Werkzeug wird nichts installiert.
- **Diagnose:** Fehlender `import stat` im Einrichtungsprogramm behoben (Abbruch bei installiertem Sitzungs-Agenten). Der Registrierungscode ist bei der Eingabe im Terminal sichtbar.
- **Einrichtung über den Fingerabdruck:** Die Schulkonfiguration wird jetzt auch dann gespeichert (nur vom Server mit genau diesem Zertifikat), sodass „Reparieren“ danach nicht mehr abbricht. Bereits so registrierte Clients: `--repair --fingerprint <Wert>`. Der Einrichtungsassistent zeigt Fingerabdruck und Download der Schulkonfiguration in Schritt 3 und 4.
- **Upload-Antworten (C17-050, C17-051):** Ein abgelehnter Abschnitt wird vor der Antwort zu Ende gelesen (statt 502 von Nginx kommt 409/429); die Teildatei abgelaufener Sitzungen wird sofort gelöscht.
- **Agent 0.9.15 (C17-052):** Der Root-Helfer endet ohne Fehler, wenn der Aufrufer die Verbindung schon geschlossen hat.
- **Automatische Zertifikatserneuerung (P0):** `certlife.py`, Tabelle `agent_certs`, zentrale Prüfung `certlife.authenticate` in allen Authentifizierungspfaden, zweiphasiger Wechsel (`/v1/renew`, `/v1/renew/confirm`) mit Schlüsselbesitz-Gegenbeweis, 60 Tage Fenster, Widerruf erfasst alle Zertifikate und beendet offene Kanäle, abgelaufene Zertifikate nur über Registrierungscode. Agent 0.9.0 (Agent 0.8.0 bleibt kompatibel ohne Erneuerung). CERTIFICATE_LIFECYCLE.md.
- **Asynchrone Dateiübertragung (P0):** dauerhafte Auftragswarteschlange (`transfers.py`), HTTP 202, unveränderliche Zielgeräte, vier Plätze (einer für Prüfungsabschlüsse), Prioritäten, Abbruch, gezieltes Wiederholen, `unknown` nach Neustart ohne stille Wiederholung. FILE_TRANSFER.md.
- **Upload in Stücken (P1):** `uploads.py`, 8-MiB-Abschnitte mit `Content-Range`, Offsetabfrage, Wiederaufnahme, SHA-256 über die ganze Datei, atomare Übernahme, 24-h-Bereinigung, Limits; routenspezifische Nginx-Anpassung (`deployment/server/nginx-uploads.sh`).
- **Speicher (P0/P1):** `storage.py` mit transaktionssicherer gemeinsamer Reservierung, Quoten, Mindestreserve (10 %, mindestens 2 GiB), HTTP 507, Abgleich nach Fehlern und Neustarts, Löschprotokoll.
- **Prüfungsabschluss (P0):** servergenerierte Abschluss-ID (`exams_close.py`) statt Zeitvergleich, Sperre unabhängig von Übertragungsplätzen, Ergebnis je Gerät (vollständig/unvollständig/unverifiziert/fehlerhaft), erneutes Einsammeln, ausdrückliche Archivierungsbestätigung, keine Löschung unbestätigter Prüfungsabgaben. API_VERTRAG_PRUEFUNGSABSCHLUSS.md.
- **Adresswechsel (C17-034):** Vor einer ungefragten Zustellung prüft der Agentenkanal nach 5 s Stille mit einem PING, ob der Client noch antwortet (3 s Frist). Ohne Antwort wird der Kanal verworfen; der Auftrag bleibt `pending` und wird über die neue Verbindung zugestellt, statt nach 90 s `unknown` zu werden. Die feste Adresse für Einsammeln/Verteilen ist in `docs/FILE_TRANSFER.md` dokumentiert (C17-035).
- **CSP-Verstoß im Dashboard (C17-042):** Das Eingabefeld „Gleichzeitig“ der Agentenverwaltung trug ein Inline-`style`-Attribut, das die eigene Content-Security-Policy (`style-src 'self'`) blockiert und bei jedem Laden eine Konsolenmeldung auslöste. Ersetzt durch die Klasse `au-narrow`; ein Test stellt sicher, dass `index.html` keine Inline-Stile enthält.
- **Agent 0.9.8 (C17-029):** Bildschirm- und Eingabesperre werden vor der Übergabe an den Sitzungs-Agenten festgehalten. Bricht der Agent vor der Antwort ab, hält er die Sperre nach dem Neustart, ohne „unterbrochen“ zu melden.
- **Agent 0.9.12 (C17-030):** Auch bei ganz voller Platte meldet der Updater `space` für den laufenden Auftrag; er überschreibt dafür die vorhandene Statusdatei. 0.9.10 und 0.9.11 waren Wegwerfpakete für die Prüfung.\n- **Agent 0.9.9 (C17-030):** Ist der Datenträger beim Update voll, meldet der Updater den Code `space` statt `failed` mit Systemmeldung. Wirksam ab dem Update nach 0.9.9.
- **Upload nach Verbindungsabbruch (C17-015):** Läuft der alte Abschnitt noch, antwortet der Server mit 429 `upload_busy` statt 409 `state`; der Browser wiederholt dann, statt den Upload zu verwerfen.\n- **Paketprüfung (C17-046):** `agentpkg.py check` meldet ein beschädigtes Paket als Fehler statt mit Traceback abzubrechen.\n- **Upload bei verstummtem Client:** Läuft ein Abschnitt in den Lese-Timeout oder bricht die Verbindung, gilt er als unvollständig (400), statt mit Traceback und 500 zu enden.\n- **Umlaute in verteilten Dateinamen (C17-027):** Hochgeladene und aus der Bibliothek verteilte Dateien behalten Umlaute, Klammern, `+` und `,`.\n- **Release-Prüfung (C17-047):** `check --release` weist bei nicht mehr prüfbaren Altpaketen auf das Entfernen hin.\n- **Zustand nach Serverneustart (C17-025):** Die Gerätezeilen eines unterbrochenen Prüfungsabschlusses stehen auf `unknown` statt auf `fetched`.\n- **Alter Erneuerungsfehler (C17-023):** Die Geräteverwaltung zeigt einen gescheiterten Erneuerungsantrag nur noch, wenn er jünger ist als das aktive Zertifikat.\n- **Favicon (C17-018):** `/favicon.ico` antwortet mit 204 statt 404; ein eigenes Symbol gibt es nicht.\n- **Widerruf bleibt am Server bestehen (C17-031):** Widerrufene Signaturschlüssel stehen dauerhaft in der Tabelle `agent_revoked_keys`. Sie gelten auch, wenn das widerrufende Paket aus `agent-packages` entfernt wird; ein widerrufener Schlüssel kann selbst nichts widerrufen.
- **Hinweis zu festen Adressen (C17-035):** Der Gerätedialog erklärt unter „Hostname oder IP-Adresse“, dass Einsammeln und Verteilen genau diese Adresse nutzen und eine feste Adresse oder ein stabiler Name nötig ist. In der Abgabenübersicht eines Prüfungsabschlusses nennt ein Hinweis die Geräte mit Verbindungsfehler (Connection closed, Zeitüberschreitung, nicht mehr abgerufen), verweist auf die eingetragene Adresse und darauf, dass die Abgaben auf dem Gerät bleiben. Scheitert das Beenden auf allen Geräten (HTTP 502), nennt der Dialog „Prüfung beenden“ zusätzlich die häufige Ursache (Gerät unter der eingetragenen Adresse nicht erreichbar).
- **Datenbanksperre (C17-037, Diagnose und Entlastung):** Die Auftragsliste (`GET /api/jobs`) und die Statusabfrage zur Wiederholung rufen `sweep()` nur noch auf, wenn es etwas zu ändern gibt (`agent_server.sweep_needed`, lesend); bisher nahm jeder Abruf die Schreibsperre. Jeder Schreibvorgang, der länger als 1 s auf die Sperre wartet oder an ihr scheitert, wird mit Wartezeit, Anweisungsanfang (ohne Parameter), aufrufender Stelle und Thread protokolliert (`SCHULLINUX_LOCK_WAIT_LOG`, 0 schaltet ab). Zusätzlich wird protokolliert, wie lange eine Verbindung die Schreibsperre hält, davon Commit-Zeit und Rechenzeit des Threads („Datenbanksperre gehalten“). Messung auf der Laptop-VM: Die Haltezeit besteht fast vollständig aus dem Commit (bis 13 s bei 0,00 s Rechenzeit), also aus Wartezeit auf den Datenträger (`fsync`) unter gleichzeitigen Uploads. Tests `tests/test_lock_diagnostics.py`.
- **Upload-Abschnitte begrenzt (C17-037):** Höchstens `SCHULLINUX_UPLOAD_WRITERS` (Standard 2) Upload-Abschnitte schreiben gleichzeitig (`app.upload_writer`, zusätzlich zu den Übertragungsplätzen); weitere warten bis zu 8 s, danach 429 wie bisher. Jeder Abschnitt endet mit `fsync`; mehrere zugleich stauten die Datenbank-Commits auf demselben Datenträger. Tests in `tests/test_transfers.py`. Gemessen auf der Laptop-VM (ein Lauf): Haltezeiten über 1 s 6 statt 15–19, geschlossene Agentenkanäle 10 statt 18–37, HTTP 500 und `database is locked` nicht beseitigt (5 bzw. 7 statt 6–11 bzw. 9–14).
- **Dashboard (C17-038, C17-040):** Die Versionsangabe in der Seitenleiste kommt von `/api/health` statt fest „0.15.0“ aus dem HTML; der Hinweis an Prüflinge nennt nicht erreichte Geräte beim Namen („Hinweis an 1 von 2 Geräten übergeben. Nicht erreicht: …“). Tests: `test_dashboard_brand_has_no_hardcoded_version`, Browsertest `noteMissed`/`brandVersion`.
- **Nachricht mit Bestätigung (C17-039):** Eine angezeigte, nach 10 Minuten nicht bestätigte Nachricht endet als `success` mit `unconfirmed: true` („angezeigt, nicht bestätigt“) statt als `unknown`; ein späterer Klick setzt `unconfirmed` zurück und trägt `ack_at` ein. Andere laufende Aufträge ohne Ergebnis werden weiter `unknown`. Tests: `tests/test_jobs.py`, Browsertest.
- **Materialbibliothek (P1):** `library.py`, Versionen, Suche, Quoten 20/5 GiB, Besitzerrechte, Integritätsprüfung, Verteilung. MATERIAL_LIBRARY.md.
- **Oberfläche (REA):** Dateiverwaltung mit Übertragungen, Materialbibliothek, Abgaben; Prüfungsübersicht; Systemzustand (Kanäle, Übertragungen, Speicher, Zertifikate); Zertifikatsstatus je Gerät; Verwaltung „Speicher und Aufbewahrung“.
- **P0 Zustellverzug 107 s (0.16.0, Szenario 7):** Ursache laut Quellcode: Sitzungsfähigkeiten werden erst mit der dritten Meldung gemeldet (2 × 25 s); Korrektur im Agent 0.9.0 mit Regressionstest. Praktische Bestätigung offen.
- **Agent 0.9.1 (Korrekturen aus der Praxisabnahme, mit Entwicklungsschlüssel signiert, Testartefakt):** C17-007 Zustellzeit bei Kanalaufträgen erst nach Empfangsbestätigung (Server) und Schülersitzung auch unter `ProtectHome` erkennen (schnellerer Start der Fähigkeitsmeldung); C17-005 Wiederherstellungsauftrag mit `restored` gilt als Erfolg (Server); C17-011 Updatezustand nach gescheiterter Übergabe nachführen, weitere Aufträge werden angenommen; C17-008 Eingabesperre beendet einen aktiven Bildschirmschoner und meldet einen gehaltenen Grab. Das Installationspaket 0.16.0 wurde neu gebaut, damit es mit `client/` übereinstimmt. Praxisnachweis im Rollout über den Server steht aus.
- **Agent 0.9.2 (C17-014):** Der Sitzungsagent erkennt, dass seine Programmdatei durch ein Update, eine Wiederherstellung oder von Hand ersetzt wurde, und startet im Leerlauf (keine Vorschau, Ansicht, Fernsteuerung oder Bildschirm-/Eingabesperre) mit dem neuen Stand neu (Prüfung alle 30 s, Endekennung 75, der Aufseher zählt höchstens fünf Neustarts je zehn Minuten). Bisher führte er bis zur nächsten Anmeldung den alten Code aus. Wirkt erst für Sitzungen, die mit 0.9.2 gestartet wurden: Die erste Sitzung nach dem Update auf 0.9.2 braucht noch eine Neuanmeldung.
- **C17-009 (Server):** Konnte am Prüfungsende kein Gerät eingesammelt werden, entsteht kein leeres Archiv mehr. Der Abschluss gilt als gescheitert, die Prüfung bleibt `running` und kann erneut beendet werden. Ein erreichtes Gerät mit leerem Abgabeordner zählt als eingesammelt.
- **C17-010 (Server, Installation):** Der Verbindungsstatus liest Schlüsseldatei und `known_hosts` mit den Rechten des Dienstes; gesperrte Dateien gelten nicht mehr als bereit; der Dialog „Prüfung beenden“ warnt dann vor dem Einsammeln. `transfer-key.sh` warnt, wenn eine beibehaltene `transfer.json` auf fehlende oder unlesbare Dateien zeigt.
- **C17-020 (Server):** Ein nach einem Serverausfall nachgeholtes automatisches Prüfungsende wartet, bis sich die Agenten der Prüfungsgeräte mit ihren Fähigkeiten zurückgemeldet haben (höchstens 330 s nach dem Dienststart und nie über das Nachholfenster von 15 Minuten hinaus). Bisher gingen Nachricht und Sperre ins Leere.
- **Agent 0.9.3 (C17-019):** Wird der Sitzungsagent beendet, während eine Bildschirm- oder Eingabesperre läuft, verhängt der Root-Agent sie über den neu gestarteten Sitzungsagenten mit der Restdauer erneut (Prüfung alle 3 s, auch nach Neustart des Root-Agenten). Entsperren, Abmelden, Neustart, Herunterfahren durch die Lehrkraft und `schullinux-unlock` beenden das. Nicht abgedeckt: Wird auch der Aufseher beendet, gibt es bis zur nächsten Anmeldung keinen Sitzungsagenten; die Lehrkraft wird über den Abbruch nicht gesondert benachrichtigt.
- **Agent 0.9.4 (C17-022):** Der Sitzungsagent prüft unter X11 jede Sekunde, ob Sperrfenster und Hinweisfenster der Eingabesperre noch so da sind, wie er sie angelegt hat (sichtbar, direkt auf dem Bildschirm, den Monitor deckend, ohne fremde Form oder Transparenz). Sonst legt er sie neu an, bindet die Eingabe erneut und meldet die Sperre bis zur nächsten Prüfung nicht als aktiv. Der Root-Agent nimmt nach dem Nachverhängen nicht mehr selbst „gesperrt“ an, sondern fragt den Sitzungsagenten. Nicht abgedeckt: ein fremdes Fenster, das sich laufend über die Sperre hebt (sie wird jede Sekunde nach vorn geholt), und ein Programm, das die Fenster schneller verändert, als geprüft wird.
- **Agent 0.9.5 (Rest von C17-019):** Fehlt während einer Sperre 10 s lang der Sitzungsagent, startet ihn der Root-Helfer in der X11-Sitzung neu (Aktion `session-restart`), danach wird die Sperre wieder verhängt. Jede aufgehobene laufende Sperre wird als `lock_interrupted` gemeldet: Hinweis auf der Gerätekarte und in der Statuszeile sowie Protokolleintrag `sperre_unterbrochen`. Der Hinweis bleibt, bis die Sperre endet. Ein vom Schüler selbst geschriebenes Ersatzprogramm kann sich weiterhin als Sitzungsagent ausgeben.\n- **Agent 0.9.6:** Eine Unterbrechung, die erst nach dem Zusammenstellen der Meldung auffällt, wird mit der nächsten statt der übernächsten Meldung gesendet (am Gerät 45 s statt 18 s). Ein einzelner Eingriff ins Sperrfenster bleibt 10 s gemeldet, damit die Warnung nicht vom Abfragezeitpunkt abhängt.\n- **C17-024 (Server, Client-Paket, Profilreset):** Nach einem Neustart mit Profilreset galt ein leerer Abgabeordner als vollständige Abgabe. Der Reset vermerkt jetzt, wann er Abgaben weggesichert hat, der Abgleich nennt das als `reset_at` im Manifest, und der Server wertet ein Gerät mit Reset seit Prüfungsbeginn höchstens als „unvollständig“ (mit Hinweis auf die Sicherung), Clients ohne diese Angabe höchstens als „unverifiziert“. Clients brauchen den neuen Profilreset und Abgleich (kein zentrales Agentenupdate).
- **Agent 0.9.7 (C17-026):** Beim Prüfungsstart verschiebt jedes Gerät vorhandene Abgaben aus `~/Abgabe` und dem Austauschordner in eine nur für root lesbare Sicherung (`schulprofil zurueckholen`), damit sie nicht im Archiv der neuen Prüfung landen. Das geschieht auch, wenn dieselbe Klasse eine Prüfung erneut startet; `~/Arbeitsdateien` bleibt unberührt. Braucht Agent 0.9.7 und den aktualisierten Transfer-Installer; andernfalls steht auf der Prüfungskarte ein Hinweis.
- **Prüfungskarte (C17-028):** Im Agentenbetrieb meldet die Karte erreichte Geräte nicht mehr dauerhaft als „Beim Start nicht erreicht“. Solange der Nachrichtenauftrag offen ist, steht dort „Rückmeldung zur Startnachricht steht noch aus“; das Ergebnis wird nachgeladen. „Hinweis senden“ zählt offene Aufträge als übergeben statt als Fehlschlag.
- **Sammelarchive nach Stromausfall (C17-032):** Archive werden samt Verzeichniseintrag auf den Datenträger geschrieben, bevor der Erfolg gespeichert wird. Beim Serverstart werden unlesbare Archive erkannt: Die betroffenen Geräte gelten nicht mehr als gesichert und lassen sich erneut einsammeln; der Download meldet den Schaden statt eine leere Datei zu liefern.
- **Erneutes Einsammeln nach einer neueren Prüfung (C17-033):** Hat auf einem Gerät inzwischen eine andere Prüfung begonnen, wird es für die alte nicht mehr eingesammelt; die Gerätezeile nennt den Grund und den Weg zu den Abgaben am Gerät. Der Server merkt sich dafür vor dem Wegsichern je Gerät die zuletzt begonnene Prüfung (neue Tabelle `exam_device_starts`).
- **Dateiname bei verteilten Uploads (C17-036):** Hochgeladene Dateien kamen auf den Geräten mit dem 32-stelligen Code des Speichernamens an (`967fd19e…-Aufgabe.pdf`). Sie heißen jetzt wie die hochgeladene Datei; das gilt auch für Dateien, die beim Prüfungsbeginn verteilt werden. Bereits verteilte Dateien werden nicht umbenannt.
- **Behoben nebenbei:** doppeltes Prüfungsende nach Neustart (Abschlusszeile in der Datenbank statt Prozessspeicher), Modulnamenkonflikt zweier Tests.
- **Kandidatenidentität und Befunde der unabhängigen Prüfung (Codex, 19.12.2026):** C17-001 `VERSION`, `app.py`, README, Agent-Paketmanifest (`min_server` 0.17.0) und Installationspaket `schullinux-client_0.17.0_all.deb` konsistent auf 0.17.0 (mit dem Entwicklungsschlüssel signiert, Testartefakte), Übergabe `docs/UEBERGABE_CODEX_0.17.0.md`; C17-003 normale Aufträge belegen höchstens zwei Übertragungsplätze (`lanes − lanes_exam_reserved − 1`), der dritte normale Platz bleibt Upload-Abschnitten (Lasttest 100 Clients: 0 statt 2 Upload-Zeitlimits); C17-004 `.transfer.lock` aus dem Repository entfernt und ignoriert (entsteht zur Laufzeit im Datenverzeichnis). C17-002 (Praxisnachweise) bleibt offen und ist Gegenstand der Abnahme.
- **Sicherheitsprüfung:** SICHERHEITSPRUEFUNG_0.17.0.md. **Lasttest (simuliert):** LASTTEST_0.17.0.md.
- **Migration:** additiv und idempotent; `schema_migrations`-Einträge `0.17.0-*`; DB-Sicherung vor der Migration; Rückfall auf 0.16.0 möglich (neue Tabellen werden ignoriert).
- **Nicht umgesetzt:** Async-Server als Standard, ASGI/SSE, Freigabe von Bibliotheksmaterial an Kollegen (nur konzeptionell), Deduplizierung, praktische Abnahme. (Der Wechsel auf den Release-Schlüssel folgte am 24.12.2026, siehe oben.)
- **Reste abgebrochener Übertragungen (C17-048):** Der Abgleich am Gerät entfernt `.part-*`-Dateien im Austauschordner, die seit einer Stunde nicht mehr beschrieben wurden. Der Abgleich kommt über das Clientpaket (`.deb`) und `install-transfer-client.sh` auf das Gerät, nicht über das Agenten-Update.
- **Einsammeln (C17-049):** Die Größenprüfung vor dem Abruf verwarf jede Datei, weil `sftp` die Linkanzahl als `?` ausgibt.

## v0.16.0

**Persistenter Agentenkanal, Aufbewahrung und sichere Dateiverwaltung, Testversion.** Baut auf 0.15.1 auf (siehe unten; getrennt vorbereitet, `docs/VERSIONSTRENNUNG.md`). Neues signiertes Agent-Paket 0.8.0 (mit dem Entwicklungsschlüssel signiert, Testartefakt); Agenten bis 0.7.2 laufen unverändert weiter. Hardware-Mindestanforderungen bleiben unverändert (nur simuliert gemessen). Der asynchrone Agentenserver ist **nicht** Standard (erst nach Praxisabnahme).

- **Persistenter mTLS-Kanal** (`agent_channel.py`, WebSocket über Port 8444, nur `engine: async`): eine Verbindung je Agent statt einer neuen TLS-Verbindung alle 25 s; Aufträge per Push, Empfangsbestätigung, Ablösung alter Verbindungen, Widerruf schließt den Kanal sofort, strenger Frame-Codec, Ratenbegrenzung. Rückfall des Agenten auf die Langabfrage bei älterem Server. Abschalten: `"channel": false`. Kein Veyon-Fallback.
- **Agent 0.8.0:** Kanal-Client (Standardbibliothek), dauerhaft gemerkte Auftrags-IDs (`seen.json`) gegen doppelte Ausführung nach Absturz, Empfangsbestätigung vor Ausführung, Eingang für bis zu 64 zugestellte Aufträge ohne Verlust.
- **Aufbewahrung** (Entscheidung Andreas): Uploads 30 Tage, eingesammelte Abgaben/ZIP 30 Tage, Prüfungsabgaben 90 Tage; administrativ konfigurierbar (`GET/PUT /api/retention`, `manage.py retention-show|retention-set|retention-run`); nie Löschen laufender Aufträge oder ungesicherter Prüfungsabgaben; Liste der bald ablaufenden Elemente mit Download (Export); Mindestreserve an freiem Platz (HTTP 507). Oberfläche folgt in 0.17.0 (REA).
- **Prüfungsabschluss:** Nachricht, Sperre, dann Einsammeln; der Client schreibt ein Abgabe-Manifest (Name, Größe, SHA-256); der Server wartet gemeinsam bis 90 s auf ein frisches, vollständiges Manifest und prüft jede Datei; Ergebnis je Gerät `ok`/`unvollstaendig`/`unverifiziert`/`fehler`; Teilergebnisse werden lokal gesichert und nie automatisch gelöscht (`docs/API_VERTRAG_PRUEFUNGSABSCHLUSS.md`).
- **Bearbeitete Schülerdateien werden nie überschrieben:** getrennte Verzeichnisse Original (`~/Unterricht`), Arbeit (`~/Arbeitsdateien`), Abgabe (`~/Abgabe`); neuere Originale erscheinen als „Name (neu von Lehrkraft).ext“; Profilreset sichert `~/Arbeitsdateien` zusätzlich (`docs/DATEIVERZEICHNISKONZEPT.md`). Wirkt erst mit neuem Client-Paket.
- **Dateien:** Download des Einsammelarchivs unterstützt Wiederaufnahme (`Range`, 206/416); ZIP mit Stufe 1 und ohne erneutes Packen bereits komprimierter Formate.
- **Systemzustand:** `agenten.kanaele` (Anzahl offener Kanäle) in `/api/system`, `channel` je Gerät in `/api/agents`. Keine Oberflächenänderung.
- **Messung:** `tools/loadtest_tls.py --transport longpoll,keepalive,channel` (Vergleich Langabfrage, HTTP-Keep-Alive, WebSocket), Ergebnisse in LASTTEST_0.16.0.md (simuliert).
- **Sicherheitsprüfung:** unabhängige Prüfung und Nachprüfung aller behobenen hohen und mittleren Befunde (SICHERHEITSPRUEFUNG_0.16.0.md, Abschnitte A–F).
- **Nicht umgesetzt (Begründung in den Dokumenten):** ASGI/SSE (kein nachgewiesener Nutzen, zurückgestellt), **Client-Zertifikatserneuerung (Blocker für die Produktivfreigabe, Ziel 0.17.0; Entwurf in SICHERHEITSPRUEFUNG_0.16.0.md)**, Wiederaufnahme von Uploads und Fortschrittsanzeige (0.17.0, `docs/KONZEPT_0.17.0_ADVANCED_FILE_MANAGEMENT.md`), Präsentationsmodus (zurückgestellt).

## v0.15.1

**Stabilisierung und Sicherheit, Testversion.** Keine Änderung am Agentenprotokoll, am Agent-Paket (bleibt 0.7.2) und an der Datenbank; bereits registrierte Clients bleiben kompatibel. Hardware-Mindestanforderungen unverändert. Nur der Server wird aktualisiert; die Client-Korrekturen wirken erst mit einem neuen Client-Paket (.deb, bei `/prepare-release`).

- **Doppelte offene Meldungen:** Generationszähler je Gerät; nur die jüngste offene Meldung stellt zu, ältere enden sofort. Aufträge, die an eine bereits geschlossene Verbindung gehen sollten, werden zurückgelegt statt `unknown` zu werden (nie doppelt zugestellt).
- **Asynchroner Server (weiterhin nicht Standard):** getrennte Pools für Abfragen, Schreibvorgänge und Dateien; lange Schreibvorgänge und große Paket-Downloads blockieren die Abfragen anderer Geräte nicht mehr.
- **Registrierung:** Begrenzung je Adresse (`X-Real-IP`), höchstens zwei Signierprozesse, gedrosseltes Sicherheitsprotokoll bei Fehlversuchen. Der Header wird nur von vertrauenswürdigen Proxys angenommen (Standard Loopback, erweiterbar über `SCHULLINUX_TRUSTED_PROXIES`).
- **Nginx-Ergänzung automatisiert:** `deployment/server/nginx-real-ip.sh` (idempotent, mit Sicherung, `nginx -t` und Rollback); `scripts/update.sh` ruft es nach erfolgreichem Start auf, ein Fehler dort macht das Update nicht rückgängig. Neuinstallationen erhalten die Zeile über `nginx/schullinux.conf`.
- **Client-Einrichtung:** Diagnose des Sitzungs-Agenten über `/proc` (Benutzer, Interpreter, Pfad) statt `pgrep -f`; Abgleich der `update_keys` der Schulkonfiguration mit den installierten Schlüsseln (nie stille Übernahme).
- **Dateiübertragung:** Prüfungsende sperrt auch dann, wenn das Einsammeln scheitert (Fehler wird danach gemeldet, Prüfung bleibt offen); Verteilung atomar (`.part` und Umbenennen); abgebrochene Uploads hinterlassen keine Teildatei.
- **Release-Schlüsselkonzept:** Entwicklungsschlüssel (`deployment/dev-keys.txt`) signieren kein Release (`agentpkg.py build|deb|check|debcheck --release`); private Schlüssel im Repository werden abgelehnt und per Test ausgeschlossen; `keygen --role release|dev`. Der Entwicklungsschlüssel `5ea374e86d65911c` ist **kein** produktiver Vertrauensschlüssel; der Wechsel auf einen Release-Schlüssel steht vor der Produktivfreigabe an (siehe UPDATE_SECURITY.md).
- **Tests:** `tests/test_browser.sh` sucht Chromium/Chrome unter Linux und macOS; fehlt der Browser (oder `node`), gilt der Browsertest als **nicht bestanden** (Exit 2), nie als übersprungen.

## v0.15.0

**Server-Performance und Skalierung, Testversion.** Zielwert: 50 Clients und drei Lehrkräfte auf 4 Kernen und 4 GB RAM. Die Hardware-Mindestanforderungen bleiben unverändert, bis eine Praxismessung vorliegt. Keine Änderung am Agentenprotokoll und am Client-Paket; bereits registrierte Clients bleiben kompatibel.

- **SQLite im WAL-Modus** (`synchronous` bleibt FULL; `SCHULLINUX_SQLITE_SYNCHRONOUS=NORMAL` nur nach Prüfung), Aktualisierung von `agents` nur bei Änderung, Aufräumlauf höchstens alle 2 s.
- **Ereignisbasierte Zustellung:** Aufträge wecken nur das betroffene Gerät, eine DB-Verbindung je Abfrage; Rückfallabfrage alle 5 s.
- **Gemeinsame Pools** nach Aufgabe getrennt (Aktionen, Prüfung, Dateien); höchstens 4 gleichzeitige Dateiübertragungen (Upload, ZIP, Verteilung), weitere erhalten 429; das Prüfungsende wartet bis 120 s.
- **Optionaler asynchroner Agentenserver** (`agent.json`: `engine` `threads`|`async`, `max_connections`, `per_address`); Standard bleibt `threads`, Python 3.11 oder neuer nötig.
- **Systemzustand** (nur Administratoren): `GET /api/system` und Dashboard-Bereich mit CPU, RAM, Speicherplatz, Netzwerk, Agenten, Aufträgen, Live-Sitzungen, Übertragungen, Diensten und Versionen, ohne zusätzlichen Dienst.
- **Installer:** `scripts/install.sh` und `scripts/update.sh` nutzen eine gemeinsame Dateiliste und installieren `onboarding.py` und `client/` vollständig.
- Optional: `X-Accel-Redirect` für Downloads nur mit `SCHULLINUX_NGINX_ACCEL=1`.
- Lasttests: `tools/loadtest_scale.py`, `tools/loadtest_tls.py`; Ergebnisse (simuliert) in `docs/LASTTEST_0.15.0.md`.

## v0.14.2

**Korrekturen zu 0.14.1, nur für den Testserver.** Keine Datenbankänderung, Agent 0.7.2; das Client-Paket ist neu (0.14.2), weil das Einrichtungsprogramm sich geändert hat.

- **Reparatur ohne gespeicherte Schulkonfiguration:** Clients, die vor 0.14 oder nur über den Fingerabdruck registriert wurden, hatten keinen Vertrauensanker, und „Reparieren“ brach ab. Jetzt lädt der Administrator im Einrichtungsprogramm mit „Datei wählen …“ die Schulkonfiguration, bestätigt den Fingerabdruck aus dem Dashboard, und die Reparatur speichert sie nach Prüfung des Serverzertifikats. Die Registrierung bleibt bestehen. Auf der Kommandozeile: `--repair --config <Datei> --config-fingerprint <Wert>`.
- **Diagnose:** Prüfungen bewusst abgeschalteter Funktionen (zum Beispiel Dateien) erscheinen nicht mehr als Fehler in den Reparaturhinweisen.

## v0.14.1

**Korrektur zu 0.14.0, nur für den Testserver.** Das Dashboard zeigt unter Geräteeinrichtung → Installationspakete jetzt den Fingerabdruck des Serverzertifikats an. Er wird gebraucht, um eine Schulkonfiguration vom Datenträger am Computer zu bestätigen (Normalfall bei selbst signiertem Zertifikat), war aber nirgends sichtbar. Keine Datenbankänderung, Agent 0.7.2, Client-Paket 0.14.0 unverändert.

**Update:** Server mit `sudo schullinux-update v0.14.1`. Voraussetzung für die Anzeige: Der Dienst `schullinux` kann `/etc/schullinux/tls.crt` lesen (nicht den Schlüssel).

## v0.14.0

**Geräteeinrichtung für neue Schülercomputer, nur für den Testserver, ohne Praxisabnahme.** Neue Tabellen `onboarding_steps`, `onboarding_checks`, `onboarding_devices` (nur Ergänzungen, keine bestehende Tabelle wird geändert). Agent bleibt 0.7.2 (die signierten Agentenpakete bleiben gültig), Server und Client-Paket 0.14.0. Hintergrund und Vertrauensmodell: docs/ONBOARDING.md.

- **Dashboard:** neuer Bereich **Geräteeinrichtung** ersetzt „Agent-Verwaltung“ und „Registrierungen“. Sieben Bereiche: Geräteübersicht, Neues Gerät einrichten (fünf Schritte: echte Voraussetzungsprüfung, Gerät festlegen mit Raum und Funktionen, Installationspaket mit Adresse, Download und QR-Code, Registrierungscode mit Fortschritt, Funktionsprüfung), Mehrere Geräte einrichten (Namensschema, Code je Gerät, druckbare Liste), Laufende Registrierungen, Agenten und Updates (bisherige Agent-Verwaltung), Installationspakete, Diagnose und Reparatur. Hilfeblöcke mit Ausführungsort, Benutzer, Berechtigung und kopierbarem Befehl.
- **Öffentliche Seite** `https://SERVER:8443/setup` (ohne Anmeldung, ohne Gerätedaten, ohne Fremdressourcen): Paket, Prüfsumme, Signatur, Schulkonfiguration, Terminal-Alternative.
- **Registrierung ohne Fingerabdruck:** Serveridentität über gesichertes HTTPS (Methode A) oder signierte Schulkonfiguration vom Datenträger (Methode B); der Fingerabdruck bleibt als Expertenweg (C). Der Code wird erst nach bestätigter Serveridentität gesendet.
- **Client:** GTK-Programm „SchulLinux Einrichtung“ (Menü Anwendungen, System) mit Polkit-Aktion `de.schullinux.setup.run`; `schullinux-client-setup` mit `--config`, `--repair`, `--migrate`, `--reenroll`, `--diagnose`, `--report`, `--status`; Fortschritts- und Prüfmeldungen über den mTLS-Kanal; kein stilles Neuregistrieren eines registrierten Computers; `--prepare-image` setzt zusätzlich `machine-id` und SSH-Hostschlüssel zurück (Neuerzeugung beim ersten Start über `schullinux-firstboot.service`).
- **Server:** `/api/onboarding/*` (nur Administratoren, CSRF, Protokoll ohne Codes), Diagnose mit zulässigen Reparaturen, `client_package_info` ordnet Paketversionen numerisch.
- **Tests:** neue Module `test_onboarding`, `test_client_setup`, `test_qr`; Browsertest für den ganzen Assistenten (Chrome), Lasttest `tools/loadtest_onboarding.py` (Simulation, `docs/lasttest-0.14.0-simuliert.json`).
- **Nicht geprüft:** GTK-Programm und .deb auf echtem Xubuntu, Firefox, Safari am iPad, Raspberry Pi, Hardware-Lasttest (PRAXISABNAHME_0.14.0.md).
- **Bekannte Lücke:** Der Client vergleicht die Update-Schlüssel der Schulkonfiguration noch nicht mit den installierten Schlüsseln (docs/ONBOARDING.md).

**Update:** Server mit `sudo schullinux-update v0.14.0`; Anleitungen in docs/ANLEITUNGEN_0.14.0.md. Bestehende Clients bleiben registriert und erreichbar.

- **Sicherheitsprüfung:** Vier Befunde einer unabhängigen Prüfung behoben (Reparatur nur mit root-eigener Vertrauensquelle, Herkunftsbestätigung importierter Schulkonfigurationen per Fingerabdruck, „Verwerfen“ ohne Nebenwirkung auf reguläre Geräte, Zwischenspeicher für die öffentliche Schulkonfiguration). Siehe docs/SICHERHEITSPRUEFUNG_0.14.0.md.

## v0.13.2

**Sicherheits- und Stabilitätskorrekturen für den Testserver.** Keine Datenbankänderung, Agent 0.7.2, Server und Client-Paket 0.13.2. Grundlage: die offenen Punkte N1–N4 und N8 der Sicherheitsprüfung 0.13.0 und die Nachprüfung der zuvor nicht geprüften Dateien (docs/SICHERHEITSPRUEFUNG_0.13.0.md).

- **Updater:** Bereitstellungsordner und Auftragsordner müssen echte Verzeichnisse sein, sonst weder lesen noch löschen (N1). Die Sicherung enthält die Vertrauensschlüssel, die Wiederherstellung stellt sie her (N2). Nur EC-P-256-Schlüssel zählen, auch bei mitgelieferten Schlüsseln (N3). Widerrufene Schlüssel stehen dauerhaft in `/etc/schullinux-update/revoked` und werden weder von älteren Paketen noch vom Installer wieder eingetragen (B1).
- **Server:** Pakete mit einem widerrufenen Signaturschlüssel werden nicht eingetragen, nicht freigegeben und nicht verteilt (N4). `known_hosts` wird beim Löschen eines Geräts bereinigt und bei der Registrierung ersetzt statt gesammelt (N8). Die Erneuerung des Serverzertifikats ersetzt Schlüssel und Zertifikat erst nach vollständigem Erfolg (B3).
- **Paketwerkzeug:** `agentpkg.py build --revoke KENNUNG` (B1); `keygen` legt Ordner `0700` und Schlüssel ohne Lesezugriff Dritter an (B4).
- **Installer** (`install-agent-client.sh`): Vorabprüfung vor der ersten Änderung statt Abbruch mit gemischter Version (B2).
- **Server-Skripte:** `scripts/install.sh` und `scripts/update.sh` legen `deployment/server/*.sh` unter `/opt/schullinux/deployment/server/` ab. `sudo bash /opt/schullinux/deployment/server/transfer-key.sh` richtet den Transferschlüssel für die Dateiübertragung ein. Das Einrichtungsprogramm nennt diesen Weg.
- **Zurückgestellt:** Präsentationsmodus ohne Veyon (Entscheidung Andreas). **Weiterhin offen:** Begrenzung der Registrierung je Adresse (Nginx bleibt laut Auftrag unverändert; Vorschlag in der Sicherheitsprüfung).

**Update:** Server mit `sudo schullinux-update v0.13.2`, Clients über die Agent-Verwaltung (Paket 0.7.2). Der Updater selbst wird mit 0.7.2 ausgeliefert; die Sicherung der Vertrauensschlüssel (N2) greift erst bei Updates, die **von** 0.7.2 aus erfolgen.

## v0.13.1

**Fehlerbehebung für den Testserver nach der ersten Praxisprüfung von 0.13.0** (Testclient Terra, Xubuntu). Keine Datenbankänderung. Agent 0.7.1, Server und Client-Paket 0.13.1.

- **Screenshot, Vorschau und Live-Ansicht fielen aus** (Fehler in 0.13.0): Der Sitzungs-Agent rief `try_pull_sample` auf, das PyGObject ohne die Bibliothek `GstApp` nicht kennt. Die Ausnahme riss die Verbindung zum Agenten ab; die automatische Vorschau löste sie jedes Mal neu aus, die Live-Ansicht blieb schwarz („Der Agent dieses Geräts ist nicht verbunden“). Jetzt wird das Bild über das Signal `try-pull-sample` geholt, und ein Aufnahmefehler wird als Fehlermeldung gemeldet, statt die Verbindung zu beenden. Regressionstests mit einer Attrappe ohne `try_pull_sample`. Auf einem echten Client erst nach der Installation von 0.13.1 geprüft.
- **`schullinux-client-setup` ohne `--migrate` registriert immer neu** (Fehler in 0.13.0): Bei vorhandenen Zertifikatsdateien wurde die Registrierung stillschweigend übersprungen und der Registrierungscode nicht verwendet. Ein Client, dessen Gerät im Dashboard gelöscht wurde, ließ sich so nicht neu registrieren („Zertifikat ist nicht (mehr) zugelassen“).
- Hinweis am Ende der Einrichtung: Der Schüler muss sich einmal ab- und wieder anmelden (neuer Sitzungs-Agent).

**Update:** Server mit `sudo schullinux-update v0.13.1`. Clients mit Agent 0.7.0 aktualisiert die Agent-Verwaltung (Pakete prüfen, freigeben, aktualisieren); der Schüler meldet sich danach einmal neu an.

## v0.13.0

**Nur für den Testserver, ohne Praxisabnahme.** Neue Tabellen `agent_packages`, `agent_update_runs`, `agent_update_jobs`, `presentations`, `device_hostkeys` und Spalten in `agents`/`enrollment_tokens` entstehen beim Update ohne Verlust bestehender Daten (Migration aus den Ständen 0.7.0, 0.11.0, 0.12.0 und 0.1 getestet). **Clients mit Agent 0.6.0 brauchen einmalig `schullinux-client-setup --migrate`** (docs/CLIENT_UPDATE.md); danach aktualisiert die Agent-Verwaltung zentral.

**Nur automatisch getestet** (Attrappen für X11, GStreamer, systemd; Browsertest mit Chrome unter macOS). Nichts davon ist auf echtem Xubuntu, Raspberry Pi 5 oder iPad geprüft. Das .deb ist nicht mit `dpkg` installiert worden.

- **Zentrale Agent-Updates** (docs/AGENT_UPDATE.md, docs/UPDATE_SECURITY.md): signierte Pakete (ECDSA P-256/SHA-256, öffentlicher Schlüssel im Client, Rückstufungsschutz, strenge Archivprüfung), Updater als kleiner Root-Helfer, Freigabe, Einzel-/Mehrfach-/Raum-/„alle veralteten“-Auswahl, Zeitplan, Warteschlange für Offline-Geräte, Pilotgerät, höchstens 4 gleichzeitig, Fehlerstopp, Wiederholung, Wiederherstellung, Verlauf, Fortsetzung nach Serverneustart. Erfolg erst, wenn der neue Agent mit erwarteter Version und gültigem Zertifikat meldet; sonst automatischer Rollback.
- **Agent-Verwaltung** im Dashboard (nur Administratoren), **Registrierungen** mit „Neues Gerät registrieren“.
- **Registrierung per Code** (`K7MX-48PW-Q9RT`, 15 Minuten, einmalig, gehasht, gedrosselt, widerrufbar), `sudo schullinux-client-setup` (Fingerabdruckprüfung vor dem Senden des Codes, Schritt-Ergebnisse, `--migrate`, `--prepare-image`), signiertes `.deb`, Übernahme der beobachteten Geräteadresse und der SSH-Hostschlüssel, Erkennung doppelter Geräteidentitäten.
- **Benutzeranzeige** nur aus der Agent-Meldung (Name, „Niemand angemeldet“, „Offline“, „Status unbekannt“, „Nicht registriert“, „Agent-Update erforderlich“); Online-Status aus dem Agenten; kein Veyon-Zugriff in `agent-only`.
- **Ohne Veyon**: Einzel-Screenshot, Vorschaubild und ZIP (bis 50 Geräte, `Ergebnis.json`) über den Agenten; Prüfungsnachrichten und -sperre über Agent-Aufträge; `agent-only` für Neuinstallationen; `manage.py set-control-mode`.
- **Nicht enthalten**: eigener Präsentationsmodus (in `agent-only` meldet die Oberfläche das ehrlich, docs/VEYON_MIGRATION.md); Übernahme alter Clients ohne einmaligen Schritt am Client; Messung auf echter Hardware.
- Gefundener Fehler beim Bau: der Updater lehnte `schullinux-helper@.service` ab (Dateiname mit `@`); behoben, durch Test mit den echten Paketen abgesichert.

## v0.12.0

**Nur für den Testserver, ohne Praxisabnahme.** Clients brauchen den Agent-Installer erneut (Agent 0.6.0); Anleitung: docs/CLIENT_UPDATE.md. Neue Datenbanktabellen `agent_jobs`, `settings`, `app_catalog` und Spalte `agents.report` entstehen beim Update ohne Verlust bestehender Daten.

**Nur automatisch getestet (X11, GTK, systemd als Attrappen).** Auf echtem Xubuntu, X11 und iPad ist nichts davon geprüft.

- Unterrichtsaktionen über den eigenen Agenten statt Veyon: Bildschirm sperren und entsperren, Eingabesperre, Nachricht (angezeigt/bestätigt), Programmstart aus einem Katalog, Webseite öffnen, Benutzer anzeigen, Abmelden, Neustart, Herunterfahren. Der Test mit einem Client ohne Veyon ist offen (docs/PRAXISABNAHME_0.12.0.md).
- Gemeinsame Auftragsverwaltung (docs/AGENT_JOBS.md): Status `pending`, `delivered`, `running`, `success`, `failed`, `expired`, `cancelled`, `unknown`; jede Auftrags-ID wird genau einmal zugestellt, nichts wird automatisch wiederholt, begrenzte Warteschlangen, Rate-Grenze, Rückmeldung je Gerät im Dashboard. Ein angenommener Auftrag gilt nie als erfolgreich ausgeführt.
- Betriebsarten (Administration): `agent-first` (Standard), `agent-only`, `legacy`. Rückfall auf Veyon nur, wenn der Agent den Auftrag nie gesehen hat; Wiederholung über Veyon nur ausdrücklich durch die Lehrkraft.
- Systemhelfer: neue feste Aktionen `logout`, `reboot`, `shutdown`; Notfallfreigabe der Sperren am Client mit `sudo schullinux-unlock`.
- Programmkatalog (Administration) mit Standardprogrammen; Programme starten nur als Schülerkonto über fest hinterlegte Aufrufe.
- Gerätekarte: Sperre und grafische Sitzung. Simulierter Lasttest: tools/loadtest.py, docs/LASTTEST_0.12.0.md.
- Veyon wird nicht deinstalliert und nicht umkonfiguriert; Livebild-Rückfall, Prüfungs- und Präsentationsmodus nutzen weiterhin Veyon.

## v0.11.1

**Kein eigenes Release und kein Tag:** Der Veröffentlichungslauf brach ab, weil `main` durch den Merge von 0.12.0 weitergezogen war. Der Stand ist vollständig in v0.12.0 enthalten; Update über `sudo schullinux-update v0.12.0`.

**Nur für den Testserver, ohne Praxisabnahme.** Keine Datenbankmigration, keine Client-Änderung (Agent bleibt 0.5.0).

- Browsertest: Zeitgrenzen je Schritt und Gesamtlauf, Erkennung von Startfehlern, Browser und temporäres Profil werden immer beendet bzw. entfernt, freier Port, Diagnosedaten ohne Zugangsdaten bei Fehlern, keine verdeckenden Wiederholungen mehr; `tests/browser_repeat.sh` für den Stabilitätsnachweis.
- Anmeldung und Passwortänderung: nach 5 Fehlversuchen je Benutzername in 10 Minuten 5 Minuten Sperre (HTTP 429, `Retry-After`).
- Gerätekarte: einheitliche Angaben (Raum, IP, Benutzer, Agent, Internet, Steuerung, Bildstand), fehlende Werte als „unbekannt“.
- Live-Ansicht: Vollbild-Ersatz, wenn die Vollbild-API fehlt oder abgelehnt wird (iPad); sofortige Prüfung der Verbindung bei Rückkehr aus dem Hintergrund oder wiederkehrendem Netz.
- Update: `scripts/update.sh` akzeptiert jede Zielversion (0.11.0 → 0.11.1 und weitere Pfade), verweigert Rückstufungen und prüft nach dem Start die Zielversion; Rollback unverändert.
- Dokumentation: Zustandsmatrix, veraltete Aussagen bereinigt.

## v0.11.0

**Nur für den Testserver, ohne Praxisabnahme (Entscheidung Andreas).** Enthält zugleich 0.9.2 und 0.10.0, die nicht einzeln veröffentlicht wurden (Abschnitte unten). Bestehende Clients brauchen `setup.sh profil`, den Transfer-Installer und den Agent-Installer erneut.

**Nur automatisch getestet (X11, GStreamer und WebRTC als Attrappen).** Clients brauchen den Agent-Installer erneut (Agent 0.5.0, `gstreamer1.0-plugins-bad`, `libxtst6`).

- Fernsteuerung mit Maus und Tastatur im Browser, mit Touch-Bedienung am iPad. Je Client standardmäßig aus (`FERNSTEUERUNG=1`).
- Höchstens eine Steuerung je Gerät und 5 Minuten; Ende bei Verbindungsverlust, Abmeldung, Untätigkeit oder Sperre. Sichtbarer roter Hinweis am Schülergerät.
- Beginn und Ende werden protokolliert, Eingaben nicht.
- Der Sitzungs-Agent startet nach einem Absturz neu und gibt hängende Tasten frei.
- Keine Datenbankmigration.

## v0.10.0

**Nur automatisch getestet (GStreamer und WebRTC als Attrappen).** Clients brauchen den Agent-Installer erneut (Agent 0.4.0); ohne ihn bleiben ihre Karten beim Veyon-Standbild.

- Bewegte Vorschauen auf den Gerätekarten und in der Prüfungsaufsicht (480x270, 2 Bilder/s), höchstens 4 je Lehrkraft, nur für sichtbare Karten; abschaltbar je Browser. Standbild über Veyon bleibt Rückfall.
- Die Einzelansicht hat Vorrang. Der Client senkt Auflösung und Bildrate bei hoher CPU-Last.
- Protokoll: Vorschauen erscheinen als ein Eintrag `live_vorschau` je Lehrkraft, Gerät und 10 Minuten.
- Deaktivieren eines Geräts beendet seine Ansichten sofort.
- Server: SQLite-Verbindungen werden geschlossen (vorher stieg die Zahl offener Dateien mit vielen Agenten an).
- Keine Datenbankmigration.

## v0.9.2

**Nur automatisch getestet.** Bestehende Clients brauchen `setup.sh profil`, den Transfer-Installer und den Agent-Installer erneut.

- Profilreset: Schülerprozesse aus crontab, at oder linger werden vorher beendet und verhindert; Reihenfolge vor cron, atd und Anmeldungen; Zeitlimit 15 Minuten.
- Nicht eingesammelte Abgaben werden vor dem Reset gesichert statt gelöscht (`schulprofil abgaben`, `schulprofil zurueckholen`), 14 Tage aufbewahrt, mit Mengengrenzen.
- Einsammeln: Namen mit Umlauten, Klammern, `+` und `,` werden geholt; nicht holbare Dateien werden angezeigt; ein Einzelfehler verwirft die übrigen Dateien nicht mehr; Gerätenamen mit Umlauten brechen das ZIP nicht mehr ab.
- Live-Ansicht: längere Frist am Agenten (0.3.1) und Server, Wiederverbindung nach Netzaussetzern, ein einzelner Verlängerungsfehler beendet die Ansicht nicht; Benutzerlöschung und Passwortänderung beenden Live-Sitzungen.

## v0.9.1

**Nur für den Testserver.**

- Behoben: Die Live-Ansicht kam oft erst beim zweiten Versuch. Safari begann mit der ersten Verbindung nicht, Netzadressen zu sammeln; der Browser legt sie dann neu an. Der Client ignoriert außerdem `*.local`-Adressen und protokolliert den Verbindungszustand.

## v0.9.0

**Nur für den Testserver.** Die Live-Ansicht ist nur automatisch getestet (GStreamer als Attrappe); praktisch gelaufen ist vorab nur der Machbarkeitstest. Das Installationsskript des Agenten verlangt jetzt die GStreamer-Pakete.

- Live-Einzelansicht über den Agenten (WebRTC, H.264, direkt zwischen Browser und Client), mit sichtbarem Hinweis am Client und Audit. Rückfall auf das Veyon-Standbild. Neue Tabelle `live_sessions` (additiv). Clients brauchen den neuen Agenten und GStreamer-Pakete. Am echten Gerät noch nicht geprüft.

## v0.8.0

**Nur für den Testserver.** Praktisch bestätigt ist die Internetsperre über den Agenten (A.7–A.10, mit von Hand korrigiertem 0.7.0-Client); die Einstellung der Schulnetze ist nur automatisch getestet.

- Schulnetze und interne Endungen für die Internetsperre lassen sich unter „Internet“ einstellen (nur Administratoren, nur private Netze, im Protokoll). Ohne Eintrag behalten die Clients ihren bisherigen Stand. Clients brauchen dafür einmalig den neuen Stand.
- Behoben: Die Internetsperre ließ sich nicht aktivieren („Firewall-Regeln abgelehnt“), weil eine nftables-Kette `redirect` hieß, was `nft` als reserviertes Wort ablehnt. Clients brauchen eine erneute Ausführung von `install-maintenance-client.sh`.

## v0.7.0

**Nicht praktisch abgenommen.** Zum Erproben auf einem Testserver (docs/PRAXISABNAHME.md), nicht für den Unterrichtsbetrieb.

- Eine gemeinsame Geräteauswahl mit dauerhafter Leiste für Übersicht, Dateien, Prüfung, Internet und Wartung; auf dem Server je Konto gespeichert (8 Stunden). **Geändert:** Der Raumfilter schränkt Aktionen nicht mehr ein, ausgewählte Geräte anderer Räume sind mit betroffen; Leiste und Rückfragen nennen die Räume. Die eigenen Auswahllisten in „Dateien“ und „Wartung“ entfallen.
- Grundlage für den SchulLinux-Agenten (docs/AGENT_PROTOCOL.md): Registrierung mit Einmal-Token, mTLS-Lebenszeichen auf Port 8444, Anzeige und Sperren des Zertifikats. Ohne `agent.json` abgeschaltet. Neue Tabellen `agents`, `enrollment_tokens`, `device_selection`, `internet_lock_states` (additiv).
- Internetsperre über den Agenten (Root-Helfer mit fester Befehlsliste, `POST /api/internet-lock`/`-unlock`, Sperrzustand auf der Gerätekarte). Regeln und Freigaben unverändert; Geräte ohne Agent laufen weiter über den Wartungskanal.
- Internetsperre mit Whitelist (neue Ansicht „Internet“, alle Lehrkräfte): Das Schülerkonto erreicht nur das Schulnetz und freigegebene Domains. Läuft über den Wartungskanal (`internet-on/off/status`); Clients brauchen `nftables` und eine erneute Ausführung von `install-maintenance-client.sh` mit Schulnetz. Keine Datenbankmigration.
- Prüfungsmodus: Beim Start wählbares automatisches Ende (Einsammeln und/oder Sperren, standardmäßig aus). Der Server schließt etwa 75 s nach Ablauf ab; mehr als 15 Minuten Überfälliges bleibt zur Entscheidung der Lehrkraft offen. Keine Datenbankmigration.
- Server bearbeitet Anfragen parallel (ein Thread je Anfrage, höchstens 32) statt nacheinander. Aktionen auf mehrere Geräte laufen gleichzeitig; die Veyon-Wartezeiten (2 s nach Anmeldung, 5 s vor dem Abbau) bleiben.
- Bildabrufe halten die WebAPI-Verbindung je Gerät offen und verwenden sie wieder; Befehle und Bilder haben getrennte Verbindungskontingente, HTTP 429 bei der Anmeldung wird wiederholt. Neue optionale Einträge in `veyon.json`: `webapi_connection_limit` (Standard 32), `session_reuse` (`false` = Verhalten wie 0.6.1), `preview_width` (verkleinerte Vorschauen, Standard aus).
- Dashboard lädt nur sichtbare Vorschauen, höchstens vier gleichzeitig. Nach Fehlern verdoppelt sich der Abstand (bis 5 Minuten), die Karte nennt den Grund. Die geöffnete Einzelansicht hat Vorrang. Gilt auch für die Prüfungsaufsicht.
- Screenshot-ZIP: Aufnahmezeitpunkt im Dateinamen (Serverzeit mit UTC-Versatz) und in `Ergebnis.json`.
- Einzelansicht weist darauf hin, dass Maus und Tastatur nur mit dem Veyon Master bedient werden können.
- Sperren gegen gleichzeitige Anfragen (Anmeldung, Passwortwechsel, Benutzerverwaltung, Wartungsstart, Prüfungsstart und -ende).
- Beim Abmelden werden die Prüfungsbilder aus der Seite entfernt.
- GitHub-Release-Notizen nennen künftig, dass es keine Release-Assets gibt und das Update über den Git-Tag läuft.
- Keine Datenbankmigration, keine Änderung an Nginx, TLS oder systemd auf dem Server.
- SFTP-Synchronisation auf dem Client abgesichert (`client/schullinux-transfer-sync`, jetzt eigene Datei): Zugriffe mit den Rechten des jeweiligen Kontos, Sperre außerhalb von `/run/lock`, einzelne Fehler halten die übrigen Dateien nicht auf, Mengen- und Speichergrenzen für Abgaben, Zeitlimit. Bestehende Clients müssen `setup.sh profil` und den Transfer-Installer erneut ausführen.
- Fehlerbehebung bei Datenbanken mit der alten Textspalte `devices.room`: Die Geräteliste zeigt den zugeordneten Raum (vorher den alten Text, bei neuen Geräten „Ohne Raum“). Die Übernahme aus der alten Spalte läuft nur noch beim ersten Anlegen von `room_id`, sodass entfernte Zuordnungen und gelöschte Räume bei einem Dienststart nicht mehr zurückkehren. Die Spalte bleibt erhalten, es werden keine Daten gelöscht.

## v0.6.1

- Gemeinsamer Verbindungsstatus für Wartung und Dateiübertragung (`GET /api/connections`, `ready` in `GET /api/maintenance`): "bereit" erst, wenn Schlüsseldatei und `known_hosts` vorhanden und nicht leer sind. Wartungs- und Dateiansicht zeigen denselben Hinweis, ob der Kanal fehlt, unvollständig oder leer ist. Die beiden SSH-Kanäle bleiben getrennt.
- Wartung: Ein Neustart-Auftrag bleibt aktiv, bis der Client wieder antwortet (höchstens 10 Minuten). Dashboard zeigt "Neustart läuft, Client offline seit …", weitere Aktionen für das Gerät sind währenddessen gesperrt, die Rückmeldung nennt den Grund.
- Neues Hilfsskript `deployment/server/maintenance-add-client.sh` zum Einrichten weiterer Wartungs-Clients (Hostschlüssel nur nach Fingerabdruckvergleich, nur gegen Attrappen getestet). Es wird nicht vom Update installiert.
- Regressionstest, dass `/api/me` weder Passwort noch CSRF-Token ausgibt. README: Störung "Wartung nicht eingerichtet" durch Rechte an `/etc/schullinux`.
- Keine Datenbankmigration, keine Änderung an Nginx, TLS oder der Veyon-Konfiguration.

## v0.6.0

- Neue Dashboard-Aktionen: Eingaben sperren/freigeben, angemeldeten Benutzer abmelden (mit Bestätigung), Geräte per Wake-on-LAN einschalten und angemeldete Benutzer anzeigen. Die Veyon-UUIDs stammen aus dem Quellcode 4.11.7; die Wirkung von Eingabesperre und Abmelden über die WebAPI ist noch am echten Client zu bestätigen.
- Geräte erhalten eine optionale MAC-Adresse (additive Migration, Spalte `mac`). Wake-on-LAN sendet das Magic Packet vom Server (Konfiguration `wol_broadcast`, `wol_port` in `veyon.json`), da die Veyon-WebAPI ohne MAC-Adresse nichts senden kann.
- Protokoll-Ansicht für Administratoren (`GET /api/audit`) mit Filter und Limit.
- Jeder Benutzer kann das eigene Passwort ändern (`POST /api/me/password`); alle Sitzungen des Kontos werden erneuert, andere Anmeldungen beendet.
- Der Rollback-Testhaken in `scripts/update.sh` löst jetzt auch unter macOS-Bash 3.2 den Fehler-Trap aus.

## v0.5.0

- Echter Online-Status in der Oberfläche (20-Sekunden-Abfrage, Online/Offline/Deaktiviert), „Ohne Raum“-Filter, raumbezogene Auswahl.
- Geräte-, Raum- und Benutzerverwaltung mit Anlegen, Bearbeiten, Löschen.
- Präsentationsmodus über die Veyon-Demo-Funktionen (nur gegen Mock getestet).
- Zentrale Wartung (nur Administratoren): Zustand abfragen, Updates prüfen und installieren, Neustart über einen eingeschränkten SSH-Kanal mit vier festen Aktionen (nur gegen Attrappen getestet).
- Prüfungsmodus: Prüfung starten (Dateien, Dauer, Nachricht), Aufsicht, Hinweise, Beenden mit Einsammeln und Sperre; Zustand in SQLite (nur gegen Mock getestet).
- Gemeinsame Agentenregeln, Claude-Code-Skills und Antigravity-Vorbereitung.
- Das Update installiert jetzt auch die Wartungs-Clientdateien (`install-maintenance-client.sh`, `schullinux-maint`, `schullinux-maint-gate`) nach `/opt/schullinux/client` und prüft die Gesundheitsabfrage genau auf `0.5.0`.

## v0.5.0-rc.2

- Korrigiert den Live-Bildabruf hinter HTTPS: Bildschirmbilder werden jetzt
  per authentifiziertem `fetch` mit CSRF-Header geladen, nicht mehr über ein
  nicht authentifiziertes `<img>`-Element.

## v0.5.0-rc.1

- Live-Bildschirmdialog per Doppelklick oder Gerätekarte, Vollbild und Einzel-Screenshot.
- ZIP-Download für bis zu 50 ausgewählte Bildschirmbilder mit begrenzter Parallelität und Audit-Eintrag.
- Einstellbare Aktualisierung (5, 10, 15, 30, 60 Sekunden); nur sichtbare Vorschauen werden aktualisiert.
- Tatsächlicher Veyon-Dienststatus über Port 11100 und Rücksicht auf Raumfilter.
- Keine browserbasierte Fernsteuerung: Veyon 4.11.7 WebAPI stellt dafür keine dokumentierte, sichere Eingabe-Schnittstelle bereit.

## Bekannte Einschränkung

Maus- und Tastatureingaben werden bewusst nicht simuliert. Für Fernsteuerung ist der native Veyon Master zu verwenden, bis eine offiziell dokumentierte und abgesicherte Veyon-WebAPI existiert.
