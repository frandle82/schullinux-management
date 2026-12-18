# Agenten und Updates (ab 0.13.0, seit 0.14.0 im Bereich Geräteeinrichtung)

Dashboard → **Geräteeinrichtung → Agenten und Updates** (nur Administratoren; die API erzwingt Rolle und CSRF-Token zusätzlich). Hier werden alle SchulLinux-Agenten zentral aktualisiert. Ablauf, Zustände und Sicherheit: [AGENT_UPDATE.md](AGENT_UPDATE.md), [UPDATE_SECURITY.md](UPDATE_SECURITY.md).

## Bedienung (Dashboard im Browser, jede Lehrkraft-/Administratoransicht, kein Installieren am Lehrergerät)
1. **Pakete prüfen**: liest `agent-packages/` auf dem Server ein, prüft Signatur und Prüfsummen. Ein neues Paket ist erst nach **Freigeben** verteilbar.
2. Zähler oben: Geräte, Aktuell, Veraltet, Offline, Läuft, Fehlgeschlagen.
3. Geräteliste mit Filter nach Raum: Agent-Version, Zustand, Kompatibilität (Hinweis „Einmalige Installation des neuen Agenten nötig“ für Agenten ohne Update-Fähigkeit).
4. Auswahl: einzeln, mehrere, **Veraltete auswählen**, Raumfilter plus „alle angezeigten“, oder **Alle veralteten aktualisieren**.
5. Optionen: **Pilotgerät** (das erste Gerät läuft allein; der Rest erst nach Erfolg und Ihrer Freigabe), **Gleichzeitig** (Standard 4, höchstens 8), **Zeitplan** (optional, Ortszeit des Browsers).
6. Geräte, die offline sind, bleiben in der Warteschlange (Zustand „Offline (wartet)“) und werden beim nächsten Kontakt versorgt; ein Auftrag verfällt nach 7 Tagen.
7. Fehlgeschlagene Geräte: **Fehlgeschlagene wiederholen**. **Vorherige Version wiederherstellen** nutzt die lokale Sicherung des Clients (die letzten 3 Stände).
8. **Verteilungen**: Stand je Verteilung, Fortsetzen (nach Pilot oder Fehlerstopp), Abbrechen. **Verlauf**: jede Aktualisierung je Gerät mit Fehlertext.

## Zustände
Aktuell, Update verfügbar, Geplant, Wartet, Lädt herunter, Prüft Signatur, Sichert, Installiert, Startet neu, Prüft Funktion, Erfolgreich, Fehlgeschlagen, Setzt zurück, Zurückgesetzt, Offline (wartet), Gesperrt. „Erfolgreich“ meldet der Server erst, wenn der **neue** Agent mit der erwarteten Version über sein gültiges Zertifikat beim Server eingegangen ist und der Updater die Funktionsprüfung bestanden hat.

## Zurückgestellt statt gestört
Ein Gerät wird nicht aktualisiert, solange eine Prüfung, Fernsteuerung, Präsentation/Live-Ansicht, Dateiübertragung oder ein anderer Auftrag läuft oder der Speicher knapp ist. Die Anzeige nennt den Grund; das Gerät kommt später wieder dran.

## Alte Agenten (0.6.0 und älter)
Agenten ohne Update-Fähigkeit können sich nicht selbst aktualisieren. Einmalig am Client: [CLIENT_UPDATE.md](CLIENT_UPDATE.md) (`sudo schullinux-client-setup --migrate`). Danach geschieht jede weitere Aktualisierung zentral.

## Betriebsart und Benutzeranzeige
Die Spalte „Benutzer“ der Gerätekarte kommt ausschließlich aus der Agent-Meldung: Name, „Niemand angemeldet“, „Offline“, „Status unbekannt“, „Nicht registriert“, „Agent-Update erforderlich“. Veyon wird dafür nie befragt (VEYON_MIGRATION.md).
