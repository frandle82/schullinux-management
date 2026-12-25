# Trennung der Versionsstände 0.15.1 und 0.16.0

Stand 18.12.2026. Nichts ist committet; `VERSION` bleibt 0.15.0. Ausgang beider Stände: `ebbbde9` (0.15.0).

## Sicherung
Vor der Trennung wurden alle uncommitteten Änderungen gesichert: `~/schullinux-sicherung-2026-12-18/` (`tracked-changes.patch`, `untracked.txt`, `arbeitsstand-komplett.tar.gz`, `status.txt`, `HEAD.txt`, `SHA256SUMS`). Der Arbeitsbaum dieses Repositories wurde danach nur erweitert, nie zurückgesetzt.

## Aufbau
| Stand | Ort | Inhalt |
| --- | --- | --- |
| 0.15.1 | `~/schullinux-vorbereitung/v0.15.1/` (Baum, kein Git) und `0.15.0-zu-0.15.1.patch` | Ausgang + Stabilisierung (Server und Werkzeuge) |
| 0.16.0 | Arbeitsbaum dieses Repositories und `0.15.1-zu-0.16.0.patch` | 0.15.1 + persistenter Kanal, Agent 0.8.0, Aufbewahrung, Prüfungsabschluss, Verzeichniskonzept |

Prüfsummen: `~/schullinux-vorbereitung/PATCHES.sha256`. Binärdateien (nicht in den Textpatches): `agent-packages/0.8.0/package.tar.gz` und `manifest.sig` (Kopie: `~/schullinux-vorbereitung/agent-packages-0.8.0-binaer/`).

## Überprüfung (durchgeführt)
1. Ausgang (`git archive ebbbde9`) + `0.15.0-zu-0.15.1.patch` ergibt exakt den 0.15.1-Baum.
2. Dazu `0.15.1-zu-0.16.0.patch` ergibt exakt den Arbeitsbaum (ausgenommen die zwei Binärdateien).
3. Tests je Stand: `scripts/test.sh` mit Exit 0 (0.15.1: 703 Python-Tests, 0.16.0: 854, jeweils inklusive Installer-, Update-, Profilreset- und echtem Browsertest mit Chrome). Protokolle: `~/schullinux-vorbereitung/test-*.log`.

## Vorschlag für die Übernahme (nur nach Freigabe durch Andreas)
Zwei Commits/Pull Requests nacheinander: zuerst 0.15.1 (`fix:`), danach 0.16.0 (`feat:`) auf Basis von 0.15.1. Jeder Stand ist für sich testbar.

## Dateien 0.15.1 (gegenüber 0.15.0)
- geändert: CHANGELOG.md
- geändert: agent_async.py
- geändert: agent_server.py
- geändert: app.py
- geändert: client/schullinux-client-setup
- geändert: client/schullinux_school.py
- geändert: docs/CURRENT_STATE.md
- geändert: docs/HANDOVER.md
- geändert: docs/RELEASING.md
- geändert: docs/UPDATE_SECURITY.md
- geändert: nginx/schullinux.conf
- geändert: scripts/test.sh
- geändert: scripts/update.sh
- geändert: systemd/schullinux.service
- geändert: tests/test_agent_async.py
- geändert: tests/test_app.py
- geändert: tests/test_browser.sh
- geändert: tests/test_client_setup.py
- geändert: tests/test_enrollment.py
- geändert: tests/test_jobs.py
- geändert: tests/test_release.py
- geändert: tools/agentpkg.py
- neu: deployment/dev-keys.txt
- neu: deployment/release-keys.txt
- neu: deployment/server/nginx-real-ip.sh
- neu: docs/archiv/SICHERHEITSPRUEFUNG_0.15.1.md
- neu: tests/test_nginx_real_ip.sh
- neu: tests/test_release_keys.py

## Dateien 0.16.0 (gegenüber 0.15.1)
- geändert: CHANGELOG.md
- geändert: agent_async.py
- geändert: agent_server.py
- geändert: app.py
- geändert: client/install-transfer-client.sh
- geändert: client/schullinux-agent
- geändert: client/schullinux-transfer-sync
- geändert: deployment/client/profilctl
- geändert: docs/AGENT_PROTOCOL.md
- geändert: docs/ARCHITECTURE.md
- geändert: docs/CURRENT_STATE.md
- geändert: docs/HANDOVER.md
- geändert: docs/HARDWARE_REQUIREMENTS.md
- geändert: docs/IMPLEMENTATION_PLAN.md
- geändert: docs/PERFORMANCE_OPTIMIZATION.md
- geändert: docs/ROADMAP.md
- geändert: manage.py
- geändert: scripts/lib-files.sh
- geändert: scripts/test.sh
- geändert: sysmon.py
- geändert: tests/test_agent.py
- geändert: tests/test_agent_client.py
- geändert: tests/test_agent_update_client.py
- geändert: tests/test_app.py
- geändert: tests/test_profile_reset.sh
- geändert: tests/test_release.py
- geändert: tests/test_transfer_sync.py
- geändert: tools/loadtest_tls.py
- neu: agent-packages/0.8.0
- neu: agent_channel.py
- neu: docs/API_VERTRAG_PRUEFUNGSABSCHLUSS.md
- neu: docs/DATEIVERZEICHNISKONZEPT.md
- neu: docs/KONZEPT_0.17.0_ADVANCED_FILE_MANAGEMENT.md
- neu: docs/LASTTEST_0.16.0.md
- neu: docs/PRAXISABNAHME_0.16.0.md
- neu: docs/SICHERHEITSPRUEFUNG_0.16.0.md
- neu: docs/lasttest-0.16.0-baseline-0.15.0.json
- neu: docs/lasttest-0.16.0-transport.json
- neu: tests/test_agent_channel.py
- neu: tests/test_retention.py
