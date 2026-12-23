# Prüfliste Browser: Safari (Mac, iPad) und Firefox, v0.17.0

Freigabebedingung 4 in `docs/PRAXISABNAHME_0.17.0.md` und C17-016 (Bedienung auf schmalen Fenstern). Dauer etwa 30 bis 45 Minuten.

## Vorbereitung

- Testserver `https://10.1.1.26:8443`, Geräte 3 und 4 eingeschaltet und am Netz. Mac und iPad im selben Netz.
- Die Zertifikatswarnung des Testservers einmal bestätigen.
- Testkonto für eine Lehrkraft: wird vor dem Test angelegt und danach gelöscht.
- Zwei Dateien: eine kleine mit Umlauten im Namen (z. B. `Übung Käfer.txt`) und eine große knapp unter 100 MB (z. B. ein Video).
- Ergebnis je Zelle: `ok`, `Fehler` (mit Uhrzeit, kurzer Beschreibung, Foto) oder `nicht geprüft`.

## Prüfschritte

| Nr. | Schritt | Erwartet | Safari Mac | Safari iPad | Firefox |
| --- | --- | --- | --- | --- | --- |
| 1 | Anmelden | „Übersicht“ erscheint, Version 0.17.0 in der Seitenleiste | | | |
| 2 | „Übersicht“: beide Geräte | Vorschaubilder erscheinen und aktualisieren sich | | | |
| 3 | Gerät antippen, „Nachricht“ senden | Fenster am Gerät, Ergebnis „erfolgreich“ | | | |
| 4 | „Sperren“, dann „Entsperren“ | Gerät wird gesperrt und wieder frei | | | |
| 5 | Live-Bildschirm öffnen, „Screenshot“, „Vollbild“, „Schließen“ | Bild flüssig, Screenshot wird angeboten, zurück ohne Hänger | | | |
| 6 | „Fernsteuern“: Maus und Tastatur (nur falls am Gerät freigegeben) | Eingaben kommen an; auf dem iPad auch über „Tastatur“ | | | |
| 7 | „Dateien“: kleine Datei wählen, an beide Geräte verteilen | Auftrag fertig; Name mit Umlauten unverändert in `Unterricht` | | | |
| 8 | Große Datei hochladen und verteilen | Fortschritt läuft, keine Fehlermeldung | | | |
| 9 | Während des Uploads WLAN 10 s aus und wieder ein | „Verbindung unterbrochen. Neuer Versuch …“, danach fertig | | | |
| 10 | Während des Uploads Browser schließen, neu öffnen, dieselbe Datei wählen | „Der Upload wird bei … fortgesetzt.“ | | | |
| 11 | Materialbibliothek: Material hochladen, suchen, herunterladen | Eintrag erscheint, Download lässt sich öffnen | | | |
| 12 | „Prüfung“ starten (5 Minuten, eine Datei) | Nachricht am Gerät, Datei in `Unterricht`, Karte unter „Laufende Prüfungen“ | | | |
| 13 | Am Gerät eine Datei in `Abgabe` speichern, „Hinweis senden“ | Hinweis erscheint am Gerät | | | |
| 14 | „Prüfung beenden“ mit Einsammeln und Sperre | Ergebnis je Gerät „vollständig“, Geräte gesperrt | | | |
| 15 | ZIP herunterladen und öffnen | Abgabe enthalten (iPad: in „Dateien“ speicherbar) | | | |
| 16 | „Archivierung bestätigen“, „Abmelden“ | Bestätigung sichtbar; danach nur noch die Anmeldeseite | | | |

Geräte nach Schritt 14 mit „Entsperren“ wieder freigeben. Schritte 9 und 10 gelingen nur, solange der Upload noch läuft; ist das Netz zu schnell, „nicht geprüft“ eintragen.

## iPad und schmale Fenster (C17-016)

| Nr. | Prüfung | Querformat | Hochformat | Geteilter Bildschirm (schmal) |
| --- | --- | --- | --- | --- |
| A | Alle Menüpunkte erreichbar | | | |
| B | Titel, Knöpfe und Dateifeld überlappen nicht | | | |
| C | Dialoge (Nachricht, Prüfung beenden) vollständig sichtbar und bedienbar, auch mit Bildschirmtastatur | | | |
| D | Gerätekarten und Knöpfe mit dem Finger sicher zu treffen | | | |

## Zurückmelden

Geräte, Browser- und Systemversionen notieren, dazu je Fehler Nummer, Browser, Uhrzeit und Foto. Die Uhrzeit reicht, um den Vorgang im Serverprotokoll zu finden.
