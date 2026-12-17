# Lasttest Live-Vorschauen (0.10.0)

Die automatischen Tests (30 Attrappen-Agenten, 6 Lehrkräfte, `tests/test_agent.py`) prüfen nur, dass Grenzen und Protokoll unter Gleichzeitigkeit stimmen. Sie sagen nichts über CPU, Netz oder GStreamer. Diese Szenarien sind mit echten Geräten durchzuführen.

## Messen
Am Client (Terra N4000), je Szenario 5 Minuten, Schüler arbeitet mit Firefox und LibreOffice:
```bash
pidstat -u -r -p "$(pgrep -d, -f schullinux-session-agent)" 5 60   # Paket sysstat
top -b -d 5 -n 60 | grep -E '^%Cpu|MiB Mem'
journalctl --user -f | grep 'Live:'                               # Stufenwechsel
```
Am Server:
```bash
pid=$(systemctl show -p MainPID --value schullinux)
watch -n5 "ls /proc/$pid/fd | wc -l; ps -o %cpu=,rss= -p $pid; ss -tn state established '( sport = :8444 )' | wc -l"
```

## Szenarien
| Nr | Aufbau | Bestanden, wenn | Ergebnis |
| --- | --- | --- | --- |
| S0 | 1 Client, kein Strom (Vergleichswert) | Werte notiert | |
| S1 | 1 Client, 1 Vorschau | Session-Agent im Mittel unter 10 % eines Kerns, Bedienung am Client nicht spürbar langsamer | |
| S2 | 1 Client, 1 Einzelansicht | Wie bisher (5–8 % CPU gesamt bei 0.9.0), Bild flüssig | |
| S3 | 1 Client, 2 Vorschauen (2 Lehrkräfte) | Keine Stufenwechsel-Schleife (höchstens 2 Wechsel je Minute) | |
| S4 | 1 Client unter Volllast (`stress-ng --cpu 2 --timeout 120`), Einzelansicht | Stufe sinkt innerhalb 20 s, Bild bleibt; nach Lastende steigt sie wieder; iPad spielt ohne Neuöffnen weiter | |
| S5 | 4 Clients, iPad, Übersicht offen | 4 bewegte Karten innerhalb 30 s; CPU je Client wie S1 | |
| S6 | 20 Clients, iPad, Übersicht; 5 Minuten scrollen | Nie mehr als 4 Ströme; keine Fehlermeldungen; offene Dateien am Server unter 200; Oberfläche bedienbar | |
| S7 | Wie S6 mit 3 Lehrkräften gleichzeitig | Dashboard antwortet unter 2 s; je Gerät höchstens 2 Vorschauen | |
| S8 | Während S6 eine Einzelansicht öffnen und schließen | Vorschauen enden sofort, Einzelansicht innerhalb 5 s, danach kommen die Vorschauen wieder | |
| S9 | 15 Minuten Übersicht offen lassen | Vorschauen werden nach etwa 9,5 Minuten neu aufgebaut, ohne 60 s Standbild | |
| S10 | WLAN eines Clients 20 s aus | Nur diese Karte fällt auf Standbild/Fehler; kommt ohne Neuladen zurück | |
