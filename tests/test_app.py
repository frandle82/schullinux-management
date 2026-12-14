#!/usr/bin/env python3
import io, json, os, shlex, tempfile, unittest, zipfile
from pathlib import Path
TMP=tempfile.TemporaryDirectory(); os.environ['SCHULLINUX_DATA_DIR']=TMP.name; os.environ['SCHULLINUX_DB']=str(Path(TMP.name)/'db.sqlite'); os.environ['SCHULLINUX_INITIAL_PASSWORD']='SicheresTestpasswort!'
import app
class AppTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls): app.init_db()
 def call(self,path,method='GET',data=None,headers={}):
  raw=json.dumps(data or {}).encode(); result=[]
  env={'REQUEST_METHOD':method,'PATH_INFO':path,'CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw),'HTTP_COOKIE':headers.get('Cookie',''),'HTTP_X_CSRF_TOKEN':headers.get('X-CSRF-Token','')}
  response=app.application(env,lambda status,h:result.extend([status,h]));out=b''.join(response)
  close=getattr(response,'close',None)
  if close:close()
  try: payload=json.loads(out)
  except (json.JSONDecodeError,UnicodeDecodeError): payload=out
  return result[0],dict(result[1]),payload
 def test_health(self): self.assertEqual(self.call('/api/health')[2]['version'],'0.5.0-rc.1')
 def test_static_mime_and_csp(self):
  status,h,_=self.call('/'); self.assertEqual(status,'200 OK'); self.assertIn("style-src 'self'",h['Content-Security-Policy'])
  status,h,_=self.call('/static/style.css'); self.assertEqual(status,'200 OK'); self.assertEqual(h['Content-Type'],'text/css; charset=utf-8');self.assertEqual(h['X-Content-Type-Options'],'nosniff')
  status,h,_=self.call('/static/app.js'); self.assertEqual(status,'200 OK'); self.assertEqual(h['Content-Type'],'application/javascript; charset=utf-8')
 def test_login_and_inventory(self):
  status,h,x=self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'}); self.assertEqual(status,'200 OK'); self.assertIn('Secure',h['Set-Cookie']); self.assertEqual(self.call('/api/inventory',headers={'Cookie':h['Set-Cookie']})[0],'200 OK')
 def test_legacy_name_hash_users_migrate_and_login(self):
  old_db,old_data=app.DB,app.DATA
  with tempfile.TemporaryDirectory() as directory:
   try:
    app.DATA=Path(directory); app.DB=Path(directory)/'db.sqlite'
    with app.con() as c:c.execute('CREATE TABLE users(name TEXT PRIMARY KEY,hash TEXT,role TEXT)');c.execute('CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT,ip TEXT,room TEXT)');c.execute('INSERT INTO users VALUES(?,?,?)',('altadmin',app.password_hash('AltesPasswort!123'),'admin'));c.execute('INSERT INTO devices VALUES(1,"PC1","10.1.1.195","Raum 1")')
    app.init_db(); cols=app.columns(app.con(),'users'); self.assertTrue({'id','username','password'}<=cols)
    status,_,payload=self.call('/api/login','POST',{'username':'altadmin','password':'AltesPasswort!123'}); self.assertEqual(status,'200 OK');self.assertEqual(payload['user']['role'],'administrator');self.assertEqual(app.con().execute('SELECT host FROM devices WHERE id=1').fetchone()[0],'10.1.1.195')
   finally: app.DB,app.DATA=old_db,old_data
 def test_legacy_insert_assigns_id(self):
  old_db,old_data=app.DB,app.DATA
  with tempfile.TemporaryDirectory() as directory:
   try:
    app.DATA=Path(directory); app.DB=Path(directory)/'db.sqlite'
    with app.con() as c:
     c.execute('CREATE TABLE users(name TEXT PRIMARY KEY,hash TEXT,role TEXT,id INTEGER,username TEXT,password TEXT)')
     c.execute("INSERT INTO users(name,id,username,role) VALUES('old',1,'old','admin')")
    app.init_db()
    with app.con() as c:
     c.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",('new',app.password_hash('Testpasswort123!'),'administrator'))
     self.assertIsNotNone(c.execute("SELECT id FROM users WHERE username='new'").fetchone()[0])
    self.assertEqual(self.call('/api/login','POST',{'username':'new','password':'Testpasswort123!'})[0],'200 OK')
   finally: app.DB,app.DATA=old_db,old_data
 def test_status_requires_login(self):
  self.assertNotEqual(self.call('/api/devices/status')[0],'200 OK')
 def test_host_validation(self):
  self.assertRaises(ValueError,app.host,'bad host!')
 def test_collect_creates_authenticated_zip(self):
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(99,'Test-PC','10.1.1.195',1)")
  _,h,login=self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'})
  original=app.sftp
  def fake_sftp(_host,commands):
   command=commands[0]
   if command.startswith('ls '): return 'abgabe/abgabe-test.txt\n'
   if command.startswith('get '):
    local=Path(shlex.split(command)[2]);local.write_text('eingesammelt')
    return ''
   raise AssertionError(command)
  try:
   app.sftp=fake_sftp
   _,_,result=self.call('/api/files/collect','POST',{'device_ids':[99]},{'Cookie':h['Set-Cookie'],'X-CSRF-Token':login['csrf']})
   status,headers,data=self.call(result['download'],'GET',headers={'Cookie':h['Set-Cookie']})
   self.assertEqual(status,'200 OK');self.assertEqual(headers['Content-Type'],'application/zip')
   with zipfile.ZipFile(io.BytesIO(data)) as archive:self.assertEqual(archive.read('Test-PC-99/abgabe-test.txt'),b'eingesammelt')
  finally: app.sftp=original
 def test_file_collection_requires_csrf_and_hides_other_users_archive(self):
  with app.con() as c:
   c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(98,'Test-PC-2','10.1.1.196',1)")
   c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,?,?)",('lehrkraft',app.password_hash('SicheresLehrkraftPasswort!'),'lehrkraft',app.now()))
  _,admin_headers,admin=self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'})
  status,_,_=self.call('/api/files/collect','POST',{'device_ids':[98]},{'Cookie':admin_headers['Set-Cookie']})
  self.assertEqual(status,'403 Forbidden')
  original=app.sftp
  def fake_sftp(_host,commands):
   if commands[0].startswith('ls '): return 'abgabe/test.txt\n'
   Path(shlex.split(commands[0])[2]).write_text('test');return ''
  try:
   app.sftp=fake_sftp
   _,_,result=self.call('/api/files/collect','POST',{'device_ids':[98]},{'Cookie':admin_headers['Set-Cookie'],'X-CSRF-Token':admin['csrf']})
   _,teacher_headers,_=self.call('/api/login','POST',{'username':'lehrkraft','password':'SicheresLehrkraftPasswort!'})
   status,_,_=self.call(result['download'],'GET',headers={'Cookie':teacher_headers['Set-Cookie']})
   self.assertEqual(status,'404 Not Found')
  finally: app.sftp=original
if __name__=='__main__': unittest.main()
