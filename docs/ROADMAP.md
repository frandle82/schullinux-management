# Roadmap

Reihenfolge ist Planung, keine Freigabe einzelner Features oder Releases. Aufgaben und Status: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); Zustandsbegriffe: [CURRENT_STATE.md](CURRENT_STATE.md).

## Veröffentlicht (Testversionen, keine Produktivfreigabe)
0.4.1 Stabilität/Sicherheit; 0.5.0 Livebild/Screenshots/Steuerung über Veyon; 0.6.0 Verwaltung; 0.7.0 Unterricht/Prüfungen, Agent, Internetsperre; 0.8.0 Schulnetze; 0.9.x Live-Einzelansicht; 0.11.0 (enthält 0.9.2 und 0.10.0) Stabilisierung, bewegte Vorschauen, Fernsteuerung; 0.11.1 Stabilisierung und Qualitätssicherung (Browsertest, Anmelde-Sperre, Gerätekarte, Updatepfade).

0.12.0 Unterrichtsaktionen über den eigenen Agenten, Auftragsverwaltung, Betriebsarten (Testversion).

0.13.0 Zentrale signierte Agent-Updates, Registrierung per Code, Client-Setup, Betrieb ohne Veyon (Testversion).

0.14.0 Geräteeinrichtung: Dashboard-Assistent, Schulkonfiguration statt Fingerabdruck, GTK-Einrichtungsprogramm, Serienanlage, Diagnose und Reparatur (Testversion, in Vorbereitung, nicht veröffentlicht).

0.15.0 Server-Performance und Skalierung, Systemzustand (Testversion, in Vorbereitung, nicht veröffentlicht, nur simuliert gemessen; docs/LASTTEST_0.15.0.md).

0.15.1 / 0.16.0 Stabilisierung und persistenter mTLS-Kanal (WebSocket), Agent 0.8.0, Generationszähler, Zurücklegen von Aufträgen, Range-Download (Testversion, in Vorbereitung, nicht veröffentlicht, nur simuliert gemessen; docs/LASTTEST_0.16.0.md).

0.17.0 Advanced File Management, Zertifikatslebenszyklus und abschließende Stabilisierung (Abnahmekandidat auf `release/v0.17.0-rc`, nicht veröffentlicht, kein Tag; Übergabe: UEBERGABE_CODEX_0.17.0.md).

## Zurückgestellt bis zum Ende von 0.20 (Entscheidung Andreas, 24.12.2026)
Die Entwicklung von 0.18 beginnt ohne diese Punkte. Sie bleiben offen, nicht bestanden und Voraussetzung für eine Produktivfreigabe; das Urteil zu 0.17.0 bleibt BLOCKIERT (PRAXISABNAHME_0.17.0.md).

- Lasttest und C17-037 (`database is locked`) auf Zielhardware.
- C17-002: restliche praktische Pflichtnachweise, darunter Update eines Bestands mit `control_mode=legacy` oder ohne wirksame `agent.json` mit Rückstufung, Anmeldebildschirm, Wake-on-LAN, Menü bei 390 px (C17-016), praktische Rücksicherung, Installation des release-signierten `.deb`.
- Wechsel auf den Reserve-Release-Schlüssel erproben.
- Offene Punkte aus 0.16.0 (unten).
- P3 und niedrig: C17-012, C17-013, C17-059, C17-060, C17-061, Warnungen in den Tests (UEBERGABE_CODEX_0.17.0.md, Abschnitt 6).

## Geplant
- **0.18:** Entwicklung beginnt (Branch `feat/v0.18.0`); Umfang noch festzulegen.
- **Zurückgestellt (Entscheidung Andreas, 18.12.2026, wird vorerst nicht benötigt):** Eigener Präsentationsmodus ohne Veyon (ein Encode, Weiterverteilung, Anzeige-Client). In `agent-only` meldet die API dafür eine deutsche Fehlermeldung.
- **0.16 (umgesetzt, nicht veröffentlicht):** persistente mTLS-Agentenverbindung mit neuem signiertem Agentenpaket. **Nicht umgesetzt, begründet:** ASGI und Server-Sent Events (kein Nutzen nachgewiesen). **Nach Praxisabnahme:** asynchroner Agentenserver mit Kanal als Standard, Senkung der Hardware-Mindestanforderungen nur nach Messung auf Zielhardware.
- **0.17 (umgesetzt als Entwicklungsstand, Abnahme offen; Konzept: KONZEPT_0.17.0_ADVANCED_FILE_MANAGEMENT.md):** Advanced File Management mit asynchronen Übertragungsaufträgen, Fortschrittsanzeige, Wiederaufnahme unterbrochener Uploads, Integritätsprüfung, Materialbibliothek und Oberfläche für die Aufbewahrungsfristen; Anzeige der Kanäle und des Prüfungsergebnisses je Gerät im Dashboard (REA).
- **Blocker für die Produktivfreigabe (Entscheidung Andreas, 18.12.2026):** automatische Zertifikatserneuerung der Clients (zweiphasig, Entwurf SICHERHEITSPRUEFUNG_0.16.0.md Abschnitt E; Ziel 0.17.0), Release-Schlüssel statt Entwicklungsschlüssel (auf der Teststellung am 24.12.2026 erfolgt), erfolgreiche praktische Abnahme.
- **Entscheidungen (18.12.2026):** 0.15.1 und 0.16.0 getrennt vorbereiten; Aufbewahrung 30 Tage (Uploads, Abgaben, ZIP) und 90 Tage (Prüfungsabgaben), konfigurierbar; bearbeitete Schülerdateien nie überschreiben; Entwicklungsschlüssel kein produktiver Vertrauensschlüssel; Nginx-Ergänzung automatisiert; Browsertest ohne Browser = nicht bestanden; Async-Agentenserver erst nach Praxisabnahme Standard, ASGI/SSE zurückgestellt, kein Veyon-Fallback; Hardware-Mindestanforderungen unverändert bis zu erfolgreichen praktischen Lasttests.
- Messungen auf echter Hardware; Abgleich der Update-Schlüssel der Schulkonfiguration mit den installierten Schlüsseln am Client (Härtung, docs/ONBOARDING.md).
- **Erledigt (24.12.2026):** Veyon-Anbindung entfernt (VEYON_DEPENDENCIES.md).
- **Vor einem Release, in dieser Reihenfolge:** Codex-Prüfung des Kandidaten; Abnahme am Testserver; Lasttest und C17-037 auf Zielhardware (beides zurückgestellt bis Ende 0.20, siehe oben); Freigabe durch Andreas. Der Schlüsselwechsel (C17-045) ist auf der Teststellung erfolgt (24.12.2026).
- 1.0.0 Praktische Abnahme, Last- und Sicherheitstests an echter Hardware.
- **Offen aus 0.16.0 (nicht durch die neue Versionsnummer erledigt):** Serverneustart und Prozessabbruch mit laufendem Auftrag, Stromunterbrechung, Zertifikatswiderruf bei offenem Kanal, Klonverhalten, Zustellverzug 107 s (P0), praktische Lasttests auf Zielhardware, Entscheidung über den Async-Server als Standard (Entscheidung nach Abnahme durch Codex; Thread-Server bleibt Standard).
