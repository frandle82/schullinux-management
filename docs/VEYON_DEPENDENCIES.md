# Veyon-Abhängigkeiten (Stand: Stabilisierung 0.17.0)

**Keine Laufzeitabhängigkeit mehr.** Der Server spricht weder die Veyon-WebAPI (11080) noch den Veyon-Dienst (11100) an; Betriebsarten, Feature-UUIDs, Standbild-Rückfall und der Veyon-Demo-Präsentationsmodus sind entfernt. Kein Ersatz-Präsentationsmodus.

| Bleibt | Grund |
| --- | --- |
| `/etc/schullinux/veyon.json`, `SCHULLINUX_CONFIG` | nur noch `wol_broadcast`/`wol_port` für Wake-on-LAN; Name aus Kompatibilität beibehalten |
| Tabelle `presentations`, Setting `control_mode` | keine destruktive Migration; Rückstufung auf 0.16.0 |
| Feld `veyon` in `client/schullinux-maint` | reine Versionsauskunft; Änderung würde neue signierte Pakete erfordern |
| `deployment/server/backup.sh` | sichert `/etc/veyon`, falls vorhanden |
| Audit-Namen in `static/extras.js` | alte Protokolleinträge bleiben lesbar |
| Vorhandene Veyon-Installationen, Gruppen, Schlüssel | werden nie verändert |

## Folgen beim Update eines Bestands
- Geräte ohne registrierten und verbundenen Agenten sind nicht mehr steuerbar und gelten als offline, auch wenn sie bisher über Veyon bedient wurden.
- Ohne wirksame `/etc/schullinux/agent.json` gibt es gar keine Gerätesteuerung (`update.sh` warnt).
- Der Präsentationsmodus entfällt ersatzlos; Programme starten nur aus dem Katalog.

## Offen für Andreas
`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.claude/`, `.agent/` nennen noch Veyon-WebAPI, Skill und Subagent `veyon`. Agentenanweisungen wurden nicht ohne Freigabe geändert.

Frühere Stände: [VEYON_MIGRATION.md](VEYON_MIGRATION.md) (historisch).
