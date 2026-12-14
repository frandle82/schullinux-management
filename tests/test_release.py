#!/usr/bin/env python3
"""Statische Release-, UI- und Installationsprüfung ohne Root-Rechte."""
import pathlib, unittest
ROOT=pathlib.Path(__file__).parents[1]
class ReleaseTest(unittest.TestCase):
 def test_release_layout(self):
  for f in ('VERSION','app.py','manage.py','static/index.html','scripts/install.sh','scripts/update.sh','systemd/schullinux.service','nginx/schullinux.conf','TESTING.md','CHANGELOG.md'):
   self.assertTrue((ROOT/f).is_file(),f)
  self.assertEqual((ROOT/'VERSION').read_text().strip(),'0.5.0-rc.1')
 def test_transfer_client_keeps_authorized_key_readable(self):
  client=(ROOT/'client/install-transfer-client.sh').read_text()
  self.assertIn('AuthorizedKeysFile /etc/ssh/authorized_keys/slmc-transfer',client)
  self.assertIn('chown slmc-transfer:slmc-transfer /etc/ssh/authorized_keys/slmc-transfer',client)
  self.assertIn('PasswordAuthentication no',client)
 def test_ui_has_required_controls(self):
  ui=(ROOT/'static/index.html').read_text()
  for text in ('/static/style.css','/static/app.js','Bildschirme aktualisieren','Sperren','Entsperren','Nachricht','Programm starten','Webseite öffnen','Neustarten','Herunterfahren','Alle auswählen','Dateien verteilen','Dateien einsammeln','upload-files','collect-files'):
   self.assertIn(text,ui)
 def test_install_has_safety_measures(self):
  install=(ROOT/'scripts/install.sh').read_text(); update=(ROOT/'scripts/update.sh').read_text(); launcher=(ROOT/'scripts/schullinux-update').read_text()
  self.assertIn('Debian',install); self.assertIn('schullinux.service',install); self.assertIn('keine Änderung an Nginx oder TLS',update); self.assertIn('restore()',update); self.assertIn('/var/lib/schullinux',update)
  self.assertIn('-rc\\.[1-9][0-9]*',launcher)
  self.assertIn('Ungültiges Anwendungsverzeichnis',update)
 def test_non_root_service_and_tls(self):
  unit=(ROOT/'systemd/schullinux.service').read_text()
  nginx=(ROOT/'nginx/schullinux.conf').read_text()
  self.assertIn('User=schullinux',unit)
  self.assertNotIn('User=root',unit)
  for value in ('listen 8443 ssl;', '/etc/schullinux/tls.crt','/etc/schullinux/tls.key','client_max_body_size 100m;'):
   self.assertIn(value,nginx)
 def test_transfer_helper_compiles(self):
  source=(ROOT/'client/install-transfer-client.sh').read_text()
  helper=source.split("cat >/usr/local/libexec/schullinux-transfer-sync <<'EOF'\n",1)[1].split('\nEOF',1)[0]
  compile(helper,'transfer-sync','exec')
 def test_verified_veyon_api_shape(self):
  app=(ROOT/'app.py').read_text()
  for endpoint in ('http://127.0.0.1:11080/api/v1','authentication/{self.host}','"framebuffer"','feature/{uid}','Connection-Uid'):
   self.assertIn(endpoint,app)
if __name__=='__main__': unittest.main()
