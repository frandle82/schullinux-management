> **Historisch (0.13.0).** Seit der Stabilisierung von 0.17.0 sind Betriebsarten und Veyon-Anbindung entfernt; maßgeblich ist [VEYON_DEPENDENCIES.md](../VEYON_DEPENDENCIES.md).

# Betrieb ohne Veyon (0.13.0)

## Betriebsarten
`agent-first` (Standard bei Updates, bestehende Einstellung bleibt), `agent-only` (Standard bei **Neuinstallation** über `scripts/install.sh`, setzbar im Dashboard unter Steuerung oder mit `manage.py set-control-mode agent-only`), `legacy`. In `agent-only` verbindet sich der Server nie mit Veyon (weder Port 11100 noch WebAPI 11080). Vorhandene Veyon-Installationen und -Schlüssel werden nie gelöscht oder verändert; die Veyon-Rückfälle lassen sich mit `agent-only` vollständig abschalten.

## Funktionsmatrix
| Funktion | ohne Veyon (agent-only) | Anmerkung |
| --- | --- | --- |
| Online-Status | ja, aus dem Agenten (verbunden) | Gerät ohne Agent: „Nicht registriert“ |
| Angemeldeter Benutzer | ja, aus der Agent-Meldung | 6 Zustände, auch bei deinstalliertem Veyon |
| Live-Einzelansicht, bewegte Vorschau, Fernsteuerung | ja (WebRTC über den Agenten, seit 0.9–0.11) | |
| Einzel-Screenshot und Vorschaubild (`/api/devices/ID/screen`) | **ja, neu** (Agent-Auftrag `screenshot`, Sitzungs-Agent nimmt auf, Upload über mTLS) | Standbild, kein Video; je Abruf ein Auftrag |
| Screenshots als ZIP (bis 50 Geräte) mit `Ergebnis.json` | **ja, neu** | Fehler je Gerät benannt |
| Bildschirm sperren, Eingabesperre, Nachricht, Programm, Webseite, Abmelden, Neustart, Herunterfahren | ja (0.12.0) | |
| Prüfungsmodus: Nachricht bei Beginn/Ende, Sperre am Ende, Dateien, Einsammeln | **ja** (Nachricht und Sperre jetzt über Agent-Aufträge; Dateien über SFTP) | |
| Internetsperre | ja (Agent) | |
| **Präsentationsmodus** | **nein**: In `agent-only` meldet die Oberfläche, dass er Veyon voraussetzt | Eigene Präsentation (ein Encode, Weiterverteilung) ist nicht umgesetzt, siehe unten |
| Wake-on-LAN | ja (unabhängig) | |

## Präsentation: ehrlicher Stand
Ein eigener Präsentationsmodus wurde in 0.13.0 **nicht** gebaut. Ein sinnvoller Entwurf ist eine Weiterverteilung eines einmal kodierten Bildes (Relay oder SFU) vom Quellgerät an die Empfänger, damit der Quell-Celeron nicht je Empfänger kodiert; der Anzeige-Client auf den Empfängern fehlt noch. Grenzen, die dabei gelten: Safari/iPadOS kann den Lehrer-Bildschirm nicht zuverlässig in die Seite einspeisen, die Quelle muss deshalb ein SchulLinux-Client oder ein anderer Rechner mit Agent sein. Die Tabelle `presentations` ist angelegt und ungenutzt. Bis dahin: Betriebsart `agent-first` und Veyon-Demo.

## Umstieg
1. `sudo schullinux-update v0.13.0`; 2. Clients per Geräteeinrichtung → Agenten und Updates aktualisieren; 3. Dashboard → Steuerung → Betriebsart `agent-only`; 4. Test ohne Veyon (PRAXISABNAHME_0.13.0.md); 5. Veyon erst danach selbst entfernen.
