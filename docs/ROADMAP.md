# Roadmap

Reihenfolge ist Planung, keine Freigabe einzelner Features oder Releases. Aufgaben und Status: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); Zustandsbegriffe: [CURRENT_STATE.md](CURRENT_STATE.md).

## Veröffentlicht (Testversionen, keine Produktivfreigabe)
0.4.1 Stabilität/Sicherheit; 0.5.0 Livebild/Screenshots/Steuerung über Veyon; 0.6.0 Verwaltung; 0.7.0 Unterricht/Prüfungen, Agent, Internetsperre; 0.8.0 Schulnetze; 0.9.x Live-Einzelansicht; 0.11.0 (enthält 0.9.2 und 0.10.0) Stabilisierung, bewegte Vorschauen, Fernsteuerung; 0.11.1 Stabilisierung und Qualitätssicherung (Browsertest, Anmelde-Sperre, Gerätekarte, Updatepfade).

0.12.0 Unterrichtsaktionen über den eigenen Agenten, Auftragsverwaltung, Betriebsarten (Testversion).

0.13.0 Zentrale signierte Agent-Updates, Registrierung per Code, Client-Setup, Betrieb ohne Veyon (Testversion).

0.14.0 Geräteeinrichtung: Dashboard-Assistent, Schulkonfiguration statt Fingerabdruck, GTK-Einrichtungsprogramm, Serienanlage, Diagnose und Reparatur (Testversion, in Vorbereitung, nicht veröffentlicht).

0.15.0 Server-Performance und Skalierung, Systemzustand (Testversion, in Vorbereitung, nicht veröffentlicht, nur simuliert gemessen; docs/LASTTEST_0.15.0.md).

## Geplant
- **Zurückgestellt (Entscheidung Andreas, 18.12.2026, wird vorerst nicht benötigt):** Eigener Präsentationsmodus ohne Veyon (ein Encode, Weiterverteilung, Anzeige-Client). In `agent-only` meldet die API dafür eine deutsche Fehlermeldung.
- **0.16 (Kandidaten):** persistente mTLS-Agentenverbindung (erfordert ein neues signiertes Agentenpaket), ASGI und Server-Sent Events für das Dashboard, asynchroner Agentenserver als Standard nach Praxisabnahme, Senkung der Hardware-Mindestanforderungen nur nach Messung.
- Messungen auf echter Hardware; Abgleich der Update-Schlüssel der Schulkonfiguration mit den installierten Schlüsseln am Client (Härtung, docs/ONBOARDING.md).
- Danach: Entfernen der übrigen Veyon-Abhängigkeiten (Livebild-Rückfall, Prüfungs- und Präsentationsmodus).
- 1.0.0 Praktische Abnahme, Last- und Sicherheitstests an echter Hardware.
