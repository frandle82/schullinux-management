# Anleitungen zu 0.14.0

Jeder Befehl nennt Ausführungsort, Benutzer und Berechtigung. Stand: automatisch getestet, **noch nicht praktisch abgenommen** (archiv/PRAXISABNAHME_0.14.0.md).

## 1. Serverupdate von 0.13.2 auf 0.14.0

| Ausführungsort | Benutzer | Berechtigung | Befehl |
| --- | --- | --- | --- |
| Managementserver | Administrator des Servers | sudo | `sudo schullinux-update v0.14.0` |

Voraussetzung: Das Release `v0.14.0` ist veröffentlicht (noch **nicht** geschehen, siehe RELEASING.md). Das Update sichert Anwendung, Datenbank und Konfiguration nach `/var/backups/schullinux-XXXXXXXX`, aktualisiert nur Anwendung und Dienstdatei, prüft danach `/api/health` auf die Zielversion und stellt bei einem Fehler den vorherigen Stand selbsttätig wieder her. Datenbank, Benutzer, Geräte-IDs, Räume, Agentenregistrierungen, Zertifikate, Zertifizierungsstellen, TLS- und Nginx-Konfiguration, SSH-Schlüssel, Transfer- und Wartungskonfiguration sowie die Update-Vertrauensschlüssel bleiben unberührt. 0.14.0 legt nur neue Tabellen (`onboarding_*`) an und ändert keine bestehende. Bestehende Clients bleiben erreichbar; eine Neuregistrierung ist nicht nötig.

Danach: Dashboard zeigt 0.14.0, Geräteeinrichtung → Neues Gerät einrichten → Schritt 1 muss ohne roten Pflichtpunkt durchlaufen. Das Client-Paket `schullinux-client_0.14.0_all.deb` liegt unter `agent-packages/client/`; ein älteres Paket auf dem Server wird nicht verwendet, sobald ein neueres vorhanden ist.

## 2. Erste Clientregistrierung
Siehe [CLIENT_INSTALLATION.md](CLIENT_INSTALLATION.md): Dashboard-Assistent in fünf Schritten, am Computer das Programm „SchulLinux Einrichtung“.

## 3. Bestehende Clients aktualisieren
Siehe [CLIENT_UPDATE.md](CLIENT_UPDATE.md). Clients mit Agent 0.7.x: ausschließlich zentral unter Geräteeinrichtung → Agenten und Updates (Pilot, raumweise, höchstens vier gleichzeitig, Sicherung der Vorversion, automatische Rücknahme bei fehlgeschlagenem Start, Verlauf). Unvermeidbare Ausnahmen zeigt das Dashboard je Gerät an: Agent älter als 0.7.0 (einmalige Übernahme am Client), offline (wird nachgeholt), Prüfung oder Fernsteuerung läuft (zurückgestellt).

## 4. Einen ganzen Computerraum einrichten
1. Image vorbereiten (optional): Referenzcomputer installieren, `sudo schullinux-client-setup --prepare-image`, Image ziehen. Kein Registrierungszustand gelangt ins Image.
2. Dashboard → Geräteeinrichtung → **Mehrere Geräte einrichten**: Schema `PC-{nummer}`, Anzahl, Raum, Funktionen → „Namen prüfen“ → „Geräte anlegen“.
3. Am ersten Computer das Programm „SchulLinux Einrichtung“ öffnen. Wenn alle Computer bereit sind: „Alle Codes erzeugen“ (jeder Code gilt 15 Minuten und einmal) oder je Gerät „Code erzeugen“. „Liste drucken“ gibt Name und Code je Gerät aus. Gedruckte Liste sofort verwenden und vernichten.
4. Fortschritt: Tabelle im selben Bereich und Laufende Registrierungen; abgelaufene Codes erneuern, offene widerrufen.

## 5. Fehlerbehebung
| Anzeige | Ursache | Maßnahme |
| --- | --- | --- |
| Schritt 1: Agentendienst nicht aktiv | `/etc/schullinux/agent.json` fehlt oder `enabled` ist nicht `true` | deployment/README.md; danach `sudo systemctl restart schullinux` |
| Schritt 1: Serveradresse ist localhost | `server_names` nennt eine nur lokale Adresse | die Adresse im Schulnetz eintragen |
| Schritt 1: Paketsignatur ungültig | Datei verändert oder Schlüssel fehlt | Paket neu beziehen (`schullinux-update`) |
| „Serveridentität nicht bestätigt“ am Computer | Zertifikat geändert oder Browserwarnung | Schulkonfiguration vom Datenträger verwenden; Code wird nicht gesendet |
| Code abgelehnt | abgelaufen, schon benutzt, widerrufen | im Dashboard neuen Code erzeugen |
| Gerät „gesperrt“ | Registrierung widerrufen | Diagnose und Reparatur → Registrierung ersetzen, neuer Code |
| „Der Sitzungsdienst wird nach der nächsten Anmeldung des Schülers verfügbar“ | kein Fehler | Schüler einmal anmelden |
| Gelb oder rot in der Funktionsprüfung | Meldung des Computers | Diagnose und Reparatur; am Computer `sudo schullinux-client-setup --repair` |

## 6. Rollback
- **Server:** automatisch bei einem fehlgeschlagenen Update. Manuell: Dienst stoppen, `/var/backups/schullinux-XXXXXXXX/code` nach `/opt/schullinux` und `.../data` nach `/var/lib/schullinux` zurückkopieren, Unit und Launcher aus der Sicherung zurückholen, Dienst starten (WIEDERHERSTELLUNG_0.12.0.md). Rückstufungen verweigert der Updater.
- **Betrieb ohne Agent-Aufträge:** Dashboard → Steuerung → Betriebsart `legacy`.
- **Client:** Agenten und Updates → Vorherige Version wiederherstellen; manuell `.bak`-Dateien in `/usr/local/libexec/` zurückkopieren und `sudo systemctl restart schullinux-agent`.
- **Einrichtung eines Geräts abbrechen:** Code widerrufen; ein nie registriertes Gerät kann im Dashboard wieder verworfen werden.
