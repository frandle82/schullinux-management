# SchulLinux Management Center

Installierbare Version **0.2.0** für Debian 13. Die Anwendung verwaltet Räume und Geräte in einer erhaltenen SQLite-Datenbank, authentifiziert Lehrkräfte und Administratoren mit rollenbasierten Rechten und steuert Veyon-Geräte über deren WebAPI.

## Installation

Auf dem Managementserver das freigegebene Release entpacken und als root ausführen:

```bash
sudo bash scripts/install.sh
sudo /opt/schullinux/manage.py create-admin ADMINNAME
```

Die Oberfläche ist danach über `https://SERVERNAME/` erreichbar. Der Installer erzeugt zunächst ein selbstsigniertes Zertifikat unter `/etc/schullinux/tls/`; dieses muss vor dem Produktiveinsatz durch ein vertrauenswürdiges Zertifikat ersetzt werden.

Veyon 4.11.7 muss auf jedem Schülergerät mit aktivierter HTTPS-WebAPI, einem vertrauenswürdigen Management-Schlüssel und einem passenden Zertifikat laufen. `/etc/schullinux/veyon.json` enthält nur Zielparameter und den Pfad zum privaten Veyon-Schlüssel; der Schlüssel selbst wird weder in SQLite noch im Webbrowser gespeichert.

Die verwendeten API-Aufrufe entsprechen der Veyon-WebAPI: `POST/DELETE /api/v1/authentication/{host}`, `GET /api/v1/framebuffer` und `PUT /api/v1/feature/{UUID}` mit `active` und `arguments`. Die UUIDs für Sperren, Energie, Textnachricht, Programm und Website sind im Veyon-Quellcode/der offiziellen WebAPI-Referenz geprüft.

## Update und Rollback

Der vorhandene Deploy-Key-Launcher lädt ausschließlich signierte/benannte Release-Tags. Ein Update wird so ausgeführt:

```bash
sudo schullinux-update v0.2.0
```

Der Installer installiert den Launcher nach `/usr/local/sbin/schullinux-update`. Existiert der bereits verwendete Deploy-Key `/root/.ssh/schullinux_github`, legt er außerdem den schreibgeschützten Checkout unter `/opt/schullinux-repository` an. Fehlt der Schlüssel, wird die Installation nicht unsicher umgangen; der Hinweis nennt die noch notwendige Bereitstellung.

`scripts/update.sh` prüft Python und Nginx vor dem Neustart, sichert Code und `/var/lib/schullinux` nach `/var/backups/schullinux-*` und stellt bei Fehlern automatisch beides wieder her. Die SQLite-Datenbank bleibt bei Installation und Update erhalten.

## Tests

```bash
python3 -m py_compile app.py manage.py
python3 -m unittest -v tests/test_app.py
```

## Erforderliche Praxistests

Vor dem Einsatz müssen ein echtes Veyon-4.11.7-Schülergerät und die Schul-PKI geprüft werden: Schlüsselauthentifizierung, TLS-Zertifikatskette, Bildschirmbild, Sperren/Entsperren, Nachricht, Start von erlaubtem Programm/HTTPS-URL sowie Neustart/Herunterfahren. Diese Funktionen lassen sich ohne ein reales Veyon-Endgerät nicht aussagekräftig automatisiert bestätigen.
