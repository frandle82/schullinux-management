# Sicherheitsprüfung 0.12.0

Unabhängige Prüfung durch den Subagenten `security-reviewer` (reine Quellcodeanalyse, kein Laufzeittest auf echter Hardware, keine Live-Probes).

| Nr. | Schwere | Befund | Stand |
| --- | --- | --- | --- |
| H1 | hoch | Wiederholung über Veyon (`via=veyon`) umging Prüfungsschutz, Bestätigung und Internetsperre und nahm Parameter aus der neuen Anfrage | behoben: gemeinsame Prüfung `guard_devices`, Wiederholung nutzt die gespeicherten Parameter; Regressionstest |
| M1 | mittel | Programmkatalog über freies Feld `application` umgehbar | behoben: freier Programmaufruf nur in der Betriebsart `legacy`, sonst Katalog-ID; `application` neben `app` wird abgelehnt |
| M2 | mittel | Prüfungsschutz und Bestätigung hingen von der Betriebsart ab | behoben: Prüfungen und Bestätigung vor der Verzweigung |
| M3 | mittel | Sperren laufen im Schülerkonto; Statusfelder stammen vom Client | **bekannte Einschränkung**, siehe unten |
| N1 | niedrig | Offene Nachrichten mit Bestätigung können Entsperr-Aufträge bis zu 10 min blockieren | offen, dokumentiert |
| N2 | niedrig | Sperrfenster meldet Erfolg auch ohne Tastatur-/Mausgriff | offen, dokumentiert |
| N3 | niedrig | Server-URL-Prüfung schwächer als Client | behoben (kein `\`, keine Zugangsdaten in der URL, keine Steuer-/Formatzeichen) |
| N4 | niedrig | Textprüfung Server/Client unterschiedlich | behoben (Formatzeichen, Zeilentrenner) |
| N5 | niedrig | Programme über PATH des Schülers; Nachrichtentext 7 Tage in `agent_jobs.params` | offen, dokumentiert |

Ohne Befund geprüft: Systemhelfer (feste Aktionen, keine Shell), Agent (Parameterprüfung, Replay-Schutz, keine offenen Ports), Sitzungs-Agent (kein Markup, nur http/https, `/etc/schullinux-apps.json` nur von root), Notfallfreigabe, `schullinux-unlock`, Installer, Updater, SQL parametrisiert, CSRF für alle neuen POST/PUT, keine unsicheren DOM-Zugriffe in `jobs.js`/`admin.js`.

Nicht geprüft: Laufzeitverhalten (VT-Wechsel, Tastenkürzel unter Grab), Transaktionsverhalten von `BEGIN IMMEDIATE` unter Last, bestehende Live- und Internetsperre-Pfade. Die Nachprüfung der Korrekturen erfolgte durch Regressionstests, nicht durch eine zweite unabhängige Prüfung.

## Bekannte Einschränkung M3: Sperren sind Unterrichtsmittel, keine Sicherheitsgrenze

Der Sitzungs-Agent läuft im Schülerkonto. Wer dort Prozesse beenden kann, hebt Bildschirm- und Eingabesperre auf (Neustart des Agenten hebt Sperren auf) oder kann Rückmeldungen wie „gesperrt“ oder „gelesen“ fälschen. Deshalb:
- Sperren, Nachrichten und Programmstarts nicht für Prüfungsaufsicht oder Disziplinarbeweise verwenden.
- Statusanzeigen („Sperre“, „gelesen“) sind vom Client gemeldet, nicht serverseitig verifiziert.
- Ein Administrator kann Neustart/Herunterfahren zur Durchsetzung nutzen; der Server bleibt Quelle der Wahrheit für Aufträge, nicht für den Zustand am Client.
