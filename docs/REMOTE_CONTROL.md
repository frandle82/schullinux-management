# Fernsteuerung (0.11.0): Vertrag und Bedrohungsmodell

## Aufbau
Wie die Live-Einzelansicht (LIVE_VIEW.md), zusätzlich ein WebRTC-DataChannel `input` (geordnet, zuverlässig) direkt vom Browser zum Sitzungs-Agenten. Der Server vermittelt nur SDP und sieht **keine Eingaben**. Der Sitzungs-Agent speist sie per XTEST in die X11-Sitzung des Schülers ein (ctypes auf libX11/libXtst, keine neue Python-Abhängigkeit, kein Root).

## Freischaltung
- Standardmäßig aus. Der Agent meldet die Fähigkeit `control` nur, wenn die root-eigene Datei `/etc/schullinux-remote-control` existiert (Agent-Installer mit `FERNSTEUERUNG=1`, `FERNSTEUERUNG=0` entfernt sie) **und** der Sitzungs-Agent beim Abgleich `"control": true` meldet (XTEST und SCTP verfügbar).
- Alle angemeldeten Lehrkräfte und Administratoren dürfen steuern (wie die übrigen Geräteaktionen), mit CSRF.

## Sitzung (Server)
- `POST /api/live-sessions {"device_id","offer","mode":"steuern"}`. Voraussetzung `reachable(…,"control")`. SDP bei `steuern`: genau `m=video`, danach `m=application … UDP/DTLS/SCTP webrtc-datachannel`, beide in einer BUNDLE-Gruppe; bei anderen Modi die bisherige Prüfung.
- Je Gerät höchstens eine Steuerung; eine fremde wird abgelehnt, nicht verdrängt. Eine neue `steuern`- oder `ansehen`-Sitzung beendet `ansehen` und `steuern` derselben Lehrkraft. `steuern` beendet die Vorschauen des Geräts; Vorschauen sind abgelehnt, solange `ansehen` oder `steuern` läuft. Andere Lehrkräfte dürfen währenddessen ansehen (zusammen höchstens 2 Einzelansichten/Steuerungen je Gerät).
- Eigene Zeiten für `steuern`: Frist 20 s, Höchstdauer 300 s, `renew_after` 5 s (auch im protokollierten Ende-Zeitpunkt).
- Ende durch: Beenden, Dialog schließen, Abmelden/Kontenänderung, Gerät deaktiviert oder gelöscht, Agent gesperrt, Ablauf, ausbleibende Verlängerung. Außerdem: Steht eine beantwortete Steuerung nicht in den `streams` einer Meldung, endet sie in derselben Transaktion (Schüler abgemeldet, Sitzungs-Agent beendet).
- Kein automatischer Wiederaufbau; jede neue Steuerung braucht eine neue Bestätigung.
- Protokoll: `live_start`/`live_ende` mit Modus `steuern` (Lehrkraft, Gerät, Zeit). Eingaben werden nirgends protokolliert.

## Root-Agent
- `/etc/schullinux-remote-control` wird bei jeder Meldung und jedem Auftrag neu geprüft. `control` nur mit Datei **und** `"control": true` in der `sync`-Antwort. `steuern` wird sonst abgelehnt.
- Er merkt sich den Modus je Sitzung. Fehlt die Datei, nimmt er Steuerungen nicht mehr in `sync` auf, damit sie enden.

## Sitzungs-Agent
- `control: true` nur, wenn `XDG_SESSION_TYPE=x11`, XTEST vorhanden und `sctpenc`/`sctpdec` vorhanden sind.
- Höchstens eine Steuerung; eine neue beendet vorher die alte. Eingaben nur bei `mode=="steuern"` über genau einen Kanal mit Label `input`; hat die eigene Antwort die Anwendungszeile mit Port 0, Abbruch.
- **Eingabe-Tor:** öffnet erst nach `map-event` des roten Hinweises „● Dein Gerät wird ferngesteuert“ und schließt bei `unmap`. Der Hinweis lässt Klicks durch und wird jede Sekunde nach oben geholt. Andere Override-Redirect-Fenster (Bildschirmsperre, Vollbild) können ihn dennoch verdecken.
- **Threads:** GStreamer-/SCTP-Signale stellen Nachrichten nur in eine Warteschlange und wecken den Hauptthread (`GLib.idle_add`); XTEST läuft über eine eigene Display-Verbindung nur im Hauptthread. Nie `set_state(NULL)` aus einem Signal-Handler. Bei jedem Ende zuerst Tor schließen und alles loslassen, dann Pipeline stoppen.
- **Wächter** (GLib-Timer im Hauptthread, unabhängig vom Verbindungs-Thread): Ende nach 300 s; 6 s ohne Nachricht; 120 s ohne Eingabe; 35 s ohne `sync`; `connection-state` `disconnected`/`failed`/`closed`; Kanal geschlossen. Der 35-s-Wächter ist die einzige feste Grenze für Ende-Befehle des Servers: blockiert der Root-Agent (z. B. während einer Internetsperre), kann ein Serverabbruch bis zu 35 s brauchen.
- **Hängende Tasten:** Nur Umschalt, Strg, Alt, AltGr, Super und Maustasten werden gehalten. Alle anderen Tasten sind sofort Drücken+Loslassen (`d:false` wird ignoriert). `ping` nennt die gehaltenen Tasten (`"h":[Keysym…]`, `"m":[Maustasten]`), Fehlendes wird losgelassen. Beim Start werden Modifikatoren und Maustasten 1–3 freigegeben.
- **Absturz:** Der Sitzungs-Agent überwacht sich selbst (Eltern- und Kindprozess, `--child`). Nach einem Absturz startet das Kind neu und gibt Hängendes frei; höchstens 5 Neustarts je 10 Minuten, keiner ohne grafische Sitzung.
- **Überlast:** Je Durchlauf der Hauptschleife werden höchstens 16 Zeichen getippt, höchstens 512 Zeichen warten; Überzähliges wird verworfen (sehr langes Einfügen kommt also unvollständig an). Loslassen und `ping` werden bevorzugt angenommen.
- **X-Fehler:** Der eigene Fehlerbehandler wird jede Sekunde und vor jeder Eingabe neu gesetzt, weil GTK oder GStreamer ihn ersetzen können.
- **Text:** freie Keycodes (NoSymbol) als Vorrat, je Stapel einmal Belegung ändern, tippen, synchronisieren, kurz warten, zurücksetzen. Keysym Latin-1 direkt, sonst `0x01000000|cp`, auf beiden Ebenen. Nur druckbare Zeichen; abgelehnt, solange Strg, Alt oder Super gehalten sind. Belegte Keycodes in `$XDG_RUNTIME_DIR` vermerken und beim Start zurücksetzen.
- **Tastenfilter:** feste Liste erlaubter Sondertasten, geprüft gegen die selbst gehaltenen Modifikatoren; gesperrt u. a. VT-Wechsel (`XF86Switch_VT_*`, Strg+Alt+F1…F12), `Terminate_Server`, Strg+Alt+Rücktaste, Strg+Alt+Entf, `XF86Ungrab`, `XF86ClearGrab`.

## Nachrichten (JSON, höchstens 512 Byte, höchstens 200/s)
| Nachricht | Bedeutung |
| --- | --- |
| `{"t":"ping","h":[],"m":[]}` | alle 2 s: Lebenszeichen und gehaltene Tasten |
| `{"t":"m","x":0..1,"y":0..1}` | Zeiger; bezogen auf das Videobild (einschließlich schwarzer Ränder) |
| `{"t":"b","b":1\|2\|3,"d":bool,"x":..,"y":..}` | Maustaste links/Mitte/rechts |
| `{"t":"w","dx":-1\|0\|1,"dy":-1\|0\|1}` | ein Rastschritt Mausrad |
| `{"t":"k","k":Keysym,"d":bool}` | Sondertaste, Modifikator oder Buchstabe/Ziffer in einer Kombination |
| `{"t":"text","s":"…"}` | Zeichen eintippen (höchstens 64) |

## Bedrohungen und Grenzen
- Der Sitzungs-Agent läuft als Schüler. Ein Schülerprozess kann ihn ersetzen, das Bild fälschen und **mitlesen, was die Lehrkraft eingibt**. Deshalb: keine Passwörter über die Fernsteuerung eingeben (Hinweis im Dashboard).
- Ein Schüler kann die Steuerung durch Beenden des Sitzungs-Agenten abbrechen.
- Gesteuert wird nur die Schülersitzung, nicht der Anmeldebildschirm und nichts mit Root-Rechten, sofern der Schüler selbst keine hat.
- Ein kompromittierter Server oder ein übernommenes Lehrkraftkonto kann freigeschaltete Geräte steuern. Der sichtbare Hinweis, die Zeitgrenze, das Protokoll und die Freischaltung je Client begrenzen das.
- Der DataChannel ist mit DTLS verschlüsselt; der Fingerabdruck steht im SDP, das über HTTPS bzw. mTLS vermittelt wird.

## Bedienung
- Der Browser lässt bei `blur`, `visibilitychange`, `pagehide` und `pointercancel` alles los.
- Strg+Alt+Umschalt+B verlässt die Tastaturerfassung, ohne die Steuerung zu beenden.
- AltGr wird nie gehalten; das Zeichen geht als `text`. Am Mac geht Option nur zusammen mit Sondertaste oder Klick als Alt durch, Cmd wird nie zu Super.
- Nicht übertragene Kombinationen (z. B. Strg mit Satzzeichen) meldet das Dashboard.
- Nach dem Ende einer Steuerung startet wieder die Live-Ansicht (nicht nach 401, 403 oder 404).
- Beim Beenden schließt der Client den Kanal, bevor er die Übertragung abbaut.
- Desktop: Maus und Tastatur auf der Bildfläche; beendet wird mit dem Knopf (Esc geht an das Gerät).
- iPad: Tippen = Klick, lang halten = Rechtsklick, ein Finger ziehen = mit gedrückter Taste ziehen, zwei Finger = scrollen; Knöpfe für Bildschirmtastatur, Esc, Tab, Enter, Rücktaste, Pfeile, Strg und Alt (rastend).
