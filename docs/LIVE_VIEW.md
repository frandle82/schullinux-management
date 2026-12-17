# Live-Ansicht (Phase 3): Entwurf

Status: Einzelansicht umgesetzt, nur automatisch getestet (GStreamer als Attrappe). Kartenströme und sparsame Qualitätsstufe fehlen noch; die Karten zeigen weiter Veyon-Vorschauen. Der Machbarkeitstest (`tools/live-spike.py`) lief am 16. Dezember 2026 an einem Xubuntu-Client mit Safari auf dem iPad.

## Aufbau
- Sitzungs-Agent in der X11-Schülersitzung: `ximagesrc` → H.264 → `webrtcbin` (GStreamer). Er spricht nur lokal mit `slmc-agent`.
- Der Server vermittelt genau ein Angebot und eine Antwort (SDP) je Sitzung. ICE wird vollständig gesammelt, daher reicht HTTPS; kein WebSocket, keine neue Python-Abhängigkeit (Abweichung von der ursprünglichen Vorgabe).
- Bildstrom direkt zwischen iPad und Client, kein STUN/TURN. Der Server speichert keine Bilder.
- Veyon bleibt als Rückfall, solange ein Gerät die Fähigkeit `live` nicht meldet.

## Schnittstellen
- `POST /api/live-sessions {"device_id", "offer"}` → `{"id", "answer", "renew_after"}` (angemeldet, CSRF); 504, wenn der Client nicht antwortet.
- `POST /api/live-sessions/<id>` verlängert (alle 15 s, sonst Ende nach 45 s), `DELETE` beendet; nur eigene Sitzung.
- Agent-Auftrag `live-start {"id", "offer"}`, Rückmeldung mit `answer`. Kein Stopp-Auftrag: Jede Antwort auf die Meldung nennt in `live` die gültigen Sitzungen, der Client beendet alle anderen; die Meldung trägt in `streams` die laufenden.
- Tabelle `live_sessions` (additiv). Audit: Lehrkraft, Gerät, Beginn, Ende, Modus. Keine SDP-Inhalte im Protokoll.

## Grenzen und Abnahme
- Einzelansicht 720p, 10 fps; eine je Lehrkraft, höchstens zwei je Gerät. Geplant: höchstens 4 Kartenströme (480 px, 2 fps).
- Sitzung endet bei Schließen, Abmeldung, Gerätewechsel, Verbindungsverlust und spätestens nach 10 Minuten.
- Der Client zeigt sichtbar an, dass er beobachtet wird.
- Fehler werden angezeigt, Wiederholung mit wachsendem Abstand.
- Wiederverbindung: Bei „disconnected“ 5 s Schonfrist; vor jedem Neuaufbau wird die Sitzung geprüft (401/404 beendet endgültig). Einzelne Verlängerungsfehler werden toleriert, zwei in Folge beenden die Ansicht.
- Die Schülersitzung kann ihren eigenen Sitzungs-Agenten beenden oder das Bild fälschen; die Lehrkraft sieht dann einen Fehler oder ein falsches Bild.
- Bei aktiver Internetsperre muss das Netz des iPads in den Schulnetzen stehen, sonst blockiert sie den Bildstrom.
- Praktisch: iPad-Safari, ein Client, danach 4 gleichzeitig; CPU-Last am Client messen.
