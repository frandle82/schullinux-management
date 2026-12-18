# Registrierung neuer Geräte

Dashboard → **Geräteeinrichtung** → **Neues Gerät einrichten** (Assistent, fünf Schritte; Ablauf und Vertrauensmodell: [ONBOARDING.md](ONBOARDING.md)) oder **Mehrere Geräte einrichten** (Namensschema, ein eigener Code je Gerät). Das Dashboard legt das Gerät an (Adresse `pending-…`); der Code entsteht erst auf Knopfdruck und hat die Form `K7MX-48PW-Q9RT`.

## Code
12 Zeichen aus 31 (ohne 0, 1, I, L, O), kryptografisch zufällig (`secrets`), rund 59 Bit. Gültig 15 Minuten, einmal verwendbar (atomare Entwertung per einzelnem UPDATE), an genau dieses Gerät gebunden, nur als SHA-256 gespeichert, im Protokoll nie im Klartext. Widerrufbar (Laufende Registrierungen → Code widerrufen; ein nie registriertes Gerät verschwindet dabei wieder). Fehlversuche: 60 in 10 Minuten (insgesamt, nicht je Adresse, weil Nginx die Client-Adresse nicht weiterreicht) sperren die Registrierung 60 Sekunden (HTTP 429, auch ein gültiger Code wartet dann). Das Erraten eines Codes (59 Bit) bleibt damit aussichtslos; ein Angreifer im Schulnetz kann die Registrierung aber stören (Befund M4 der Sicherheitsprüfung, offen: Begrenzung je Adresse in Nginx). Alte 43-Zeichen-Token aus 0.12.0 bleiben gültig, bis sie ablaufen.

## Server-Identität
Das Programm bestätigt die Serveridentität, **bevor** es den Code sendet: über gesichertes HTTPS (Schlüssel passt zur Schulkonfiguration, Methode A), über die Schulkonfiguration vom Datenträger (Methode B) oder, als Expertenweg, über den Fingerabdruck (Methode C). Stimmt die Identität nicht, wird nichts gesendet. Siehe [ONBOARDING.md](ONBOARDING.md).

## Was entsteht
Der Schlüssel entsteht auf dem Client (Konto `slmc-agent`) und verlässt ihn nie; der Server signiert nur den Zertifikatsantrag. Kein gemeinsames Geheimnis zwischen Geräten. Mit der Antwort kommen nur Nicht-Geheimnisse: Gerätename, Funktionen, Serverversion, öffentliche SSH-Schlüssel des Servers (Transfer, Wartung), Schulnetze.

## Adresse und Schlüssel
Beim ersten Kontakt übernimmt der Server die vom mTLS-Kanal beobachtete Adresse (nie eine vom Gerät behauptete) als Geräteadresse und trägt die bei der Registrierung gemeldeten SSH-Hostschlüssel in `known_hosts` der Wartungs- und Transferkanäle ein. Es wird keine Host-Key-Prüfung abgeschaltet.

## Images und Klone
`sudo schullinux-client-setup --prepare-image` entfernt Registrierung, Gerätezertifikat/-schlüssel, SSH-Hostschlüssel und die `machine-id` und schaltet die Einheit `schullinux-firstboot.service` ein, die beim ersten Start neue Hostschlüssel und eine neue `machine-id` erzeugt. Bei einem registrierten Computer muss der Rechnername zur Bestätigung eingegeben werden; bei angemeldetem Schüler wird verweigert. Kein Registrierungszustand gelangt ins Image. Zwei Geräte mit derselben Identität werden erkannt (Adresse wechselt A→B→A innerhalb von 5 Minuten): Protokolleintrag `agent_doppelte_identitaet`, Markierung in der Geräteliste, Diagnose „Doppelte Geräteidentität“.

## Ganze Räume
Geräteeinrichtung → Mehrere Geräte einrichten: Schema mit `{nummer}` (zum Beispiel `PC-{nummer}`), Startnummer, Anzahl bis 100, Raum (auch neu). Doppelte Namen (ohne Beachtung der Groß- und Kleinschreibung) werden vor dem Anlegen abgelehnt. Codes entstehen je Gerät erst auf Knopfdruck (einzeln oder für alle), gelten 15 Minuten und stehen nur im Arbeitsspeicher der Seite; die druckbare Liste warnt vor der kurzen Gültigkeit.
