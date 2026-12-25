# Live-Ansicht (Phase 3): Entwurf

Status: Einzelansicht am Gerät bestätigt (0.9.0/0.9.1); Kartenströme und adaptive Stufen (0.10.0) nur automatisch getestet. Lasttest: [LASTTEST.md](LASTTEST.md). Der Machbarkeitstest (`tools/live-spike.py`, inzwischen entfernt) lief am 16. Dezember 2026 an einem Xubuntu-Client mit Safari auf dem iPad.

## Aufbau
- Sitzungs-Agent in der X11-Schülersitzung: `ximagesrc` → H.264 → `webrtcbin` (GStreamer). Er spricht nur lokal mit `slmc-agent`.
- Der Server vermittelt genau ein Angebot und eine Antwort (SDP) je Sitzung. ICE wird vollständig gesammelt, daher reicht HTTPS; kein WebSocket, keine neue Python-Abhängigkeit (Abweichung von der ursprünglichen Vorgabe).
- Bildstrom direkt zwischen iPad und Client, kein STUN/TURN. Der Server speichert keine Bilder.
- Kein Rückfall: meldet ein Gerät die Fähigkeit `live` nicht, gibt es kein Livebild.

## Schnittstellen
- `POST /api/live-sessions {"device_id", "offer"}` → `{"id", "answer", "renew_after"}` (angemeldet, CSRF); 504, wenn der Client nicht antwortet.
- `POST /api/live-sessions/<id>` verlängert (alle 15 s, sonst Ende nach 45 s), `DELETE` beendet; nur eigene Sitzung.
- Agent-Auftrag `live-start {"id", "offer"}`, Rückmeldung mit `answer`. Kein Stopp-Auftrag: Jede Antwort auf die Meldung nennt in `live` die gültigen Sitzungen, der Client beendet alle anderen; die Meldung trägt in `streams` die laufenden.
- Tabelle `live_sessions` (additiv). Audit: Lehrkraft, Gerät, Beginn, Ende, Modus. Keine SDP-Inhalte im Protokoll.

## Grenzen und Abnahme
- Einzelansicht 720p, 10 fps; eine je Lehrkraft, höchstens zwei je Gerät. Kartenströme siehe Vertrag unten.
- Sitzung endet bei Schließen, Abmeldung, Gerätewechsel, Verbindungsverlust und spätestens nach 10 Minuten.
- Der Client zeigt sichtbar an, dass er beobachtet wird.
- Fehler werden angezeigt, Wiederholung mit wachsendem Abstand.
- Wiederverbindung: Bei „disconnected“ 5 s Schonfrist; vor jedem Neuaufbau wird die Sitzung geprüft (401/404 beendet endgültig). Einzelne Verlängerungsfehler werden toleriert, zwei in Folge beenden die Ansicht.
- Die Schülersitzung kann ihren eigenen Sitzungs-Agenten beenden oder das Bild fälschen; die Lehrkraft sieht dann einen Fehler oder ein falsches Bild.
- Bei aktiver Internetsperre muss das Netz des iPads in den Schulnetzen stehen, sonst blockiert sie den Bildstrom.
- Praktisch: iPad-Safari, ein Client, danach 4 gleichzeitig; CPU-Last am Client messen.

## Vertrag Kartenströme (0.10.0)
- `POST /api/live-sessions` erhält optional `"mode": "vorschau"` (Standard `"ansehen"`). `vorschau` braucht die Fähigkeit `preview`.
- Grenzen: je Lehrkraft höchstens 4 Vorschauen (eine weitere wird abgelehnt) und 1 Einzelansicht; eine neue Vorschau derselben Lehrkraft für dasselbe Gerät ersetzt die alte. Je Gerät höchstens 2 Einzelansichten und 2 Vorschauen.
- Vorrang: Läuft an einem Gerät eine Einzelansicht, werden dessen Vorschauen beendet und neue abgelehnt. Die Einzelansicht wird als Auftrag zuerst zugestellt. Der Browser beendet beim Öffnen der Einzelansicht seine Vorschauen.
- Auftrag `live-start {"id","offer","mode"}`; lokal `{"op":"start","session","offer","mode"}`. Der Sitzungs-Agent meldet in der Antwort auf `sync` `"preview": true`; nur dann meldet der Agent die Fähigkeit `preview` (ein älterer Sitzungs-Agent sendete sonst 720p).
- Profile: `ansehen` 1280x720, 10 fps, 2000 kbit/s; `vorschau` 480x270, 2 fps, 200 kbit/s. Stufen abwärts nach CPU-Last des Clients: Einzelansicht 720p/10, 720p/7, 540p/7, 360p/5; Vorschau 270p/2, 180p/1. Zurück nach länger geringer Last.
- Dashboard: höchstens 4 Ströme; nur sichtbare Karten bei sichtbarem Tab; alles andere Standbild über den Agenten. Fehler eines Stroms: Standbild, neuer Versuch frühestens nach 60 s (wachsend).
- Protokoll der Vorschauen: ein Eintrag `live_vorschau` je Lehrkraft, Gerät und 10 Minuten statt Beginn/Ende. Einzelansichten weiter mit `live_start`/`live_ende`.
- Der Browser baut Vorschauen nach 9,5 Minuten neu auf, da der Server jede Sitzung nach 10 Minuten beendet.
