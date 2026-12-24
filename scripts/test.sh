#!/bin/bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
python3 -m py_compile app.py manage.py agent_server.py agent_update.py onboarding.py sysmon.py agent_async.py agent_channel.py storage.py certlife.py library.py uploads.py transfers.py exams_close.py client/schullinux_school.py tools/agentpkg.py tools/release_rotation.py
python3 -m unittest -v tests/test_app.py tests/test_release.py tests/test_transfer_sync.py tests/test_internet.py tests/test_agent.py tests/test_session_agent.py tests/test_agent_client.py tests/test_updater.py tests/test_agent_update.py tests/test_agent_update_client.py tests/test_jobs.py tests/test_enrollment.py tests/test_clientpkg.py tests/test_screenshot.py tests/test_migration.py tests/test_onboarding.py tests/test_client_setup.py tests/test_qr.py tests/test_system.py tests/test_performance.py tests/test_agent_async.py tests/test_agent_channel.py tests/test_release_keys.py tests/test_release_rotation.py tests/test_retention.py tests/test_storage.py tests/test_certlife.py tests/test_agent_renewal.py tests/test_closure_client.py tests/test_library.py tests/test_uploads.py tests/test_transfers.py tests/test_exams_close.py tests/test_library_api.py tests/test_security_fixes.py tests/test_lock_diagnostics.py
python3 -c 'import ast,sys; [ast.parse(open(f).read()) for f in sys.argv[1:]]' client/schullinux-agent client/schullinux-helper client/schullinux-session-agent client/schullinux-updater client/schullinux-client-setup client/schullinux-setup-helper client/schullinux-setup-gui
bash -n scripts/install.sh scripts/update.sh scripts/lib-files.sh tests/test_install.sh scripts/schullinux-update deployment/server/maintenance-add-client.sh deployment/server/update-0.15.0.sh deployment/server/nginx-real-ip.sh deployment/server/nginx-uploads.sh tests/test_nginx_uploads.sh client/install-agent-client.sh client/schullinux-unlock deployment/client/profilctl deployment/client/setup.sh deployment/client/profil-einspielen.sh client/install-transfer-client.sh
python3 tools/agentpkg.py check
python3 tools/agentpkg.py debcheck
SCHULLINUX_TEST_MODE=1 bash tests/test_update.sh
bash tests/test_install.sh
bash tests/test_maintenance_add_client.sh
bash tests/test_nginx_real_ip.sh
bash tests/test_nginx_uploads.sh
bash tests/test_profile_reset.sh
bash tests/test_browser.sh
echo 'Alle Backend-, Frontend- und Installationsprüfungen erfolgreich.'
