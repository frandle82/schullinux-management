# Dateiverzeichniskonzept des Schülerclients (0.16.0)

Löst Befund C3 der Sicherheitsprüfung: Der Abgleich ersetzte bearbeitete Dateien in `~/Unterricht` jede Minute durch das Original. Jetzt gilt: **Eine Datei, die der Schüler geändert hat, wird vom Abgleich nie überschrieben, ersetzt oder gelöscht.** Umsetzung: `client/schullinux-transfer-sync`, `client/install-transfer-client.sh`, `deployment/client/profilctl`.

## Verzeichnisse

| Pfad | Zweck | Besitzer / Rechte | Abgleich |
| --- | --- | --- | --- |
| `~/Unterricht` (Name unverändert) | Originale der Lehrkraft, nicht zum Arbeiten | schueler, Ordner 0555 (nur während des Laufs kurz 0755), Dateien 0444 | Server → Client. Unveränderte Kopien werden durch eine neue Fassung ersetzt; bearbeitete nie. |
| `~/Arbeitsdateien` (neu) | Schülerkopie jedes Originals, hier wird gearbeitet | schueler, 0700, Dateien 0644 | Einmal angelegt, wenn der Name frei ist. Danach nie überschrieben, nie gelöscht, nie neu angelegt. |
| `~/Abgabe` (unverändert) | Abgaben | schueler | Client → `abgabe/` im SFTP-Chroot (nur Dateien der obersten Ebene) |
| `/srv/schullinux-transfer/unterricht`, `abgabe` | SFTP-Chroot (unverändert) | slmc-transfer, 0750 | Vertrag mit dem Server bleibt gleich |
| `/var/lib/schullinux-transfer/state.json` (neu) | Zustand: was zuletzt abgelegt wurde (Größe, Inode, mtime, ctime, SHA-256), Prüfsummen der Abgaben | root, 0700/0600 | nur der Abgleich; gelöscht beim Profilreset |

Der Schreibschutz ist ein Hinweis, keine Sicherheitsgrenze: Das Schülerkonto besitzt sein Home und kann Rechte ändern. Er sorgt dafür, dass Editoren schreibgeschützt öffnen und „Speichern unter“ anbieten.

## Abgleichsregeln für `~/Unterricht`
Je Original (SHA-256, zwischengespeichert nach Größe/Inode/mtime/ctime) und gleichnamige Schülerdatei:

1. Fehlt die Datei: ablegen (0444), Kopie in `Arbeitsdateien` anlegen, falls dort noch nichts gleichen Namens liegt.
2. Entspricht sie dem Original: nichts tun (übernimmt Altbestand, setzt 0444).
3. Entspricht sie unverändert der zuletzt abgelegten, älteren Fassung: durch die neue ersetzen (atomar; vorher Prüfung, dass der Eintrag noch dieselbe Datei ist; schrieb der Schüler noch währenddessen in die alte Datei, wird deren Inhalt als „Name (Schülerfassung).ext“ gesichert).
4. Sonst gilt sie als bearbeitet und **bleibt**. Gibt es eine neuere Fassung, liegt sie als „Name (neu von Lehrkraft).ext“ (weitere: „… 2)“) daneben, einmal je Fassung, nie ersetzt. Ein vorhandener gleichnamiger Eintrag (auch ein Link) wird nie benutzt, sondern die nächste Nummer.
5. Ein Link an dieser Stelle wird selbst ersetzt, nie verfolgt. Ordner, FIFOs im Weg: Fehlermeldung im Journal, nichts angefasst. Entfernt die Lehrkraft ein Original, bleibt alles auf dem Client.

Erkennung „bearbeitet“: Hash- und ctime-Vergleich gegen den Zustand. Ohne oder bei beschädigtem Zustand gilt jede abweichende Datei als bearbeitet (sichere Seite). Eine geänderte Zeitstempel-Angabe schützt nicht, ctime lässt sich nicht fälschen.

## Abgaben und Manifest
`~/Abgabe` wird wie bisher (Grenzen 200 Dateien/500 MiB/100 MiB je Datei, 1 GiB frei, kein Link, keine Punktdatei) nach `abgabe/` kopiert; unveränderte Dateien werden nicht erneut geschrieben. Jeder Lauf schreibt danach `abgabe/.manifest.json` (Temp-Datei `.manifest-*`, `fsync`, `rename`):

`{"version":1,"written_at":<epoch>,"complete":true|false,"files":[{"name","size","sha256"}]}`

- `files`: alle regulären Dateien im Abholordner mit einem Namen, den der Server abholt (Regel wie `app.submission_name`; Punktdateien ausgenommen), Größe und SHA-256 des tatsächlich dort liegenden Inhalts, sortiert. Bereits abgeholte Dateien bleiben aufgeführt (nichts wird gelöscht).
- `complete` ist nur `true`, wenn jede sichtbare Datei in `~/Abgabe` kopiert wurde und sich keine während oder nach dem Kopieren geändert hat. `false` bei: Ordner, Link, FIFO, Hardlink, zu großer Datei, Mengengrenze, zu wenig Speicher, Namen, die der Server nicht abholt, zurückgeholt wirkendem Namen, Änderung während des Kopierens, Kopierfehler, nicht lesbarem `~/Abgabe`.
- Auslöser: Minutentakt und `schullinux-transfer-sync.path` (`PathChanged=/home/schueler/Abgabe`, kein neuer Dienst; Zusammenfassung mehrerer Speichervorgänge durch 2 s Verzögerung). Der Zeitgeber bleibt Rückfall.
- Scheitert die Synchronisation, bleiben alle Dateien in `~/Abgabe` (Abgleich löscht nie) und werden vom Profilreset wie bisher gesichert; das Manifest nennt `complete=false`.

## Wechselwirkung mit dem Profilreset
Die Sperre `/run/schullinux-transfer/lock` bleibt gemeinsam. Der Reset (vor LightDM, unverändert streng) sichert zusätzlich `~/Arbeitsdateien` per Umbenennen nach `/var/lib/schulprofil/abgaben/<Ordner>/arbeit/` (14 Tage, nur root, gleiche Grenzen). Bei Platzmangel weichen Arbeitsdateien vor Abgaben. `zurueckholen` stellt weiterhin nur `home` und `austausch` wieder her; `arbeit/` holt die Administration von Hand. `.manifest*` im Austauschordner wird weder gezählt noch gesichert, sondern entfernt, ebenso `state.json`. Das Muster (`sichern`) schließt `Arbeitsdateien` aus. Der Installer verlangt ein Profilwerkzeug, das `Arbeitsdateien` kennt (sonst würde ein alter Reset sie ohne Sicherung löschen).

## Migration (idempotent)
`sudo bash deployment/client/setup.sh profil` (Verzeichnis `deployment/client`), danach `sudo bash client/install-transfer-client.sh` bei abgemeldetem Schüler. Vorhandene Dateien bleiben. Beim ersten Lauf: unveränderte Altkopien werden übernommen (0444, Kopie in `Arbeitsdateien`); abweichende gelten als bearbeitet und erhalten daneben die Originalfassung als „(neu von Lehrkraft)“; `~/Unterricht` wird 0555. Wiederholung oder verlorener Zustand erzeugen nichts Neues (Test `test_migration_keeps_files_and_is_idempotent`).

## Restrisiken
1. Fenster von Mikrosekunden beim Ersetzen einer unveränderten Datei: ein Speichern per Umbenennen genau dann ginge verloren; Speichern in die alte Datei wird erkannt und gesichert. Wegen 0555 praktisch nur direkt nach `chmod`.
2. 0555 verhindert „Speichern“ per Temp-Datei in `~/Unterricht` (z. B. LibreOffice-Sperrdatei); Schüler müssen in `~/Arbeitsdateien` arbeiten (Unterweisung nötig). Altbestand bearbeiteter Dateien bleibt dort, aber ohne Speichermöglichkeit per Umbenennen.
3. `~/Arbeitsdateien` wird beim Reset nur 14 Tage gesichert und nicht automatisch zurückgeholt; Schüler müssen nach dem Unterricht abgeben.
4. Die Wirkung von `PathChanged`, 0555 und LibreOffice ist nur auf einem echten Xubuntu-Client prüfbar.


## Hinweis zur Nachprüfung
Der Schreibschutz (Ordner 0555, Dateien 0444) in `~/Unterricht` ist ein Hinweis und **keine Sicherheitsgrenze**: Der Ordner gehört dem Schüler und kann von ihm wieder beschreibbar gemacht werden. Die Erkennung bearbeiteter Dateien (Zustand unter `/var/lib/schullinux-transfer/state.json`, nur root) schützt unabhängig davon vor dem Überschreiben.

## 0.17.0
Das Verzeichniskonzept (`~/Unterricht`, `~/Arbeitsdateien`, `~/Abgabe`) und alle Schutzmaßnahmen bleiben unverändert (bearbeitete Dateien werden nie überschrieben, neue Fassungen als „Name (neu von Lehrkraft).ext“, Profilreset und lokale Abgabensicherung). Neu: Verteilung aus der Materialbibliothek nutzt dieselben Regeln; Integrität (Größe + SHA-256) auf allen Stufen (FILE_TRANSFER.md); das Abgabe-Manifest trägt zusätzlich das Feld `closure` (Hash der Nonce des Prüfungsabschlusses, API_VERTRAG_PRUEFUNGSABSCHLUSS.md). Der Root-Helfer schreibt die Nonce nur in `/run/schullinux-transfer/` (root-eigen), nie in schülerkontrollierte Pfade; die Synchronisation liest sie nach Erhalt der Sperre.
