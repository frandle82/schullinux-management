# Registrierung neuer Geräte

Dashboard → **Registrierungen** → **Neues Gerät registrieren**: Gerätename, Raum, Funktionen (Bildschirmübertragung, Fernsteuerung, Dateiverwaltung, Internetsperre, Zentrale Wartung, Automatische Agent-Aktualisierung). Das Dashboard erzeugt das Gerät (Adresse `pending-…`) und einen **Code** der Form `K7MX-48PW-Q9RT`.

## Code
12 Zeichen aus 31 (ohne 0, 1, I, L, O), kryptografisch zufällig (`secrets`), rund 59 Bit. Gültig 15 Minuten, einmal verwendbar (atomare Entwertung per einzelnem UPDATE), an genau dieses Gerät gebunden, nur als SHA-256 gespeichert, im Protokoll nie im Klartext. Widerrufbar (Registrierungen → Widerrufen; ein nie registriertes Gerät verschwindet dabei wieder). Fehlversuche: 60 in 10 Minuten (insgesamt, nicht je Adresse, weil Nginx die Client-Adresse nicht weiterreicht) sperren die Registrierung 60 Sekunden (HTTP 429, auch ein gültiger Code wartet dann). Das Erraten eines Codes (59 Bit) bleibt damit aussichtslos; ein Angreifer im Schulnetz kann die Registrierung aber stören (Befund M4 der Sicherheitsprüfung, offen: Begrenzung je Adresse in Nginx). Alte 43-Zeichen-Token aus 0.12.0 bleiben gültig, bis sie ablaufen.

## Server-Identität
Das Dashboard zeigt den SHA-256-Fingerabdruck des Serverzertifikats. `schullinux-client-setup` verbindet sich, vergleicht den vorgewiesenen Fingerabdruck mit der Eingabe und sendet den Code **erst danach**. Stimmt er nicht, wird nichts gesendet.

## Was entsteht
Der Schlüssel entsteht auf dem Client (Konto `slmc-agent`) und verlässt ihn nie; der Server signiert nur den Zertifikatsantrag. Kein gemeinsames Geheimnis zwischen Geräten. Mit der Antwort kommen nur Nicht-Geheimnisse: Gerätename, Funktionen, Serverversion, öffentliche SSH-Schlüssel des Servers (Transfer, Wartung), Schulnetze.

## Adresse und Schlüssel
Beim ersten Kontakt übernimmt der Server die vom mTLS-Kanal beobachtete Adresse (nie eine vom Gerät behauptete) als Geräteadresse und trägt die bei der Registrierung gemeldeten SSH-Hostschlüssel in `known_hosts` der Wartungs- und Transferkanäle ein. Es wird keine Host-Key-Prüfung abgeschaltet.

## Images und Klone
`sudo schullinux-client-setup --prepare-image` entfernt Registrierung, Gerätezertifikat/-schlüssel und SSH-Hostschlüssel; vor dem Klonen zusätzlich `sudo truncate -s0 /etc/machine-id`. Kein Registrierungszustand gelangt ins Image. Zwei Geräte mit derselben Identität werden erkannt (Adresse wechselt A→B→A innerhalb von 5 Minuten): Protokolleintrag `agent_doppelte_identitaet`, Markierung in der Geräteliste. Sammelregistrierung ganzer Räume ist vorbereitet (Code je Gerät), aber nicht umgesetzt.
