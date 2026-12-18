#!/usr/bin/env python3
"""Statische Release-, UI- und Installationsprüfung ohne Root-Rechte."""
import os, pathlib, subprocess, sys, unittest
ROOT=pathlib.Path(__file__).parents[1]
class ReleaseTest(unittest.TestCase):
 def test_release_layout(self):
  for f in ('VERSION','app.py','manage.py','static/index.html','scripts/install.sh','scripts/update.sh','systemd/schullinux.service','nginx/schullinux.conf','TESTING.md','CHANGELOG.md'):
   self.assertTrue((ROOT/f).is_file(),f)
  self.assertEqual((ROOT/'VERSION').read_text().strip(),'0.15.0')
 def test_transfer_client_keeps_authorized_key_readable(self):
  client=(ROOT/'client/install-transfer-client.sh').read_text()
  self.assertIn('AuthorizedKeysFile /etc/ssh/authorized_keys/slmc-transfer',client)
  self.assertIn('chown slmc-transfer:slmc-transfer /etc/ssh/authorized_keys/slmc-transfer',client)
  self.assertIn('PasswordAuthentication no',client)
 def test_ui_has_required_controls(self):
  ui=(ROOT/'static/index.html').read_text()
  for text in ('/static/style.css','/static/app.js','Bildschirme aktualisieren','Sperren','Entsperren','Nachricht','Programm starten','Webseite öffnen','Neustarten','Herunterfahren','Alle auswählen','Dateien verteilen','Dateien einsammeln','upload-files','collect-files','wake-selected','eingaben_sperren','eingaben_entsperren','abmelden','change-password','data-view="audit"','/static/extras.js'):
   self.assertIn(text,ui)
 def test_install_has_safety_measures(self):
  install=(ROOT/'scripts/install.sh').read_text(); update=(ROOT/'scripts/update.sh').read_text(); launcher=(ROOT/'scripts/schullinux-update').read_text()
  self.assertIn('Debian',install); self.assertIn('schullinux.service',install); self.assertIn('Nginx wird nur um die Zeile X-Real-IP ergänzt',update); self.assertIn('restore()',update); self.assertIn('/var/lib/schullinux',update)
  self.assertIn('-rc\\.[1-9][0-9]*',launcher)
  self.assertIn('Ungültiges Anwendungsverzeichnis',update)
 def test_non_root_service_and_tls(self):
  unit=(ROOT/'systemd/schullinux.service').read_text()
  nginx=(ROOT/'nginx/schullinux.conf').read_text()
  self.assertIn('User=schullinux',unit)
  self.assertNotIn('User=root',unit)
  for value in ('listen 8443 ssl;', '/etc/schullinux/tls.crt','/etc/schullinux/tls.key','client_max_body_size 100m;'):
   self.assertIn(value,nginx)
 def test_transfer_helper_is_installed_from_file(self):
  client=(ROOT/'client/install-transfer-client.sh').read_text()
  compile((ROOT/'client/schullinux-transfer-sync').read_text(),'transfer-sync','exec')
  self.assertIn('"$here/schullinux-transfer-sync" /usr/local/libexec/schullinux-transfer-sync',client)
  self.assertIn('client/schullinux-transfer-sync',(ROOT/'scripts/update.sh').read_text())
 def test_verified_veyon_api_shape(self):
  app=(ROOT/'app.py').read_text()
  for endpoint in ('http://127.0.0.1:11080/api/v1','authentication/{self.host}','"framebuffer"','feature/{uid}','Connection-Uid'):
   self.assertIn(endpoint,app)
 def test_maintenance_client_is_whitelisted_and_restricted(self):
  installer=(ROOT/'client/install-maintenance-client.sh').read_text()
  for needed in ('restrict,command="/usr/local/libexec/schullinux-maint-gate"','visudo -cf','PermitTTY no','DisableForwarding yes','PasswordAuthentication no','passwd -l slmc-maint'):
   self.assertIn(needed,installer)
  sudoers=[l for l in installer.splitlines() if l.startswith('slmc-maint ALL=')][0]
  self.assertNotIn('*',sudoers);self.assertEqual(sudoers.count('schullinux-maint '),7)
  gate=(ROOT/'client/schullinux-maint-gate').read_text()
  self.assertNotIn('eval',gate);self.assertNotIn('$SSH_ORIGINAL_COMMAND',gate.replace('${SSH_ORIGINAL_COMMAND:-}',''))
  for script in ('client/install-maintenance-client.sh','client/schullinux-maint-gate','deployment/server/maintenance-key.sh'):
   self.assertEqual(subprocess.run(['bash','-n',str(ROOT/script)]).returncode,0,script)
 def test_maintenance_scripts_reject_unknown_actions(self):
  for bad in ('rm','status;id','','STATUS','upgrade --force'):
   run=subprocess.run([sys.executable,str(ROOT/'client/schullinux-maint'),bad],capture_output=True,text=True);self.assertEqual(run.returncode,2,bad);self.assertIn('nicht erlaubt',run.stdout)
  self.assertEqual(subprocess.run([sys.executable,str(ROOT/'client/schullinux-maint')],capture_output=True).returncode,2)
  if os.geteuid()!=0:
   self.assertEqual(subprocess.run([sys.executable,str(ROOT/'client/schullinux-maint'),'upgrade'],capture_output=True).returncode,4)
  for bad in ('status; id','rm -rf /','','status extra'):
   env={**os.environ,'SSH_ORIGINAL_COMMAND':bad};run=subprocess.run(['bash',str(ROOT/'client/schullinux-maint-gate')],env=env,capture_output=True,text=True);self.assertEqual(run.returncode,2,bad);self.assertIn('nicht erlaubt',run.stdout)
 def test_publish_workflow_is_guarded(self):
  wf=(ROOT/'.github/workflows/publish.yml').read_text()
  self.assertIn('workflow_dispatch',wf); self.assertNotIn('push:',wf)
  for needle in ('keine Release-Assets','refs/heads/main','accepted_sha','veröffentlichen','environment: release','--verify-tag','existiert bereits','bash scripts/test.sh'):
   self.assertIn(needle,wf)
  self.assertEqual(wf.count('contents: write'),1)
 def test_every_local_module_the_service_imports_is_in_the_installer_file_list(self):
  """0.16.0: agent_channel.py fehlte zunächst in der Dateiliste; ein Update hätte den asynchronen Agentenserver beschädigt."""
  import ast,re
  root=pathlib.Path(__file__).resolve().parents[1]
  listed=set(re.search(r'SL_CODE_FILES=\((.*?)\)',(root/'scripts/lib-files.sh').read_text()).group(1).split())
  pending,seen=['app.py','manage.py'],set()
  while pending:
   name=pending.pop()
   if name in seen:continue
   seen.add(name)
   for node in ast.walk(ast.parse((root/name).read_text())):
    names=[a.name for a in node.names] if isinstance(node,ast.Import) else [node.module] if isinstance(node,ast.ImportFrom) and node.module else []
    for module in names:
     file=module.split('.')[0]+'.py'
     if (root/file).is_file():pending.append(file)
  self.assertTrue({'agent_channel.py','agent_async.py'}<=seen,seen)
  self.assertEqual(sorted(x for x in seen if x not in listed),[],'Module fehlen in scripts/lib-files.sh')
if __name__=='__main__': unittest.main()
