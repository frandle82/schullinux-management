# Sicherheits- und Architekturprüfung 0.16.0 (mit Stabilisierung 0.15.1)

Unabhängige, schreibgeschützte Prüfungen durch die Subagenten `security-reviewer` (zweimal: Dateiübertragung gegen den Stand ebbbde9, persistenter Kanal gegen den ungeprüften Entwurf) und `architecture-reviewer`. Die Prüfer haben nichts geändert und keine Tests ausgeführt. Alle Befunde der Stufen hoch und mittel sind behoben und mit Regressionstests abgesichert, sofern nicht anders vermerkt. **Keine zweite Prüfung der Korrekturen durch einen unabhängigen Prüfer** (nur Eigenkontrolle mit Tests); vor einer Produktivfreigabe ist sie nachzuholen. Graphify wurde nicht verwendet: der vorhandene Graph in `graphify-out/` stammt aus der Zeit vor den Änderungen und kennt `agent_channel.py` nicht; es galt die dokumentierte Quellcodeanalyse.

## A. Persistenter Kanal (Sicherheitsprüfung)

| Nr. | Stufe | Befund | Behebung | Test |
| --- | --- | --- | --- | --- |
| S1 | hoch | Kanal ohne Gegendruck: unbegrenzte Warteschlange, `ack` und Ping nicht ratenbegrenzt, Entmaskieren Byte für Byte in der Ereignisschleife. Ein Client mit gültigem Zertifikat konnte Speicher und CPU des zentralen Prozesses erschöpfen. | Warteschlange mit Grenze 4 (TCP bremst den Sender), Begrenzung aller Nachrichten (60 je 10 s, Meldungen zusätzlich 20), Entmaskieren per Ganzzahl-XOR, Pong mit Frist. | `test_any_message_flood_is_cut_off_with_bounded_memory`, `test_unmask_matches_the_byte_loop_for_every_length` |
| S2 | mittel | Senden ohne Frist: ein Client, der nicht liest, blockierte seinen Kanal und Verbindungsplatz dauerhaft. | `SEND_TIMEOUT` 10 s für jedes Schreiben (auch im Handschlag), danach Abbruch der Verbindung. | `test_a_client_that_stops_reading_is_dropped_after_the_send_timeout` |
| S3 | mittel | Widerruf erreichte einen Kanal ohne erste Meldung nicht; die Leerlaufgrenze startete bei jedem Frame und Weckruf neu. | Zertifikatsprüfung bei jedem Weckruf auch ohne Meldung; Leerlauf zählt ab der letzten **Meldung**. | `test_a_revoked_certificate_closes_a_channel_that_never_sent_a_beat`, `test_idle_counts_from_the_last_beat_not_from_pings_or_wakeups` |
| S4 | mittel | Zustellung an einen abgelösten oder toten Kanal (Auftrag wurde `unknown`). | `Channel.alive()` prüft Ablösung, aktuellen Registry-Eintrag und Meldefrist. | `test_a_job_is_not_delivered_to_a_channel_that_is_being_replaced` |
| S5 | niedrig | `settle` legt Update-Aufträge nicht zurück. | Kein Handlungsbedarf: der Planer (`agent_update.py`, `DELIVER_ACK`) stellt einen nicht quittierten Update-Auftrag selbst erneut bereit. | – |
| S6 | niedrig | Registrierungsbegrenzung: wenige Geräte lösten die globale Sperre für alle aus; IPv6-Wechsel im Präfix; unterdrückte Protokolleinträge gingen unter. | Mit bekannter Adresse zählt nur die Adresse; IPv6 je /64; das Protokoll nennt die Zahl der Versuche seit dem letzten Eintrag. | `test_one_address_is_locked_without_locking_the_school`, `test_failed_attempt_flood_writes_a_bounded_number_of_audit_rows` |
| S7 | niedrig | Agent fiel bei Kanalfehlern nicht auf HTTP zurück; Eingang unbegrenzt. | Nach drei Fehlschlägen Langabfrage und neuer Versuch nach 5 Minuten; Eingang auf 4 Einträge begrenzt. | `test_channel_failures_fall_back_to_the_long_poll_after_three_attempts` |
| S8 | niedrig | Verteilung: scheitert `rename`, bleibt `.part-*` im Chroot liegen. | **Offen** (Aufräumen zusammen mit der Aufbewahrungsfrist, 0.17). Der Name ist zufällig, das Chroot erlaubt kein Entkommen. | – |
| S9 | niedrig | Ratenbegrenzung gilt je Kanal-Objekt; ein Neuaufbau setzt sie zurück. | **Akzeptiert**: gebremst durch TLS-Kosten und `per_address`. | – |

Ohne Befund bestätigt: Codec (Maskierung, RSV, Fragmentierung, Größen, Steuerframes), mTLS-Identität bei Verbindungsaufbau und je Meldung, `apply_ack` (nur eigene Aufträge, einmal), Generationszähler (Client kann keine Generation vorgeben), `requeue_undelivered`, `seen.json` (Verzeichnis `/var/lib/schullinux-agent` gehört dem Agentenkonto, Datei 0600, atomar ersetzt; kein `fsync`), `enroll_address` (nur aus Loopback, Nginx überschreibt den Header), Prüfungsende, Range-Download, Upload-Aufräumen, keine neue Browserfläche (kein CSRF/XSS-Risiko).

## B. Architektur (Zustellung, Kompatibilität, Skalierung)

| Nr. | Stufe | Befund | Behebung |
| --- | --- | --- | --- |
| B1 | hoch | Eine ungefragt zugestellte Antwort ersetzte die nächste Meldung: Ereignisse („Gelesen“), Update-Fortschritt und Sperrzustand erreichten den Server nicht, der Client verwarf sie dennoch als zugestellt. | Die Meldung wird immer gesendet; wartende Zustellungen werden danach zusammengeführt (`merge`). Test `test_a_pushed_job_survives_a_reconnect_and_events_are_never_skipped`. |
| B2 | mittel | Zugestellte Aufträge im Eingang gingen bei einem Kanalfehler verloren. | Eingang liegt auf Modulebene und überlebt den Neuaufbau. |
| B3 | mittel | Leerlauf wurde durch Weckrufe zurückgesetzt (tote Kanäle sammelten sich). | Siehe S3; zusätzlich `SO_KEEPALIVE` **nicht** gesetzt (die Meldefrist von 90 s genügt). |
| B4 | mittel | `max_connections` 256: bei 200 Kanälen blieben 56 Plätze für Screenshots, Pakete und Neuverbindungen. | Standard der asynchronen Engine 600; Rückfall auf HTTP bei Verbindungsfehlern (S7). Grenze der Dateideskriptoren des Dienstes prüfen (`LimitNOFILE`). |
| B5 | mittel | `notify()` ohne Geräteliste weckt alle Kanäle (Herdeneffekt: 200 × Abfrage). | Live-Start, Live-Ende und Internetsperre wecken gezielt das betroffene Gerät. Übrige Aufrufe (Anmeldungsende, Widerruf, Löschen) bleiben breit, sind selten und fallen je Kanal durch das Ereignis zu einer Abfrage zusammen. |
| B6 | niedrig | `heartbeat_poll` schreibt (Ablauf, Zustellung) im „Lese“-Pool. | Kommentar korrigiert; Auswirkung begrenzt (kurze Sperren), kein Umbau. |
| B7 | niedrig | `first` wird nach einem Live-Push nicht erneuert. | Behoben (`deliver`). |
| B8 | niedrig | Zustellung nach Ablösung. | Behoben (S4). |

Zustellsemantik (bestätigt): keine Doppelzustellung gefunden; ein Auftrag wird höchstens einmal gesendet; nach dem ersten gesendeten Byte ohne Ergebnis wird er sichtbar `unknown` (`ack_at` zeigt, ob der Agent ihn erhalten hat); nach Serverneustart setzt `recover` zugestellte Aufträge auf `unknown`, nie auf wiederholt. **Rücksicherung einer Serversicherung:** `pending`-Aufträge verfallen nach 120 s; ein Agent 0.8.0 führt eine bekannte ID nie erneut aus (`seen.json`), ein Agent 0.7.2 nur innerhalb dieser 120 s.

Zeitgesteuertes im Kanalbetrieb: geplante Agent-Updates (`not_before`) wecken den Kanal über den vorhandenen 5-Sekunden-Beobachter des Planers; der Ablauf einer Live-Ansicht wird dem Agenten mit der nächsten Meldung bekannt (höchstens 25 s statt 5 s). Der Sitzungs-Agent erhält bei Steuerung weiterhin alle 5 s, bei offener Klick-Wartezeit alle 3 s eine Meldung.

Kompatibilität (bestätigt): Agent 0.7.2 gegen neuen Server unverändert (HTTP, zusätzliches Feld `superseded` wird ignoriert); Agent 0.8.0 gegen älteren Server oder Thread-Engine fällt bei 400/404/405/501 auf die Langabfrage zurück; Rückstufung auf 0.7.2 ist harmlos (`seen.json` wird ignoriert).

## C. Dateiübertragung (Sicherheitsprüfung gegen ebbbde9)

| Nr. | Stufe | Befund | Stand |
| --- | --- | --- | --- |
| 1 | hoch | Fehler beim Einsammeln (belegte Plätze, volle Platte) brach das Prüfungsende ab: nicht gesperrt, Prüfung blieb `running`. | **Behoben**: Nachricht und Sperre laufen immer; danach wird der Fehler gemeldet, die Prüfung bleibt offen, ein Sicherheitsprotokolleintrag entsteht (`test_exam_end_still_locks_when_collecting_fails`). |
| 2 | mittel | Beim manuellen Ende fehlen Speicherungen der letzten Minute (Abgleich nur einmal je Minute). | **Serverseitig behoben** (siehe F): Client schreibt sofort ein Manifest (Path-Unit), der Server wartet gemeinsam bis 90 s auf ein frisches, vollständiges Manifest und prüft Name, Größe und SHA-256; fehlt es, ist das Ergebnis „unverifiziert“, nie „ok“. **Oberfläche (REA) offen.** |
| 3 | mittel | Bearbeitete Dateien in `~/Unterricht` werden jede Minute durch das Original ersetzt (Schülerarbeit geht verloren). | **Behoben im Code** (Entscheidung Andreas): bearbeitete Dateien werden nie ersetzt; getrennte Verzeichnisse Original (`~/Unterricht`) / Arbeit (`~/Arbeitsdateien`) / Abgabe (`~/Abgabe`), siehe `DATEIVERZEICHNISKONZEPT.md`. Praxisprüfung auf echtem Xubuntu-Client offen. |
| 4 | mittel | Verteilung nicht atomar; abgebrochene Übertragung hinterließ eine abgeschnittene Datei, die der Abgleich weiterverteilte. | **Behoben**: `.part` und Umbenennen (`test_distribution_writes_a_part_file_and_renames_it`). **Vor Praxis prüfen:** ob `rename` im Chroot mit `-rm` davor zuverlässig ersetzt (posix-rename). |
| 5 | mittel | Keine Aufbewahrungsfrist und keine Mindestreserve für `uploads/` und `collections/`; ZIPs mit personenbezogenen Daten bleiben liegen. | **Behoben im Code** (Entscheidung Andreas): 30/30/90 Tage, administrativ konfigurierbar (`/api/retention`, `manage.py retention-*`), Export-Liste, nie Löschen laufender Aufträge oder ungesicherter Prüfungsabgaben, Mindestreserve (HTTP 507). Oberfläche für die Einstellung: 0.17.0 (REA). |
| 6 | niedrig | Abgebrochener Upload hinterließ eine Teildatei. | **Behoben** (`test_incomplete_upload_leaves_no_partial_file`). |
| 7 | niedrig | Namen mit `' & # ! [ ] @ = ; % ~` werden nicht eingesammelt und im Prüfungsprotokoll nicht gezählt; NFC/NFD-Dubletten. | Teilweise: das Protokoll zählt übersprungene Namen mit; Namensbereinigung offen. |
| 8 | niedrig | Uploads haben keinen Besitzer; deutsche Dateinamen werden abgelehnt. | **Offen**. |

Wiederaufnahme und Fortschritt: Download des Einsammelarchivs unterstützt jetzt `Range` (206/416, `Accept-Ranges`). Upload, Verteilung und Einsammeln laufen weiterhin synchron in einer Anfrage ohne Fortschritt; Wiederaufnahme von Uploads erfordert ein asynchrones Auftragsmodell, Upload in Stücken mit Offset und Nginx-Konfiguration (`proxy_request_buffering`), siehe ROADMAP.md (0.17).

## D. Client-Einrichtung (Befunde aus 0.14.0)

| Befund | Stand |
| --- | --- |
| `pgrep -f schullinux-session-agent` durch Schülerprozess fälschbar | **Behoben**: Prüfung über `/proc/<pid>` (alle UIDs = Schüler, `exe` ein root-eigener Systeminterpreter, Kommandozeile genau Interpreter und installierter Pfad, Datei root-eigen und nicht schreibbar). **Rest:** Anzeige, keine Sicherheitsgrenze; ein Prozess mit echtem Interpreter und nachgebauter Kommandozeile bleibt möglich. |
| `update_keys` der Schulkonfiguration nicht verglichen | **Behoben**: Abgleich nach Schlüssel-Fingerabdruck gegen `/etc/schullinux-update/trust` und `revoked` (`update_keys_mismatch`, `update_keys_invalid`, `update_keys_extra`); nie eine Übernahme. Wirkt erst mit neuem Client-Paket (.deb, bei `/prepare-release`). |

## E. Zertifikatserneuerung der Clients (geprüft, nicht umgesetzt)

**Ist-Stand:** Client-Zertifikate gelten 825 Tage und werden nicht erneuert (AGENT_PROTOCOL.md, „Zertifikate“); der Agent kennt weder Ablaufdatum noch Erneuerung, der Server zeigt das Ablaufdatum nicht an. Ohne Erneuerung fallen alle Geräte nach etwa 2,3 Jahren nach der Registrierung aus (Neuregistrierung nötig).

**Entwurf (nicht implementiert, 0.17):** 1. Der Agent prüft `notAfter`; bei weniger als 60 Tagen erzeugt er lokal Schlüssel und Antrag. 2. `POST /v1/renew` (mTLS mit dem gültigen Zertifikat): der Server prüft `ACTIVE_SQL`, signiert unter `ENROLL_SIGNING` und speichert den neuen Fingerabdruck als `next_fingerprint`. 3. Der Agent legt `client.crt.new`/`client.key.new` atomar ab und baut den Kanal mit dem neuen Zertifikat auf; scheitert das, gilt das alte weiter. 4. Bei der ersten gültigen Meldung mit dem neuen Zertifikat setzt der Server `certificate_fingerprint`, verwirft den alten und beendet den alten Kanal (4409). 5. `revoke` und Löschen entfernen beide Fingerabdrücke; je Gerät höchstens eine Erneuerung je 24 Stunden mit Protokolleintrag. 6. Tests: doppelter Antrag, Absturz zwischen Antrag und Umstellung, Widerruf während der Erneuerung, alter Agent ohne Erneuerung. Die Erneuerung der CA (10 Jahre) ist ein eigenes Thema.

## Nicht geprüft
Das Verhalten auf echter Hardware, im Schulnetz hinter NAT und mit Roaming-WLAN; Ablauf des Updates 0.7.2 → 0.8.0 an einem echten Client (nur Pakettests); Nginx-Setzen von `X-Real-IP` in bestehenden Installationen; Dauerbetrieb über Tage.

## F. Unabhängige Nachprüfung der Korrekturen (18.12.2026)

Drei getrennte, schreibgeschützte Prüfdurchläufe des `security-reviewer` gegen den Arbeitsbaum (Kanal und Zustellung; Registrierung, Nginx-Skript, Schlüsselwerkzeug, Browsertest; Dateiübertragung, Aufbewahrung, Prüfungsabschluss, Client). **Alle zuvor als behoben gemeldeten hohen und mittleren Befunde (A: S1–S4, S7; B: B1–B5; C: 1, 4, 6; Registrierung; Prüfungsende; Generationszähler; `settle`; `apply_ack`) sind bestätigt.** Die Prüfer fanden neue Punkte; Stand der Behebung:

| Nr. | Stufe | Befund (neu) | Stand |
| --- | --- | --- | --- |
| F1 | mittel | Client-Eingang des Kanals verlor bei mehr als vier Pushes hintereinander still Aufträge (`deque(maxlen=4)`). | **Behoben**: Eingang je Auftrag, bis 64, nach ID entdoppelt; Test `merge` mit 6 Pushes. Agent-Paket 0.8.0 neu gebaut. |
| F2 | mittel | Begrenzung der Registrierung fiel offen aus, wenn Nginx `X-Real-IP` nicht setzt (Angreifer wechselt den Header; globale Sperre griff nicht). | **Behoben**: zusätzliche gemeinsame Obergrenze (600 Fehlversuche je 10 min), Hinweistext in `update.sh` richtiggestellt. Der Header wird nur von vertrauenswürdigen Proxys gelesen. |
| F3 | mittel | „Archiv gesichert“ (`downloaded_at`) entstand zu früh (`bytes=-1`, abgebrochener Download). | **Behoben**: nur vollständige 200-Antwort oder Bereich Byte 0 bis Ende. **Restrisiko:** hinter Nginx-Pufferung und bei `X-Accel` bedeutet der Vermerk „Server hat vollständig übergeben“, nicht „Browser hat gespeichert“ (im API-Vertrag dokumentiert; ausdrückliche Bestätigung durch die Lehrkraft ist für 0.17.0 vorgesehen). |
| F4 | mittel | Manifest-Wartezeit je Gerät summierte sich (60 Geräte > `proxy_read_timeout`). | **Behoben**: gemeinsame Gesamtfrist 90 s ab Beginn des Einsammelns, Abfrage parallel; Test mit 60 Geräten < 66 s. |
| F5 | niedrig | `::ffff:`-Adressen fielen in einen Topf. | **Behoben** (normalisiert). |
| F6 | niedrig | Nginx-Skript: Regex konnte falschen Block treffen; Testhaken im root-Skript. | **Behoben**: nur der Block mit `proxy_pass http://127.0.0.1:8000` wird geändert; Prüfhaken nur mit `SCHULLINUX_TEST_MODE=1`. |
| F7 | hoch (Organisation) | Entwicklungsschlüssel ist der einzige Vertrauensanker; Sperre fiel offen aus; Pfadprüfung umgehbar. | **Im Werkzeug behoben**: Erlaubnisliste `release-keys.txt` (leer; fehlt sie, kein Release-Bau), `check --release` verlangt, dass kein Entwicklungsschlüssel in `deployment/trust/` liegt, Pfadprüfung per Dateisystemvergleich und Git-Arbeitsbaum. **Organisatorisch offen:** Release-Schlüssel erzeugen und freigeben, Übergang gemäß `UPDATE_SECURITY.md`. |
| F8 | niedrig | `LimitNOFILE` nur dokumentiert. | **Behoben**: `LimitNOFILE=4096` in `systemd/schullinux.service`. Warnung beim Start nicht umgesetzt. |
| F9 | niedrig | Datenbankfehler im Kanal erzeugte einen Traceback und ließ den Auftrag zwischen Zustellung und `settle` hängen. | **Behoben (Teil)**: `sqlite3.Error` schließt den Kanal sauber; der Auftrag bleibt `delivered`/`unknown` (nie wiederholt). |
| F10 | niedrig | Aufbewahrung sah laufende Übertragungen anderer Prozesse nicht (`manage.py retention-run`). | **Behoben**: geteilte Sperre `DATA/.transfer.lock` in `transfer_lane`, `retention_run` nimmt die exklusive Sperre. |
| F11 | niedrig | Meldung „älterer Client“ nach Profilreset irreführend. | **Behoben**. |
| F12 | niedrig | Frische des Manifests hängt an der Client-Uhr (5 s Toleranz). | **Akzeptiert, offen**: Entwurf mit Nonce-Datei (Server legt vor dem Warten per SFTP eine Nonce ab, Client trägt sie ins Manifest ein) für 0.17.0. |
| F13 | niedrig | 0555 auf `~/Unterricht` ist keine Sicherheitsgrenze (der Schüler besitzt den Ordner). | **Dokumentiert**; die Erkennung bearbeiteter Dateien schützt unabhängig davon. |
| F14 | niedrig | IPv6-/64 sperrt im Schul-LAN alle IPv6-Clients 300 s; Rennfenster `is_current`/`deliver_job` (Folge: `unknown`); Frame-Zähler zählt Meldungen doppelt. | **Akzeptiert**, dokumentiert. |

Nicht prüfbar ohne Praxisumgebung: echtes Nginx (mehrere vhosts, Pufferung), `rename` im SFTP-Chroot nach `-rm`, Path-Unit nach Profilreset, LibreOffice mit 0555, Netz mit NAT/WLAN-Roaming, Speicherverbrauch bei 600 Kanälen, Verhalten von `sftp ls -1` mit Punktdateien.
