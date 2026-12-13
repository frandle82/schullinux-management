#!/usr/bin/env python3
"""Statische Release-, UI- und Installationsprüfung ohne Root-Rechte."""
import pathlib, unittest
ROOT=pathlib.Path(__file__).parents[1]
class ReleaseTest(unittest.TestCase):
 def test_release_layout(self):
  for f in ('VERSION','app.py','manage.py','static/index.html','scripts/install.sh','scripts/update.sh','systemd/schullinux.service','nginx/schullinux.conf'):
   self.assertTrue((ROOT/f).is_file(),f)
  self.assertEqual((ROOT/'VERSION').read_text().strip(),'0.2.3')
 def test_ui_has_required_controls(self):
  ui=(ROOT/'static/index.html').read_text()
  for text in ('/static/style.css','/static/app.js','Bildschirme aktualisieren','Sperren','Entsperren','Nachricht','Programm starten','Webseite öffnen','Neustarten','Herunterfahren','Alle auswählen'):
   self.assertIn(text,ui)
 def test_install_has_safety_measures(self):
  install=(ROOT/'scripts/install.sh').read_text(); update=(ROOT/'scripts/update.sh').read_text()
  self.assertIn('Debian',install); self.assertIn('schullinux.service',install); self.assertIn('keine Änderung an Nginx oder TLS',update); self.assertIn('restore()',update); self.assertIn('/var/lib/schullinux',update)
 def test_verified_veyon_api_shape(self):
  app=(ROOT/'app.py').read_text()
  for endpoint in ('http://127.0.0.1:11080/api/v1','authentication/{self.host}','framebuffer?width=480','feature/{uid}','Connection-Uid'):
   self.assertIn(endpoint,app)
if __name__=='__main__': unittest.main()
