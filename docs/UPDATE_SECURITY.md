# Sicherheit der Agent-Updates

- **Signatur Pflicht.** Ohne gültige Signatur eines vertrauten Schlüssels wird nichts installiert; SHA-256 allein genügt nicht. ECDSA P-256 / SHA-256 über `openssl dgst` (ohne Python-Fremdbibliotheken).
- **Vertrauensanker auf dem Client**: `/etc/schullinux-update/trust/*.pub` (root-eigen, vom Installer gesetzt). Der Server kann dort nichts ändern; ein Server mit gestohlenem Zugang kann keine eigenen Pakete einspielen, weil ihm der private Signaturschlüssel fehlt.
- **Schlüsselrotation**: neuen Schlüssel erzeugen (`agentpkg.py keygen`), dessen öffentlichen Teil als `deployment/trust/<id>.pub` committen, ein Paket bauen, das beide Schlüssel als `trust-<id>.pub` mitliefert (das alte Paket ist mit dem alten Schlüssel signiert), verteilen; danach mit dem neuen Schlüssel signieren. Kompromittierter Schlüssel: neues, mit dem **neuen** Schlüssel signiertes Paket mit `revoke_keys` verteilen. Ein Schlüssel, dessen privater Teil verloren ist, erzwingt die einmalige Neuinstallation der Clients (`schullinux-client-setup --migrate`).
- **Rückstufungsschutz**: Zielversion muss größer als die installierte und die zuletzt erfolgreich installierte sein (Bodendatei).
- **Archivprüfung**: nur Dateien aus dem Manifest, nur reguläre Dateien, Namen aus einer festen Allowlist (`COMPONENTS`/`UNITS`/`trust-*.pub`), keine Links, Verzeichnisse, FIFOs, keine absoluten oder `..`-Pfade, Größen- und Anzahlgrenzen.
- **Kleiner privilegierter Helfer**: Der Agent läuft als `slmc-agent` ohne root; der Root-Helfer kennt nur feste Aktionen mit streng geprüften Parametern, keine freie Befehlsausführung. Der Updater arbeitet nur im root-eigenen Arbeitsverzeichnis, nie in schülerbeschreibbaren Pfaden.
- **Kein Zugang für Schüler**: Download nur mit gültigem Gerätezertifikat und nur für den zugestellten Auftrag und die freigegebene Version.
- **Erfolg ist bewiesen, nicht behauptet**: neue Version + gültiges Zertifikat + Funktionsprüfung, sonst Rollback.
- **Nicht gelöst**: Ein Angreifer mit root auf dem Client ist außerhalb des Modells. Die Signaturprüfung des Installationspakets (.deb) beim ersten Bezug beruht auf der Prüfsumme im Dashboard (CLIENT_INSTALLATION.md).
