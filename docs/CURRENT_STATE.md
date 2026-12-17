# Aktueller Stand

**Veröffentlicht:** 0.11.0 (17. Dezember 2026, Tag `v0.11.0` auf `6a490e1`, GitHub-Release, **nur für den Testserver und ohne Praxisabnahme**, Entscheidung Andreas). Enthält 0.9.2 (Stabilisierung, Datensicherheit), 0.10.0 (bewegte Vorschauen) und 0.11.0 (Fernsteuerung, je Client standardmäßig aus). Weder auf dem Server noch auf Clients installiert; automatisch nur gegen Attrappen getestet. Abnahme: [TESTPROZEDUR.md](TESTPROZEDUR.md). Aufgaben: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), Änderungen: CHANGELOG.md.

Die folgenden Absätze beschreiben ältere Stände; maßgeblich für die Versionshistorie ist CHANGELOG.md (dort veröffentlicht bis 0.11.0).

Älterer Stand: Veröffentlicht war **0.6.1** (16. Dezember 2026, Tag `v0.6.1` auf `c1c570f`, auf dem Server eingespielt, keine Migration). `main` enthält danach weitere, noch **nicht veröffentlichte und nicht praktisch geprüfte** Änderungen (CHANGELOG.md, „Unveröffentlicht“).

0.9.1 behebt den Verbindungsaufbau der Live-Ansicht. Praktisch bestätigt (16. Dezember 2026, 0.9.0 mit Testfassung): bewegtes Bild an Mac und iPad, sichtbarer Hinweis, Betrieb mit Internetsperre, 5–8 % CPU am Client.

0.9.0 wird für den Testserver veröffentlicht: Live-Einzelansicht (docs/LIVE_VIEW.md), praktisch noch nicht geprüft. Kartenströme fehlen.

0.8.0 wird ebenfalls ohne vollständige Abnahme nur für den Testserver veröffentlicht (Entscheidung Andreas): Korrektur des nftables-Kettennamens und Schulnetze im Dashboard. Bestanden sind A.7–A.10 (docs/PRAXISABNAHME.md); die Netzeinstellung ist nur automatisch getestet.

0.7.0 wurde abweichend von RELEASING.md ohne vorherige Praxisabnahme veröffentlicht (Entscheidung Andreas, nur für den Testserver). Sie enthält Phase 1 und 2 der Veyon-Ablösung (gemeinsame Geräteauswahl, Agent-Registrierung und -Status, Internetsperre über den Agenten) , nur automatisch getestet. Weder der Installer noch der Agent liefen auf einem echten Debian-Server oder Xubuntu-Client.

## Praktisch bestätigt
- Wartungskanal an einem Testclient (Ubuntu 26.04.1), 2026-12-15 durch Andreas: Status, Updates prüfen, Updates installieren (bei angemeldetem Schüler verweigert, nach Abmeldung erfolgreich), Neustart, Doppelstart, Kanalsperre.
- Abnahme 0.6.1 (TESTING.md, „Praxisabnahme 0.6.1“): Wartung samt Anzeige "Neustart läuft".
- SFTP-Verteilung und Abgabeabruf mit einem Xubuntu-Testclient (frühere Version).

## Nicht praktisch bestätigt
Ablauf und Ergebnisse gehören in [PRAXISABNAHME.md](PRAXISABNAHME.md).
- Live-Bild, Einzelansicht, Screenshots mit echtem Veyon.
- Veyon-Aktionen: Sperren/Entsperren, Nachricht, Programm, Webseite, Eingabesperre, Abmelden, Neustart, Herunterfahren. Die WebAPI liefert für Befehle kein Ergebnis; „erfolgreich“ heißt nur, dass die WebAPI den Aufruf angenommen hat.
- Präsentationsmodus (insbesondere, ob die Demo nach dem Schließen der WebAPI-Verbindung weiterläuft), Prüfungsmodus, Wake-on-LAN im Schulnetz.
- Anmeldung über HTTPS:8443 und Dateiübertragung als Teil einer Abnahme, Profil-Reset.
- `deployment/server/maintenance-add-client.sh` an einem echten Client (nur Attrappen).
- Last mit 20–50 Geräten.
- Aus den unveröffentlichten Änderungen: wiederverwendete WebAPI-Leseverbindungen, parallele Aktionen, mehrthreadiger Server, optionale verkleinerte Vorschaubilder (`preview_width`).

## Bekannte Grenzen
- Fernsteuerung nur über den eigenen Agenten (0.11.0, je Client freizuschalten, noch nicht abgenommen); Grenzen in REMOTE_CONTROL.md. Die Veyon-WebAPI 4.11.7 hat dafür keinen Endpunkt.
- Kein Programmfilter. Die Internetsperre ist nur gegen Attrappen getestet (Grenzen in deployment/README.md, „Internetsperre“). Das automatische Prüfungsende ist nur gegen Attrappen getestet; nach einem Fehler wird es nicht wiederholt, die Prüfung bleibt zum Beenden von Hand offen.
- Die Veyon-WebAPI erlaubt standardmäßig 32 gleichzeitige Verbindungen. Die Anwendung teilt sie in 10 für Befehle, 18 offene Leseverbindungen und 2 einmalige Abrufe auf; 2 bleiben frei. Sind mehr Vorschauen gleichzeitig sichtbar, kosten die überzähligen je Abruf wieder 2 s Anmeldung (siehe deployment/README.md, „Viele Geräte“).
- Server: `wsgiref` mit einem Thread je Anfrage, höchstens 32 gleichzeitig. Reine Standardbibliothek, kein eigenständiger Produktions-WSGI-Server.
- Kein Fehlversuchszähler bei Anmeldung und Passwortwechsel. Passwortprüfungen laufen weiterhin nacheinander.

## Offen
- 0.9.2 (SFTP-Abgleich, Profilreset, Abgabensicherung, Liveansicht) am echten Client abnehmen (PRAXISABNAHME.md, P1). Installierte Clients laufen bis zur Neuinstallation mit dem alten, angreifbaren Stand.
- Restrisiken aus der Sicherheitsprüfung (niedrig): zurückgeholte Abgaben erscheinen beim aktuellen Gerät (Präfix `frueher-` zeigt die Herkunft); die polkit-Sperre gegen linger wirkt erst ab polkit 0.106; Prozesse unter Sub-UIDs werden nur über das Beenden der Benutzer-Slice erfasst.
- Uploads zum Verteilen erlauben weiterhin keine Umlaute im Dateinamen.
- `scripts/install.sh` wurde nicht auf einem leeren Server erprobt und installiert das Verzeichnis `client/` nicht (nur `scripts/update.sh` tut das).
- Keine kryptografische Prüfung der Release-Tags durch den Launcher.

## Verlauf
Funktionsumfang je Version steht in [CHANGELOG.md](../CHANGELOG.md). Die GitHub-Releases haben keine Release-Assets; Updates laufen über den Git-Tag (`sudo schullinux-update vX.Y.Z`).
