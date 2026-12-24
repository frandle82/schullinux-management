# Bestehende Clients auf die neue Agent-Generation bringen (gültig ab 0.13.0, Ablauf ab 0.14.0)

**Einmaliger Schritt je Client mit Agent 0.6.0 oder älter.** Diese Agenten kennen die zentrale Aktualisierung nicht, und der Wartungskanal erlaubt bewusst keine freie Befehlsausführung. Clients, die bereits Agent 0.7.x haben, werden ausschließlich zentral aktualisiert: Dashboard → Geräteeinrichtung → **Agenten und Updates**. Am Client ist dann nichts zu tun.

Bei der Übernahme bleiben Registrierung, Gerätezertifikat, Konfiguration, Abgaben und Fernsteuerungsfreigabe erhalten. Es gibt keine erzwungene Neuregistrierung.

1. **Paket holen (am Client, Browser):** die Adresse `https://SERVER:8443/setup` öffnen (Adresse steht im Dashboard unter Installationspakete), Paket herunterladen. Bei einer Zertifikatswarnung abbrechen und die Schulkonfiguration vom Datenträger verwenden.
2. **Installieren und übernehmen:**

| Ausführungsort | Benutzer | Berechtigung | Befehl |
| --- | --- | --- | --- |
| Xubuntu-Schülercomputer | Administrator des Computers | sudo | `cd "$(xdg-user-dir DOWNLOAD 2>/dev/null \|\| echo "$HOME/Downloads")"` |
| Xubuntu-Schülercomputer | Administrator des Computers | sudo | `sudo apt install ./schullinux-client_<Version>_all.deb` |
| Xubuntu-Schülercomputer | Administrator des Computers | sudo | `sudo schullinux-client-setup --migrate --config /pfad/zu/schulkonfiguration.json` |

3. **Dashboard:** Agenten und Updates, Paket prüfen und freigeben, „Veraltete auswählen“, Pilotgerät, danach der Rest (höchstens vier gleichzeitig, einstellbar; raumweise möglich). Nicht erreichbare Geräte werden bei der nächsten Verbindung nachgeholt. Schlägt der Start eines neuen Agenten fehl, stellt der Updater die gesicherte Version selbst wieder her.
4. Der Schüler meldet sich einmal ab und an, damit der neue Sitzungsdienst startet.

Rückfall bei Problemen: `.bak`-Dateien neben den Programmen zurückkopieren und `sudo systemctl restart schullinux-agent`. Einen Rückfall auf Veyon gibt es seit 0.17.0 nicht mehr: Ein Gerät ohne funktionierenden Agenten ist nicht steuerbar.
