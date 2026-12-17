#!/bin/bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
python3 -m py_compile app.py manage.py agent_server.py
python3 -m unittest -v tests/test_app.py tests/test_release.py tests/test_transfer_sync.py tests/test_internet.py tests/test_agent.py tests/test_session_agent.py tests/test_agent_client.py
python3 -c 'import ast,sys; [ast.parse(open(f).read()) for f in sys.argv[1:]]' client/schullinux-agent client/schullinux-helper client/schullinux-session-agent
bash -n scripts/install.sh scripts/update.sh scripts/schullinux-update deployment/server/maintenance-add-client.sh client/install-agent-client.sh client/schullinux-unlock deployment/client/profilctl deployment/client/setup.sh client/install-transfer-client.sh
SCHULLINUX_TEST_MODE=1 bash tests/test_update.sh
bash tests/test_maintenance_add_client.sh
bash tests/test_profile_reset.sh
bash tests/test_browser.sh
echo 'Alle Backend-, Frontend- und Installationsprüfungen erfolgreich.'
