# Praxisabnahme 0.14.0 (Geräteeinrichtung)

Diese Liste ist **noch nicht durchgeführt**. Alles bis hierhin ist nur automatisch mit Attrappen geprüft (docs/TESTING.md). Erst nach Abschluss dieser Liste darf 0.14.0 als praktisch erprobt bezeichnet werden. Ein Punkt gilt nur als bestanden, wenn das Ergebnis am echten Gerät beobachtet wurde.

## Testumgebung

| Gerät | Adresse | Hinweis |
| --- | --- | --- |
| Managementserver | 10.1.1.26 | nur Testumgebung; im Code nirgends fest eingetragen, das Dashboard nutzt die Adresse des Browsers |
| Vorhandener Testclient (Terra) | 10.1.1.195 | Agent 0.7.x, bereits registriert |
| Neuer Testclient | dynamisch | frisches Xubuntu, **kein** Zugang zu GitHub |
| Administrationsgerät | iPad, Safari | Hoch- und Querformat, Touchbedienung |

Vorbereitung: Sicherung des Servers prüfen (`ls /var/backups`), Name des Testschülers und ein Lehrer-Konto bereithalten, keine Produktivdaten verwenden.

## Szenarien

Für jedes Szenario: Ergebnis (bestanden / nicht bestanden / nicht durchführbar), Beobachtung, Datum.

1. **Server aktualisieren.** `sudo schullinux-update v0.14.0`. Erwartung: Update ohne Fehler, Dashboard zeigt 0.14.0, Anmeldung, Geräte, Räume, Benutzer, Agenten, Zertifikate, Einstellungen unverändert. Bei Fehler: automatische Wiederherstellung (Rollback-Anleitung).
2. **Vorhandenen Client prüfen.** Terra bleibt nach dem Serverupdate online (Geräteübersicht, Live-Ansicht), ohne Neuregistrierung.
3. **Bestehenden Agenten zentral aktualisieren.** Agenten und Updates: Paket prüfen, freigeben, Pilot, dann Rest. Version und Rollback-Sicherung werden angezeigt.
4. **Neuen Xubuntu-Client ohne GitHub einrichten.** Dashboard-Assistent Schritt 1 bis 3, Paket über die Adresse `/setup` herunterladen und per Doppelklick installieren; Netz zu GitHub gesperrt.
5. **Ohne Fingerabdruck registrieren.** Methode A (gesichertes HTTPS) oder B (Schulkonfiguration vom Stick). Keine 64-stellige Eingabe, kein Terminal. Zeigt der Browser eine Zertifikatswarnung, Methode B verwenden und notieren.
6. **Alle gewählten Funktionen prüfen.** Schritt 5: jede Zeile mit Zustand und Stufe; „Der Sitzungsdienst wird nach der nächsten Anmeldung des Schülers verfügbar“ vor der Anmeldung. Abweichungen zwischen Anzeige und Wirklichkeit notieren.
7. **Schüler ab- und anmelden.** Sitzungsdienst startet, Benutzererkennung erscheint im Dashboard.
8. **Live-Bildschirm und Benutzeranzeige.** Vorschau, Live-Ansicht, angemeldeter Benutzer.
9. **Fernsteuerung.** Nur wenn gewählt; rote Anzeige am Gerät, Ende nach spätestens 5 Minuten.
10. **Datei verteilen und einsammeln.** Ordner Unterricht und Abgabe, ZIP, keine stillen Löschungen.
11. **Internetsperre** aktivieren und aufheben; Status vom Gerät.
12. **Wartungsverbindung** prüfen (Status, ein Prüflauf ohne Installation).
13. **Schülerprofil zurücksetzen** (nach Abmeldung, vor LightDM).
14. **Client neu starten**, 15. **automatische Wiederverbindung**: Gerät erscheint ohne Eingriff wieder online.
16. **Fehlerhafte Einrichtung reparieren.** Absichtlich eine Voraussetzung stören (zum Beispiel Sitzungsdienst deaktivieren), Diagnose im Dashboard und am Gerät, `SchulLinux Einrichtung` → Reparieren. Geräteidentität bleibt erhalten.
17. **Registrierung widerrufen und kontrolliert wiederholen.** Widerruf im Dashboard, neuer Code, Neuregistrierung (`--reenroll`), altes Zertifikat ist ungültig.

## Zusätzlich für 0.14.0

- **GTK-Einrichtungsprogramm** auf echtem Xubuntu: Menüeintrag, Passwortabfrage (Polkit), Codefeld (Einfügen, automatische Trennstriche), Anzeige vorhandener Registrierung, keine versehentliche Neuregistrierung. Das Programm wurde bisher **nie ausgeführt**, nur seine Logik wurde getestet.
- **QR-Code** mit Tablet und Telefon scannen (Dekodierung wurde bisher nur mit OpenCV geprüft).
- **Mehrere Geräte:** Namensschema, Codes je Gerät, Druck der Liste (iPad-Druckdialog), Gültigkeitshinweis.
- **Image-Vorbereitung:** `sudo schullinux-client-setup --prepare-image` auf einem Testgerät, Klon starten, neue Identität entsteht.
- **Browser:** Firefox und echtes Safari auf dem iPad. Die automatische Prüfung lief nur mit Chrome. WebKit ersetzt keine Safari-Abnahme.
- **Ressourcen:** Raspberry Pi 5 als Server, 25 und 50 gleichzeitig eingerichtete Clients (Lasttests bisher nur simuliert, docs/TESTING.md).
