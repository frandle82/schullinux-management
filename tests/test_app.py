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
 def test_health(self): self.assertEqual(self.call('/api/health')[2]['version'],'0.5.0-rc.5')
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
 def admin_session(self):
  _,h,login=self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'})
  return {'Cookie':h['Set-Cookie'],'X-CSRF-Token':login['csrf']}
 def test_me_exposes_no_secrets(self):
  head=self.admin_session();_,_,me=self.call('/api/me',headers=head)
  self.assertEqual(set(me['user']),{'id','username','role'})
 def test_room_device_crud_and_status(self):
  head=self.admin_session()
  self.assertEqual(self.call('/api/rooms','POST',{'name':'Raum CRUD'},head)[0],'201 Created')
  rid=app.con().execute("SELECT id FROM rooms WHERE name='Raum CRUD'").fetchone()[0]
  status,_,dup=self.call('/api/rooms','POST',{'name':'Raum CRUD'},head);self.assertEqual(status,'400 Bad Request');self.assertNotIn('UNIQUE',dup['error'])
  self.assertEqual(self.call(f'/api/rooms/{rid}','PUT',{'name':'Raum CRUD 2'},head)[0],'200 OK')
  self.assertEqual(self.call('/api/devices','POST',{'name':'PC-CRUD','host':'pc-crud.local','room_id':rid},head)[0],'201 Created')
  did=app.con().execute("SELECT id FROM devices WHERE host='pc-crud.local'").fetchone()[0]
  self.assertEqual(self.call(f'/api/devices/{did}','PUT',{'name':'PC-CRUD','host':'pc-crud.local','room_id':rid,'enabled':False},head)[0],'200 OK')
  self.assertEqual(app.con().execute('SELECT enabled FROM devices WHERE id=?',(did,)).fetchone()[0],0)
  self.assertEqual(self.call(f'/api/devices/{did}','PUT',{'name':'x','host':'bad host!'},head)[0],'400 Bad Request')
  self.assertEqual(self.call(f'/api/devices/{did}','PUT',{'name':'x','host':'ok.local','room_id':99999},head)[0],'400 Bad Request')
  self.assertEqual(self.call('/api/devices/424242','DELETE',None,head)[0],'404 Not Found')
  with app.con() as c:c.execute('UPDATE devices SET enabled=1 WHERE id=?',(did,))
  original=app.socket.create_connection
  class Dummy:
   def __enter__(s):return s
   def __exit__(s,*a):return False
  def fake(addr,timeout=None):
   if addr[0]=='pc-crud.local':return Dummy()
   raise OSError('nope')
  try:
   app.socket.create_connection=fake
   _,_,st=self.call('/api/devices/status',headers=head);self.assertTrue(st['devices'][str(did)]['online'])
  finally: app.socket.create_connection=original
  self.assertEqual(self.call(f'/api/rooms/{rid}','DELETE',None,head)[0],'200 OK')
  self.assertIsNone(app.con().execute('SELECT room_id FROM devices WHERE id=?',(did,)).fetchone()[0])
  self.assertEqual(self.call(f'/api/devices/{did}','DELETE',None,head)[0],'200 OK')
 def test_user_management_rules(self):
  head=self.admin_session()
  self.assertEqual(self.call('/api/users','POST',{'username':'lehrer1','password':'LangesPasswort123','role':'lehrkraft'},head)[0],'201 Created')
  users=self.call('/api/users',headers=head)[2]['users'];self.assertTrue(all('password' not in u for u in users))
  teacher=[u for u in users if u['username']=='lehrer1'][0];admin=[u for u in users if u['username']=='admin'][0]
  _,th,tl=self.call('/api/login','POST',{'username':'lehrer1','password':'LangesPasswort123'});thead={'Cookie':th['Set-Cookie'],'X-CSRF-Token':tl['csrf']}
  self.assertEqual(self.call('/api/users',headers=thead)[0],'403 Forbidden')
  self.assertEqual(self.call(f"/api/users/{teacher['id']}",'DELETE',None,thead)[0],'403 Forbidden')
  self.assertEqual(self.call(f"/api/users/{admin['id']}",'DELETE',None,head)[0],'400 Bad Request')
  self.assertEqual(self.call(f"/api/users/{admin['id']}",'PUT',{'role':'lehrkraft'},head)[0],'400 Bad Request')
  self.assertEqual(self.call(f"/api/users/{teacher['id']}",'PUT',{'role':'lehrkraft','password':'kurz'},head)[0],'400 Bad Request')
  self.assertEqual(self.call(f"/api/users/{teacher['id']}",'PUT',{'role':'lehrkraft','password':'NeuesPasswort1234'},head)[0],'200 OK')
  self.assertEqual(self.call('/api/me',headers=thead)[2]['user'],None)
  self.assertEqual(self.call('/api/login','POST',{'username':'lehrer1','password':'NeuesPasswort1234'})[0],'200 OK')
  self.assertEqual(self.call(f"/api/users/{teacher['id']}",'DELETE',None,head)[0],'200 OK')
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
 def test_presentation_start_and_stop(self):
  head=self.admin_session()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(201,'Quelle','quelle.local',1),(202,'Ziel-A','ziel-a.local',1),(203,'Ziel-B','ziel-b.local',1),(204,'Aus','aus.local',0)")
  calls=[];original=app.veyon_features;fail={'host':None}
  def fake(host,cl):
   calls.append((host,list(cl)))
   if host==fail['host']:raise RuntimeError('Veyon nicht erreichbar')
  try:
   app.veyon_features=fake
   status,_,r=self.call('/api/presentation','POST',{'action':'start','device_ids':[201,202,203],'source_id':201,'mode':'fullscreen'},head)
   self.assertEqual(status,'200 OK');self.assertEqual(len(r['results']),3)
   self.assertEqual(calls[0][0],'quelle.local');self.assertEqual(calls[0][1],[(app.DEMO['server'],True,{'demoServerPort':11400,'vncServerPortOffset':0})])
   client=[c for c in calls if c[0]=='ziel-a.local'][0][1][0];self.assertEqual(client,(app.DEMO['fullscreen'],True,{'demoServerHost':'quelle.local','demoServerPort':11400}))
   self.assertFalse(any(h=='quelle.local' and cl[0][0]==app.DEMO['fullscreen'] for h,cl in calls[1:]))
   for bad in ({'action':'start','device_ids':[201,202],'source_id':999,'mode':'window'},{'action':'start','device_ids':[201],'source_id':201,'mode':'window'},{'action':'start','device_ids':[201,202],'source_id':201,'mode':'x'},{'action':'start','device_ids':[201,204],'source_id':201,'mode':'window'},{'action':'pause','device_ids':[201]}):
    self.assertEqual(self.call('/api/presentation','POST',bad,head)[0],'400 Bad Request',bad)
   calls.clear();fail['host']='quelle.local'
   status,_,r=self.call('/api/presentation','POST',{'action':'start','device_ids':[201,202],'source_id':201,'mode':'window'},head)
   self.assertEqual(status,'502 Bad Gateway');self.assertEqual(len(calls),1)
   fail['host']=None;calls.clear()
   status,_,r=self.call('/api/presentation','POST',{'action':'stop','device_ids':[201,202,204]},head)
   self.assertEqual(status,'200 OK');self.assertEqual(len(calls),2);self.assertEqual([x[0] for x in calls[0][1]],[app.DEMO['server'],app.DEMO['fullscreen'],app.DEMO['window']])
   self.assertEqual(self.call('/api/presentation','POST',{'action':'stop','device_ids':[201]},{})[0],'403 Forbidden')
  finally: app.veyon_features=original
 def test_exam_lifecycle(self):
  head=self.admin_session()
  with app.con() as c:
   c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(301,'Pr-1','pr1.local',1),(302,'Pr-2','pr2.local',1),(303,'Pr-3','pr3.local',1),(304,'Pr-aus','pr-aus.local',0)")
   c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,?,?)",('lehrer-pr',app.password_hash('LehrerPasswort123'),'lehrkraft',app.now()))
  _,th,tl=self.call('/api/login','POST',{'username':'lehrer-pr','password':'LehrerPasswort123'});thead={'Cookie':th['Set-Cookie'],'X-CSRF-Token':tl['csrf']}
  upload=Path(app.DATA)/'uploads';upload.mkdir(parents=True,exist_ok=True);fid='a'*32+'-pruefung.txt';(upload/fid).write_text('Aufgabe')
  vcalls=[];tcalls=[];orig=(app.veyon_features,app.transfer_to_device,app.sftp)
  def fake_v(host,calls):vcalls.append((host,[(u,a,x) for u,a,x in calls]))
  def fake_t(host,local,remote='unterricht'):tcalls.append((host,Path(local).name))
  def fake_sftp(_h,commands):
   if commands[0].startswith('ls '):return 'abgabe/loesung.txt\n'
   Path(shlex.split(commands[0])[2]).write_text('x');return ''
  try:
   app.veyon_features,app.transfer_to_device,app.sftp=fake_v,fake_t,fake_sftp
   good={'title':'Mathe Klausur','duration_minutes':45,'device_ids':[301,302],'file_ids':[fid]}
   for bad in ({**good,'title':'<b>'},{**good,'duration_minutes':3},{**good,'duration_minutes':'x'},{**good,'device_ids':[301,304]},{**good,'file_ids':['../etc/passwd']},{**good,'file_ids':['b'*32+'-fehlt.txt']},{**good,'device_ids':[]}):
    self.assertEqual(self.call('/api/exams','POST',bad,thead)[0],'400 Bad Request',bad)
   self.assertEqual(self.call('/api/exams','POST',good,{})[0],'403 Forbidden')
   status,_,r=self.call('/api/exams','POST',good,thead);self.assertEqual(status,'201 Created')
   exam=r['exam'];self.assertEqual(exam['status'],'running');self.assertEqual(exam['ends_at']-exam['started_at'],45*60)
   self.assertEqual(sorted(h for h,_ in tcalls),['pr1.local','pr2.local']);self.assertEqual(tcalls[0][1],fid)
   self.assertTrue(all('Mathe Klausur' in c[1][0][2]['text'] for c in vcalls))
   self.assertEqual(self.call('/api/exams','POST',{**good,'device_ids':[302,303],'file_ids':[]},thead)[0],'400 Bad Request')
   # Sichtbarkeit: Administrator sieht alle, andere Lehrkraft nur eigene
   self.assertEqual(len(self.call('/api/exams',headers=head)[2]['exams'])>=1,True)
   with app.con() as c:c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,?,?)",('lehrer-x',app.password_hash('LehrerPasswort123'),'lehrkraft',app.now()))
   _,xh,xl=self.call('/api/login','POST',{'username':'lehrer-x','password':'LehrerPasswort123'});xhead={'Cookie':xh['Set-Cookie'],'X-CSRF-Token':xl['csrf']}
   self.assertEqual(self.call('/api/exams',headers=xhead)[2]['exams'],[])
   self.assertEqual(self.call(f"/api/exams/{exam['id']}/end",'POST',{},xhead)[0],'404 Not Found')
   vcalls.clear()
   status,_,r=self.call(f"/api/exams/{exam['id']}/end",'POST',{'collect':True,'lock':True},thead);self.assertEqual(status,'200 OK')
   ended=r['exam'];self.assertEqual(ended['status'],'ended');self.assertIsNotNone(ended['ended_at'])
   col=ended['results']['end']['collection'];self.assertEqual(len(col['results']),2)
   status,hd,data=self.call(col['download'],headers={'Cookie':th['Set-Cookie']});self.assertEqual(status,'200 OK')
   with zipfile.ZipFile(io.BytesIO(data)) as z:self.assertEqual(len(z.namelist()),2)
   self.assertTrue(any(c[1][0][0]==app.FEATURES['sperren'][0] for c in vcalls))
   self.assertEqual(self.call(f"/api/exams/{exam['id']}/end",'POST',{},thead)[0],'400 Bad Request')
   self.assertEqual(self.call('/api/exams','POST',{**good,'device_ids':[301],'file_ids':[]},thead)[0],'201 Created')
  finally: app.veyon_features,app.transfer_to_device,app.sftp=orig
 def test_exam_table_migration_is_idempotent(self):
  with app.con() as c:app.migrate(c);app.migrate(c);self.assertIn('ends_at',app.columns(c,'exams'))
if __name__=='__main__': unittest.main()
