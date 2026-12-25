# Geräteeinrichtung und Vertrauensmodell (ab 0.14.0)

Ziel: Ein Schuladministrator richtet einen neuen Xubuntu-Schülercomputer allein mit dem Dashboard und dem Programm **SchulLinux Einrichtung** am Computer ein. Es sind keine GitHub-Anleitung, kein manuelles Kopieren von Schlüsseln, keine Fingerabdruckeingabe, keine Bearbeitung von Konfigurationsdateien und im Standardweg kein Terminal nötig.

## Setup-Paket (Normalfall)
1. Im Dashboard den Registrierungscode erzeugen.
2. Am Computer als Administrator `https://<Server>:8443/setup` öffnen, Code eingeben, „Setup-Paket laden“.
3. `schullinux-setup.deb` doppelklicken und installieren. Der Computer richtet sich selbst ein (`schullinux-autosetup.service`).

Reparatur und Änderungen am Server: neuen Code erzeugen und Schritt 2 und 3 wiederholen. Gerätename und Raum bleiben.

Vertrauensmodell: Das Paket enthält Serveradresse, Zertifikatspins und Code (`/etc/schullinux/autosetup.json`, nur root, wird beim ersten Lauf gelöscht). Seine Herkunft sichert allein die HTTPS-Verbindung beim Download. Wer bei selbst signiertem Zertifikat die Browserwarnung bestätigt, prüft die Herkunft nicht: Ein Angreifer im Schulnetz könnte dann ein eigenes Paket unterschieben, das als root läuft. Abhilfe: ein vom Computer vertrautes Zertifikat (Schul-CA im Basisimage). Das nachfolgend beschriebene Verfahren mit Schulkonfiguration und Fingerabdruck bleibt für Images und Sonderfälle bestehen.

## Ablauf

| Schritt | Dashboard (Geräteeinrichtung → Neues Gerät einrichten) | Am Schülercomputer |
| --- | --- | --- |
| 1 | Der Server prüft Agentendienst, Serveradresse, Zertifikate, Paket, Paketsignatur, Schlüssel, Dateiübertragung, Wartung, Schulnetz (`GET /api/onboarding/preflight`). Pflicht und optional sind getrennt; jede Zeile ist eine echte Prüfung mit Lösung. | |
| 2 | Name (eindeutig, ohne Beachtung der Groß- und Kleinschreibung), Raum (auch neu), Funktionen. Nicht verfügbare Funktionen sind nicht wählbar und nennen den Grund; Abhängigkeiten (Fernsteuerung braucht Bildschirmübertragung) werden erzwungen. | |
| 3 | Öffentliche Seite `https://<Server>:8443/setup` (Adresse aus dem Browser, nie fest eingetragen), QR-Code, Download, Terminal-Alternative. | Paket herunterladen, per Doppelklick installieren. |
| 4 | Ein einmaliger Code wird erst auf Knopfdruck erzeugt, gilt 15 Minuten, wird nur gehasht gespeichert und nie erneut angezeigt. Fortschritt wird live angezeigt, nach dem Neuladen wird der Zustand wieder aufgenommen (der Code nicht). | Anwendungen → System → **SchulLinux Einrichtung**, Code eingeben. |
| 5 | Funktionsprüfung mit fünf Zuständen (grün, gelb, rot, grau, ungeprüft) und fünf Stufen (installiert, konfiguriert, erreichbar, funktionsfähig, ungeprüft). Eine Prüfung ohne Meldung ist nie grün. | Der Sitzungsdienst startet mit der ersten Anmeldung des Schülers. |

Weitere Bereiche: Geräteübersicht, Mehrere Geräte einrichten (Namensschema, je Gerät ein eigener Code, druckbare Liste), Laufende Registrierungen, Agenten und Updates, Installationspakete (Adresse, QR-Code, Schulkonfiguration), Diagnose und Reparatur.

## Drei Wege, dem Server zu vertrauen

Der Registrierungscode darf erst gesendet werden, wenn der Computer die Identität des Servers festgestellt hat. Es gibt kein „Vertrauen beim ersten Mal“ und keine abgeschaltete Zertifikatsprüfung.

| Methode | Vertrauensanker | Wann |
| --- | --- | --- |
| **A. Gesicherte Weboberfläche** | Das Serverzertifikat wird von einer Zertifizierungsstelle akzeptiert, der der Computer bereits vertraut (zum Beispiel Schulzertifikat im Image). Die Schulkonfiguration wird über diese geprüfte Verbindung geladen; ihr Zertifikats-Schlüssel muss zum vorgezeigten Server passen. | Standard. Zeigt der Browser eine Warnung, abbrechen und Methode B verwenden. |
| **B. Vorbereitete Schulinstallation** | Die Datei `schulkonfiguration.json` (Dashboard → Installationspakete) wird vom Administrator selbst auf USB-Stick oder im Image übergeben. Der Weg ist durch die Kontrolle des Administrators gesichert. | Selbst signierte Serverzertifikate, Neuinstallation, Images. |
| **C. Expertenweg** | 64-stelliger SHA-256-Fingerabdruck des Serverzertifikats, manuell verglichen (Erweiterte Einrichtung). | Ausnahme. |

Die Schulkonfiguration enthält Serveradressen, Ports, den Fingerabdruck und den SPKI-Fingerabdruck des Webzertifikats, die Zertifizierungsstelle des Agentenkanals, die öffentlichen Update-Schlüssel, Serverversion und Ablaufdatum. Sie enthält keine privaten Schlüssel und keine Codes. Sie ist mit dem Schlüssel der Agenten-Zertifizierungsstelle signiert. **Die Signatur beweist Unversehrtheit und Zusammenhang, nicht die Herkunft:** Wer die Datei ändert, kann sie nicht passend neu signieren. Wer sie vollständig ersetzt, kann es. Die Herkunft sichert allein der Kanal (A oder B). Das ist bewusst so benannt, statt eine Prüfung vorzutäuschen.

Der SPKI-Fingerabdruck (öffentlicher Schlüssel statt ganzes Zertifikat) bleibt gleich, wenn das Webzertifikat mit demselben Schlüssel erneuert wird. Der Computer akzeptiert dann das erneuerte Zertifikat ohne neue Konfiguration.

## Signaturprüfung vor der ersten Installation (Analyse)

- `dpkg`, `apt install ./datei.deb` und der Paketinstaller des Desktops prüfen **keine** Signatur einer lokal abgelegten .deb-Datei. Das Öffnen einer .deb ist keine Signaturprüfung.
- Das Paket ist mit ECDSA signiert (`.sig`, Prüfung mit `openssl dgst -sha256 -verify`). Der öffentliche Schlüssel liegt im Release (`deployment/trust/`), nicht auf einem frischen Computer. Eine Prüfsumme oder Signatur, die über denselben Kanal wie das Paket kommt, schützt vor Übertragungsfehlern, nicht vor einem manipulierten Server.
- Folgerung: Vor der ersten Installation schützt allein der Kanal (Methode A: geprüftes HTTPS; Methode B: Datenträger in der Hand des Administrators). Der Server prüft das angebotene Paket selbst und meldet eine ungültige Signatur als blockierenden Fehler (Voraussetzung „Paketsignatur gültig“), bevor ein Gerät eingerichtet werden kann.
- Nach der Installation prüfen Agentenupdates jede Datei gegen die installierten Schlüssel unter `/etc/schullinux-update/trust/`. Diese kommen mit dem ersten Paket. Wer dieses Paket manipuliert hat, könnte also eigene Schlüssel mitliefern. Deshalb ist der Kanal für das erste Paket entscheidend.
- **Bekannte Lücke:** Der Client vergleicht die Update-Schlüssel der Schulkonfiguration noch nicht mit den installierten. Das ist als Härtung vorgemerkt (docs/ROADMAP.md).

## Zertifikatswechsel

- Erneuerung mit demselben Schlüssel: nichts zu tun (SPKI-Pin).
- Neuer Schlüssel: neue Schulkonfiguration exportieren und für neue Einrichtungen verwenden. Registrierte Agenten sprechen über den eigenen Agentenkanal mit der Agenten-Zertifizierungsstelle; das Verhalten bei einem Wechsel des Webzertifikats auf echten Geräten ist nicht praktisch geprüft (docs/archiv/PRAXISABNAHME_0.14.0.md).
- Meldet die Einrichtung „Serveridentität nicht bestätigt“, wird der Code **nicht** gesendet.

## Schutzmaßnahmen

- Alle Endpunkte unter `/api/onboarding/` nur für Administratoren, Änderungen mit CSRF-Schutz und Protokolleintrag ohne Code. Die öffentliche Seite `/setup` zeigt nur Version, Paket, Prüfsumme und Signatur, Serveradresse und die Schulkonfiguration, keine Geräte, Benutzer oder Codes. Sie lädt nichts von Dritten und enthält kein Inline-Skript, kein Inline-CSS.
- Codes: kryptografisch zufällig, gehasht, einmalig, 15 Minuten, begrenzte Fehlversuche, nie in Adresse, Protokoll oder Browser-Speicher. Der Browser hält sie nur im Arbeitsspeicher der Seite.
- Der Computer läuft ohne Administratorrechte; privilegierte Schritte laufen über eine feste, geprüfte Polkit-Aktion (`de.schullinux.setup.run`) mit festen Aktionen und JSON auf der Standardeingabe. Es gibt keinen Weg, frei gewählte Befehle aus dem Dashboard auszuführen.
- Fortschrittsmeldungen und Prüfergebnisse kommen über den bestehenden mTLS-Kanal, das Gerät ergibt sich allein aus dem Zertifikat.
- Reparatur behält die Geräteidentität, löscht keine Zertifikate oder Schlüssel ungefragt und bietet bei Identitätsproblemen (gesperrt, doppelte Identität) die kontrollierte Neuregistrierung an.
- Images: `sudo schullinux-client-setup --prepare-image` entfernt Registrierung, Zertifikat, Schlüssel und SSH-Hostschlüssel und lässt beim ersten Start neue Identitäten entstehen; bei einem registrierten Computer muss der Rechnername zur Bestätigung eingegeben werden, bei angemeldetem Schüler wird verweigert.

## Bei der Entwicklung gefundene Lücken (behoben)

1. Die alte Einrichtung registrierte einen bereits registrierten Computer still neu. Jetzt Rückfrage und eigene Wege (`--repair`, `--migrate`, `--reenroll`).
2. Der Fingerabdruck war Pflichteingabe und der einzige Vertrauensweg.
3. `--prepare-image` setzte weder `machine-id` zurück noch erzeugte es SSH-Hostschlüssel neu.
4. Es gab keinen Fortschritt, keine Funktionsprüfung und keine Reparatur ohne Neuregistrierung.
5. `scripts/update.sh` installierte die neuen Module nicht.

## Nachträgliche Härtung (Sicherheitsprüfung)

- Die Reparatur nimmt Agentenadresse und Zertifizierungsstelle nur aus der root-eigenen `/etc/schullinux/school.json`, nie aus dem Agentenverzeichnis.
- Eine Schulkonfiguration aus einer Datei beweist ihre Herkunft nicht selbst: Der Administrator bestätigt den Fingerabdruck aus dem Dashboard (GUI-Eingabefeld, CLI `--config-fingerprint`). Erst danach wird gesendet und gespeichert.

Details: archiv/SICHERHEITSPRUEFUNG_0.14.0.md.
