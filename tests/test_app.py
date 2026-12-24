#!/usr/bin/env python3
import io, json, os, shlex, tempfile, threading, time, unittest, urllib.request, zipfile
from unittest.mock import patch
from pathlib import Path
TMP=tempfile.TemporaryDirectory(); os.environ['SCHULLINUX_DATA_DIR']=TMP.name; os.environ['SCHULLINUX_DB']=str(Path(TMP.name)/'db.sqlite'); os.environ['SCHULLINUX_INITIAL_PASSWORD']='SicheresTestpasswort!'
import app
class AppTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls): app.init_db()
 def tearDown(self): app.SESSIONS.clear()
 def call(self,path,method='GET',data=None,headers={}):
  raw=json.dumps(data or {}).encode(); result=[]; path,_,query=path.partition('?')
  env={'REQUEST_METHOD':method,'PATH_INFO':path,'QUERY_STRING':query,'CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw),'HTTP_COOKIE':headers.get('Cookie',''),'HTTP_X_CSRF_TOKEN':headers.get('X-CSRF-Token','')}
  response=app.application(env,lambda status,h:result.extend([status,h]));out=b''.join(response)
  close=getattr(response,'close',None)
  if close:close()
  try: payload=json.loads(out)
  except (json.JSONDecodeError,UnicodeDecodeError): payload=out
  return result[0],dict(result[1]),payload
 def test_health(self): self.assertEqual(self.call('/api/health')[2]['version'],'0.17.0')
 def test_dashboard_brand_has_no_hardcoded_version(self):
  html=(Path(__file__).resolve().parent.parent/'static'/'index.html').read_text(encoding='utf-8');self.assertIn('id="app-version"',html);self.assertNotRegex(html,r'Management Center \d')  # C17-038: Version kommt von /api/health
 def test_static_mime_and_csp(self):
  status,h,_=self.call('/'); self.assertEqual(status,'200 OK'); self.assertIn("style-src 'self'",h['Content-Security-Policy'])
  index=(Path(__file__).resolve().parent.parent/'static'/'index.html').read_text(encoding='utf-8')
  self.assertNotRegex(index,r'(?i)<[^>]+\sstyle\s*=');self.assertNotRegex(index,r'(?i)<style[\s>]')  # C17-042: style-src 'self' blockiert Inline-Stile, das Dashboard darf keine enthalten
  status,h,_=self.call('/static/style.css'); self.assertEqual(status,'200 OK'); self.assertEqual(h['Content-Type'],'text/css; charset=utf-8');self.assertEqual(h['X-Content-Type-Options'],'nosniff')
  self.assertEqual(app.application({'PATH_INFO':'/favicon.ico','REQUEST_METHOD':'GET'},lambda s,h:self.assertEqual(s,'204 No Content')),[b''])  # C17-018
  self.assertEqual(app.safe_filename('Übung 1 (Teil A).txt'),'Übung 1 (Teil A).txt')  # C17-027
  for bad in ('a*b','a?b','x\ny','..',"a'b"): self.assertRaises(ValueError,app.safe_filename,bad)
  status,h,_=self.call('/static/app.js'); self.assertEqual(status,'200 OK'); self.assertEqual(h['Content-Type'],'application/javascript; charset=utf-8')
 def test_login_and_inventory(self):
  status,h,x=self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'}); self.assertEqual(status,'200 OK'); self.assertIn('Secure',h['Set-Cookie']); self.assertEqual(self.call('/api/inventory',headers={'Cookie':h['Set-Cookie']})[0],'200 OK')
 def test_me_hides_password_and_csrf(self):
  _,h,_=self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'})
  user=self.call('/api/me',headers={'Cookie':h['Set-Cookie']})[2]['user']
  self.assertEqual(user['username'],'admin')
  for k in ('password','hash','csrf'):self.assertNotIn(k,user)
 def test_legacy_room_column_does_not_override_assignment(self):
  from unittest.mock import patch
  old_db,old_data=app.DB,app.DATA
  with tempfile.TemporaryDirectory() as directory:
   try:
    app.DATA=Path(directory);app.DB=app.DATA/'alt.sqlite'
    with app.con() as c:c.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT UNIQUE,password TEXT); CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT,ip TEXT,room TEXT); INSERT INTO devices VALUES(1,'PC-1','10.0.0.1','Raum alt');")
    with patch.dict(os.environ,{'SCHULLINUX_INITIAL_PASSWORD':'SicheresTestpasswort!'}):app.init_db()
    _,h,_=self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'});cookie={'Cookie':h['Set-Cookie']}
    inv=lambda:{d['name']:(d['room_id'],d['room']) for d in self.call('/api/inventory',headers=cookie)[2]['devices']}
    self.assertEqual(inv()['PC-1'][1],'Raum alt')
    with app.con() as c:
     new=c.execute("INSERT INTO rooms(name,created_at) VALUES('Raum neu',?)",(app.now(),)).lastrowid
     c.execute("UPDATE devices SET room_id=? WHERE id=1",(new,))
     c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES('PC-2','10.0.0.2',?,?)",(new,app.now()))
    self.assertEqual(inv(),{'PC-1':(new,'Raum neu'),'PC-2':(new,'Raum neu')})
    with app.con() as c:c.execute("UPDATE devices SET room_id=NULL WHERE id=1");c.execute("DELETE FROM rooms WHERE name='Raum alt'")
    app.init_db()
    self.assertEqual(inv()['PC-1'],(None,None))
    with app.con() as c:
     self.assertIsNone(c.execute("SELECT 1 FROM rooms WHERE name='Raum alt'").fetchone())
     self.assertEqual(c.execute("SELECT room FROM devices WHERE id=1").fetchone()[0],'Raum alt')
   finally:app.DB,app.DATA=old_db,old_data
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
 def test_distribution_writes_a_part_file_and_renames_it(self):
  seen=[]
  with patch.object(app,'sftp',lambda host,commands:seen.append(commands)):
   app.transfer_to_device('pc1',Path('/tmp/Arbeitsblatt.pdf'))
  put,rm,rename=seen[0]
  part=shlex.split(put)[2]
  self.assertRegex(part,r'^unterricht/\.part-[0-9a-f]{12}$')
  self.assertEqual(shlex.split(rename)[1:],[part,'unterricht/Arbeitsblatt.pdf'])
  self.assertTrue(rm.startswith('-rm '),'ein fehlendes Ziel darf den Vorgang nicht abbrechen')
 def test_uploaded_file_reaches_the_device_under_its_own_name(self):
  # C17-036: Der Speichername im Upload-Ordner trägt einen 32-stelligen Code; er darf nicht auf dem Gerät erscheinen.
  upload=Path(app.DATA)/'uploads';upload.mkdir(parents=True,exist_ok=True);file_id='b'*32+'-Arbeitsblatt.pdf';(upload/file_id).write_bytes(b'x')
  puts=[]
  def fake_sftp(host,commands):
   puts.append(commands)
   return 'ok' if commands[0].startswith('get ') else ''
  class Ctl:
   def cancelled(self):return False
   def start_item(self,seq):pass
   def finish_item(self,seq,state,*a,**k):self.state=state
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(310,'Ue-1','ue1.local',1)")
  with patch.object(app,'sftp',fake_sftp),patch.object(app,'remote_check',lambda h,n,s,sha:('ok',n)):
   app.exec_distribute({'owner_name':'admin'},[{'seq':0,'device_id':310,'source_kind':'upload','source_ref':file_id}],Ctl())
  put,rm,rename=puts[0]
  self.assertEqual(shlex.split(rename)[2],'unterricht/Arbeitsblatt.pdf')
  self.assertEqual(shlex.split(rm)[1],'unterricht/Arbeitsblatt.pdf')
 def test_incomplete_upload_leaves_no_partial_file(self):
  head=self.admin_session()
  class Short:
   def read(self,n):return b'x'*10 if not getattr(self,'done',False) and not setattr(self,'done',True) else b''
  env={'REQUEST_METHOD':'POST','PATH_INFO':'/x','CONTENT_LENGTH':'100','HTTP_X_FILENAME':'a.txt','wsgi.input':Short(),'HTTP_COOKIE':head['Cookie'],'HTTP_X_CSRF_TOKEN':head['X-CSRF-Token']}
  before=set((app.DATA/'uploads').glob('*')) if (app.DATA/'uploads').exists() else set()
  with self.assertRaises(ValueError):app.save_upload(env)
  self.assertEqual(set((app.DATA/'uploads').glob('*')),before)
 def test_single_request_upload_is_on_disk_before_it_is_booked(self):
  head=self.admin_session();order=[]
  env={'REQUEST_METHOD':'POST','PATH_INFO':'/x','CONTENT_LENGTH':'4','HTTP_X_FILENAME':'a.txt','wsgi.input':io.BytesIO(b'data'),'HTTP_COOKIE':head['Cookie'],'HTTP_X_CSRF_TOKEN':head['X-CSRF-Token']}
  fsync,end=os.fsync,app.uploads.end_inline
  with patch.object(app.os,'fsync',lambda fd:(order.append('fsync'),fsync(fd))),patch.object(app.uploads,'end_inline',lambda *a:(order.append('booked'),end(*a))):
   _,target,_=app.save_upload(env)
  self.addCleanup(target.unlink)
  self.assertEqual(order[:3],['fsync','fsync','booked'])  # Datei, Verzeichnis, erst dann die Zeile
 def test_exam_end_still_locks_when_collecting_fails(self):
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(661,'PC-661','10.9.9.61',1)")
  self.addCleanup(lambda:app.con().execute('DELETE FROM devices WHERE id=661').connection.commit())
  calls=[]
  row={'devices':'[661]','title':'T','id':0,'results':'{}'}
  def boom(*a,**k):raise OSError('Platte voll')  # Anpassung 0.17.0: der Abschluss läuft über exams_close; Fehler in der Vorbereitung des Einsammelns
  with patch.object(app.exams_close,'prepare',boom),patch.object(app,'device_action',lambda u,d,a,p:calls.append(a) or []):
   with self.assertRaises(OSError):app.finish_exam({'username':'admin'},{'collect':True,'lock':True},row)
  self.assertEqual(calls,['nachricht','sperren'],'Nachricht und Sperre laufen trotz Fehler beim Einsammeln')
 def test_download_supports_resuming_with_byte_ranges(self):
  path=Path(tempfile.mkdtemp())/'a.zip';data=bytes(range(256))*10;path.write_bytes(data)
  def get(rng=None):
   out=[];env={'HTTP_RANGE':rng} if rng else {}
   body=b''.join(app.download(lambda status,h:out.extend([status,dict(h)]),path,'x.zip',env))
   return out[0],out[1],body
  status,headers,body=get();self.assertEqual((status,body,headers['Accept-Ranges']),('200 OK',data,'bytes'))
  status,headers,body=get('bytes=100-199');self.assertEqual((status,body,headers['Content-Range']),('206 Partial Content',data[100:200],f'bytes 100-199/{len(data)}'))
  status,headers,body=get('bytes=2000-');self.assertEqual((status,body,headers['Content-Length']),('206 Partial Content',data[2000:],str(len(data)-2000)))
  status,headers,body=get('bytes=-50');self.assertEqual((status,body),('206 Partial Content',data[-50:]))
  status,headers,body=get('bytes=0-99999');self.assertEqual((status,len(body)),('206 Partial Content',len(data)))
  self.assertEqual(get('bytes=5000-')[0],'416 Range Not Satisfiable')
  self.assertEqual(get('bytes=0-1,5-6')[0],'200 OK','mehrere Spannen: volle Antwort')
  self.assertEqual(get('bytes=-')[0],'200 OK')
 def test_collected_archive_stores_compressed_formats_without_recompressing(self):
  devices=[{'id':98,'name':'Z-PC','host':'z98'}]
  def fake_collect(device,work):
   (work/'x').mkdir(parents=True,exist_ok=True)
   for name,content in (('text.txt',b'a'*5000),('bild.png',b'\x89PNG'+b'b'*5000)):(work/'x'/name).write_bytes(content)
   return [('text.txt',work/'x'/'text.txt'),('bild.png',work/'x'/'bild.png')],[],[]
  with patch.object(app,'collect_from_device',fake_collect):
   job,_=app._collect_archive({'username':'admin'},devices)
  with zipfile.ZipFile(app.DATA/'collections'/f'{job}.zip') as z:
   kinds={i.filename.split('/')[-1]:i.compress_type for i in z.infolist()}
  self.assertEqual(kinds,{'text.txt':zipfile.ZIP_DEFLATED,'bild.png':zipfile.ZIP_STORED})
 def test_collect_creates_authenticated_zip(self):
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(99,'Test-PC','10.1.1.195',1)")
  _,h,login=self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'})
  original=app.sftp
  def fake_sftp(_host,commands):
   command=commands[0]
   if command.startswith('ls -ln '): return '-rw-r--r-- 1 1 1 11 Jan 1 00:00 abgabe-test.txt\n'
   if command.startswith('ls '): return 'abgabe/abgabe-test.txt\n'
   if command.startswith('get '):
    local=Path(shlex.split(command)[2]);local.write_text('eingesammelt')
    return ''
   raise AssertionError(command)
  try:
   app.sftp=fake_sftp
   _,_,result=self.call('/api/files/collect','POST',{'device_ids':[99]},{'Cookie':h['Set-Cookie'],'X-CSRF-Token':login['csrf']});result=self.finish(result)
   status,headers,data=self.call(result['download'],'GET',headers={'Cookie':h['Set-Cookie']})
   self.assertEqual(status,'200 OK');self.assertEqual(headers['Content-Type'],'application/zip')
   with zipfile.ZipFile(io.BytesIO(data)) as archive:self.assertEqual(archive.read('Test-PC-99/abgabe-test.txt'),b'eingesammelt')
  finally: app.sftp=original
  self.assertEqual((result['results'][0]['skipped'],result['results'][0]['ok']),([],True))
 def finish(self,accepted):
  """Die Übertragung läuft jetzt in der Warteschlange (202): warten, bis sie fertig ist, und das Ergebnis wie früher zusammenstellen."""
  import transfers
  self.assertTrue(transfers.wait_idle(20))
  with app.con() as c:
   job=dict(c.execute("SELECT * FROM transfer_jobs WHERE id=?",(accepted['id'],)).fetchone());row=c.execute("SELECT details FROM transfers WHERE id=?",(job['archive_id'],)).fetchone()
  return {**accepted,'state':job['state'],'error_code':job['error_code'],'id':job['archive_id'] or accepted['id'],'job':accepted['id'],
          'download':f"/api/files/collections/{job['archive_id']}.zip" if job['archive_id'] else None,'results':json.loads(row[0]) if row else []}
 def collect(self,devices,listing,get=None):
  """Einsammeln mit sftp-Attrappe; devices: {id: (Name, Host)}."""
  from unittest.mock import patch
  with app.con() as c:
   for i,(n,h) in devices.items():c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(?,?,?,1)",(i,n,h))
  head=self.admin_session()
  def fake(host,commands):
   words=shlex.split(commands[0])
   if words[:2]==['ls','-ln']:return '-rw-r--r-- 1 1 1 10 Jan 1 00:00 '+words[-1].rsplit('/',1)[-1]+'\n'
   if words[0]=='ls':return listing
   if get:get(words[1])
   Path(words[2]).write_text(words[1]);return ''
  with patch.object(app,'sftp',fake):
   status,_,result=self.call('/api/files/collect','POST',{'device_ids':list(devices)},head)
   self.assertEqual(status,'202 Accepted',result);result=self.finish(result)
  data=self.call(result['download'],headers=head)[2]
  with zipfile.ZipFile(io.BytesIO(data)) as z:return result['results'],{n:z.read(n).decode() for n in z.namelist()}
 def test_collect_unicode_names_and_reports_skipped(self):
  import unicodedata
  good=['Übung (1)+2, ß.txt',unicodedata.normalize('NFD','Lösung.odt'),'frueher-20261216-101500_Aufsatz.txt',' rand.txt ','ü'*120]
  bad=['a*.txt','frage?.txt','x[1].txt',"o'hara.txt",'a"b.txt','a\\b.txt','semi;kolon','x'*121,'bell\x07.txt','kaputt\ufffd']
  results,files=self.collect({701:('PC-701','pc701')},'sftp> ls -1 abgabe\n'+''.join(f'abgabe/{x}\n' for x in good+bad)+'\n')
  self.assertEqual(sorted(results[0]['files']),sorted(good))
  self.assertEqual(results[0]['skipped'],[x.replace('\x07','?') for x in bad])
  self.assertTrue(results[0]['ok'])
  self.assertEqual(files,{f'PC-701-701/{x}':'abgabe/'+x for x in good})
 def test_collect_keeps_other_files_when_one_fails(self):
  def get(remote):
   if remote.endswith('b.txt'):raise RuntimeError('Permission denied')
  results,files=self.collect({702:('PC-702','pc702')},'abgabe/a.txt\nabgabe/b.txt\nabgabe/c.txt\n',get)
  self.assertEqual((results[0]['ok'],results[0]['files']),(False,['a.txt','c.txt']))
  self.assertIn('b.txt: Permission denied',results[0]['error'])
  self.assertEqual(sorted(files),['PC-702-702/a.txt','PC-702-702/c.txt'])
 def test_collect_stops_when_connection_is_lost(self):
  tried=[]
  def get(remote):
   tried.append(remote)
   if remote.endswith('b.txt'):raise app.SftpLost('Connection closed')
  results,files=self.collect({703:('PC-703','pc703')},'abgabe/a.txt\nabgabe/b.txt\nabgabe/c.txt\n',get)
  self.assertEqual((len(tried),results[0]['files'],list(files)),(2,['a.txt'],['PC-703-703/a.txt']))
  self.assertIn('2 Datei(en)',results[0]['error'])
 def test_collect_survives_any_device_name(self):
  names={704:('Raum 1/PC (Müller)','pc704'),705:('..','pc705'),706:('a:b*?','pc706')}
  results,files=self.collect(names,'abgabe/a.txt\n')
  self.assertTrue(all(r['ok'] for r in results))
  self.assertEqual(sorted(files),['Geraet-705/a.txt','Raum 1_PC (Müller)-704/a.txt','a_b__-706/a.txt'])
 def test_collect_zip_failure_leaves_no_archive(self):
  from unittest.mock import patch
  with app.con() as c:
   c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(707,'PC-707','pc707',1)")
   before=c.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
  head=self.admin_session();folder=app.DATA/'collections';folder.mkdir(parents=True,exist_ok=True);old=set(folder.iterdir())
  def fake(host,commands):
   words=shlex.split(commands[0])
   if words[:2]==['ls','-ln']:return '-rw-r--r-- 1 1 1 1 Jan 1 00:00 a.txt\n'
   if words[0]=='ls':return 'abgabe/a.txt\n'
   Path(words[2]).write_text('a');return ''
  with patch.object(app,'sftp',fake),patch.object(zipfile.ZipFile,'write',side_effect=OSError(28,'Platte voll')):
   accepted=self.call('/api/files/collect','POST',{'device_ids':[707]},head);self.assertEqual(accepted[0],'202 Accepted');self.assertEqual(self.finish(accepted[2])['state'],'failed')  # Auftrag scheitert, nie als Erfolg
  self.assertEqual(set(folder.iterdir()),old)
  self.assertEqual(app.con().execute("SELECT COUNT(*) FROM transfers").fetchone()[0],before)
 def test_sftp_runs_with_utf8_locale(self):
  from unittest.mock import patch
  key=app.DATA/'key';key.write_text('k');seen={}
  def run(args,**kwargs):
   seen.update(kwargs['env']);return type('Done',(),{'returncode':seen.get('code',0),'stdout':'abgabe/ü.txt\n'.encode(),'stderr':b'weg'})()
  with patch.object(app,'transfer_config',lambda:{'identity_file':str(key),'known_hosts':str(key)}),patch.object(app.subprocess,'run',run),patch.dict(os.environ,{'LC_ALL':'C','SLMC_X':'1'}):
   self.assertEqual(app.sftp('pc',['ls -1 abgabe']),'abgabe/ü.txt\n')
   self.assertEqual((seen['LC_ALL'],seen['SLMC_X'],seen['PATH']),('C.UTF-8','1',os.environ['PATH']))
  with patch.object(app,'transfer_config',lambda:{'identity_file':str(key),'known_hosts':str(key)}),patch.object(app.subprocess,'run',lambda *a,**k:type('D',(),{'returncode':255,'stdout':b'','stderr':b'weg'})()):
   self.assertRaises(app.SftpLost,app.sftp,'pc',['ls'])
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
   _,_,st=self.call('/api/devices/status',headers=head);self.assertTrue(st['devices'][str(did)]['online']);self.assertEqual(st['devices'][str(did)]['via'],'veyon')
   self.assertEqual(self.call('/api/control-mode','PUT',{'mode':'agent-only'},head)[0],'200 OK')
   _,_,st=self.call('/api/devices/status',headers=head);self.assertFalse(st['devices'][str(did)]['online']);self.assertEqual(st['devices'][str(did)]['agent'],'nicht registriert')
   with app.con() as c:c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(?,?,?,?,?,?)",(did,'fp-status',1,int(time.time()),'0.7.0','[]'))
   _,_,st=self.call('/api/devices/status',headers=head);self.assertEqual(st['devices'][str(did)],{'online':True,'via':'agent'})
   with app.con() as c:c.execute("DELETE FROM agents WHERE device_id=?",(did,))
   self.assertEqual(self.call('/api/control-mode','PUT',{'mode':'agent-first'},head)[0],'200 OK')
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
   if commands[0].startswith('ls -ln '):return '-rw-r--r-- 1 1 1 1 Jan 1 00:00 test.txt\n'
   if commands[0].startswith('ls '): return 'abgabe/test.txt\n'
   Path(shlex.split(commands[0])[2]).write_text('test');return ''
  try:
   app.sftp=fake_sftp
   _,_,result=self.call('/api/files/collect','POST',{'device_ids':[98]},{'Cookie':admin_headers['Set-Cookie'],'X-CSRF-Token':admin['csrf']});result=self.finish(result)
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
  def fake_t(host,local,remote='unterricht',name=None):tcalls.append((host,name or Path(local).name))
  def fake_sftp(_h,commands):
   if commands[0].startswith('ls -ln '):return '-rw-r--r-- 1 1 1 1 Jan 1 00:00 loesung.txt\n'
   if commands[0].startswith('ls '):return 'abgabe/loesung.txt\n'
   Path(shlex.split(commands[0])[2]).write_text('x');return ''
  try:
   app.veyon_features,app.transfer_to_device,app.sftp=fake_v,fake_t,fake_sftp
   good={'title':'Mathe Klausur','duration_minutes':45,'device_ids':[301,302],'file_ids':[fid]}
   for bad in ({**good,'title':'<b>'},{**good,'duration_minutes':3},{**good,'duration_minutes':'x'},{**good,'device_ids':[301,304]},{**good,'file_ids':['../etc/passwd']},{**good,'file_ids':['b'*32+'-fehlt.txt']},{**good,'device_ids':[]}):
    self.assertEqual(self.call('/api/exams','POST',bad,thead)[0],'400 Bad Request',bad)
   self.assertEqual(self.call('/api/exams','POST',good,{})[0],'403 Forbidden')
   status,_,r=self.call('/api/exams','POST',good,thead);self.assertEqual(status,'201 Created')
   with app.con() as c:  # C17-033: Merker je Gerät
    for did in good['device_ids']:self.assertIsNone(app.exams_close.later_start(c,r['exam']['id'],did))
    self.assertEqual({x['exam_id'] for x in c.execute("SELECT exam_id FROM exam_device_starts WHERE device_id IN (%s)"%','.join('?'*len(good['device_ids'])),good['device_ids'])},{r['exam']['id']})
   exam=r['exam'];self.assertEqual(exam['status'],'running');self.assertEqual(exam['ends_at']-exam['started_at'],45*60)
   self.assertEqual(sorted(h for h,_ in tcalls),['pr1.local','pr2.local']);self.assertEqual(tcalls[0][1],'pruefung.txt','C17-036: ohne den Code des Speichernamens')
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
 def test_exam_automatic_end(self):
  head=self.admin_session()
  with app.con() as c:
   c.execute("UPDATE exams SET status='ended' WHERE status='running'")
   c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(651,'Auto-1','auto1.local',1),(652,'Auto-2','auto2.local',1),(653,'Auto-3','auto3.local',1)")
  calls=[];orig=(app.veyon_features,app.collect_from_device,app.gather_manifests,app.exams_close.SLEEP,app.exams_close.prepare)  # Anpassung 0.17.0: neuer Ablauf statt collect_archive
  def fake_v(host,c):calls.append((host,c[0][0]))
  def status(i):
   with app.con() as c:return c.execute("SELECT status FROM exams WHERE id=?",(i,)).fetchone()["status"]
  try:
   app.veyon_features=fake_v;app.collect_from_device=lambda d,t:([],[],[]);app.gather_manifests=lambda devices,work,ctx:{x['id']:(None,'fehlt',[]) for x in devices};app.exams_close.SLEEP=lambda s:time.sleep(0.02)
   base={'title':'Auto','duration_minutes':5,'file_ids':[]}
   self.assertEqual(self.call('/api/exams','POST',{**base,'device_ids':[651],'auto_end':{'lock':'ja'}},head)[0],'400 Bad Request')
   auto=self.call('/api/exams','POST',{**base,'device_ids':[651],'auto_end':{'collect':True,'lock':True}},head)[2]['exam']
   manual=self.call('/api/exams','POST',{**base,'device_ids':[652]},head)[2]['exam']
   calls.clear()
   app.end_due_exams(auto['ends_at']+app.EXAM_AUTO_GRACE-1);self.assertEqual(status(auto['id']),'running')
   app.end_due_exams(auto['ends_at']+app.EXAM_AUTO_LATEST+1);self.assertEqual(status(auto['id']),'running')
   with app.con() as c:c.execute("INSERT INTO exam_closures(id,exam_id,attempt,state,created_at) VALUES('open1',?,1,'collecting',1)",(auto['id'],))  # offener Abschluss statt EXAM_ENDING
   app.end_due_exams(auto['ends_at']+100);self.assertEqual(status(auto['id']),'running')
   with app.con() as c:c.execute("DELETE FROM exam_closures WHERE id='open1'")
   app.end_due_exams(manual['ends_at']+100)
   self.assertEqual((status(auto['id']),status(manual['id'])),('ended','running'))
   self.assertEqual({h for h,_ in calls},{'auto1.local'});self.assertIn(app.FEATURES['sperren'][0],[f for _,f in calls])
   with app.con() as c:row=c.execute("SELECT results FROM exams WHERE id=?",(auto['id'],)).fetchone()
   self.assertTrue(json.loads(row['results'])['end']['auto'])
   broken=self.call('/api/exams','POST',{**base,'device_ids':[653],'auto_end':{'collect':True}},head)[2]['exam']
   def fail(*a,**k):raise OSError('Platte voll')
   app.exams_close.prepare=fail;calls.clear()
   app.end_due_exams(broken['ends_at']+100);app.end_due_exams(broken['ends_at']+110)
   self.assertEqual(status(broken['id']),'running');self.assertEqual(len(calls),1)
  finally:app.veyon_features,app.collect_from_device,app.gather_manifests,app.exams_close.SLEEP,app.exams_close.prepare=orig
 def test_school_networks_are_private_and_admin_only(self):
  self.assertEqual(app.clean_networks(['10.1.1.26/24',' Schule.LAN. ','10.1.1.0/24','']),['10.1.1.0/24','schule.lan'])
  for bad in (['0.0.0.0/0'],['8.8.8.0/24'],['::/0'],['com'],['schule.lan'],['10.1.1.0/24','300.1.1.1'],['10.1.1.0/24','schule.de'],['10.1.1.0/24','eu.org'],['10.1.1.0/24','a'*64+'.lan'],['10.0.0.0/8']*21,'10.0.0.0/8'):
   with self.assertRaises(ValueError,msg=bad):app.clean_networks(bad)
  self.assertEqual(app.internet_payload(),app.internet_whitelist())
 def test_internet_block_api(self):
  head=self.admin_session()
  self.assertEqual(self.call('/api/internet/whitelist','POST',{'domains':[]},{})[0],'403 Forbidden')
  for bad in (['localhost'],['a b.de'],['10.0.0.1'],'x.de',['x.de']*201):
   self.assertEqual(self.call('/api/internet/whitelist','POST',{'domains':bad},head)[0],'400 Bad Request',bad)
  r=self.call('/api/internet/whitelist','POST',{'domains':['https://Wikipedia.org/wiki','*.bücher.de','wikipedia.org','']},head)[2]
  self.assertEqual(r['domains'],['wikipedia.org','xn--bcher-kva.de'])
  self.assertEqual(self.call('/api/internet',headers=head)[2]['domains'],r['domains'])
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(661,'Net-1','net1.local',1)")
  calls=[];orig=(app.maint_ssh,app.maintenance_config)
  try:
   app.maintenance_config=lambda:{};app.maint_ssh=lambda host,action,data=None:(calls.append((host,action,data)),{'ok':True,'blocked':action=='internet-on','filter_running':True})[1]
   for act in ('rm','internet-on',None):self.assertEqual(self.call('/api/internet','POST',{'action':act,'device_ids':[661]},head)[0],'400 Bad Request')
   res=self.call('/api/internet','POST',{'action':'sperren','device_ids':[661]},head)[2]['results']
   self.assertTrue(res[0]['blocked']);self.assertEqual(calls[-1][:2],('net1.local','internet-on'));self.assertEqual(json.loads(calls[-1][2]),r['domains'])
   self.call('/api/internet','POST',{'action':'freigeben','device_ids':[661]},head);self.assertEqual(calls[-1],('net1.local','internet-off',None))
  finally:app.maint_ssh,app.maintenance_config=orig
 def test_exam_table_migration_is_idempotent(self):
  with app.con() as c:app.migrate(c);app.migrate(c);self.assertIn('ends_at',app.columns(c,'exams'))
 def test_maintenance_api_and_rules(self):
  head=self.admin_session()
  with app.con() as c:
   c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(401,'Wa-1','wa1.local',1),(402,'Wa-2','wa2.local',1),(403,'Wa-aus','wa-aus.local',0)")
   c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,?,?)",('lehrer-wa',app.password_hash('LehrerPasswort123'),'lehrkraft',app.now()))
  _,th,tl=self.call('/api/login','POST',{'username':'lehrer-wa','password':'LehrerPasswort123'});thead={'Cookie':th['Set-Cookie'],'X-CSRF-Token':tl['csrf']}
  self.assertEqual(self.call('/api/maintenance',headers=thead)[0],'403 Forbidden')
  self.assertEqual(self.call('/api/maintenance','POST',{'action':'status','device_ids':[401]},thead)[0],'403 Forbidden')
  self.assertEqual(self.call('/api/maintenance','POST',{'action':'status','device_ids':[401]},{'Cookie':head['Cookie']})[0],'403 Forbidden')
  old_cfg,old_ssh,old_spawn,old_sleep,old_wait=app.MAINT_CFG,app.maint_ssh,app.spawn,app.SLEEP,app.REBOOT_WAIT
  try:
   app.MAINT_CFG=Path(app.DATA)/'fehlt.json'
   self.assertEqual(self.call('/api/maintenance',headers=head)[2]['configured'],False)
   old_t=app.TRANSFER_CFG;app.TRANSFER_CFG=Path(app.DATA)/'fehlt-transfer.json'
   self.assertEqual(self.call('/api/connections')[0],'403 Forbidden')
   self.assertEqual(self.call('/api/connections',headers=thead)[2],{'maintenance':{'configured':False,'ready':False},'transfer':{'configured':False,'ready':False}})
   key=Path(app.DATA)/'k';known=Path(app.DATA)/'kh';key.write_text('x');known.write_text('y')
   app.MAINT_CFG=Path(app.DATA)/'m-ok.json';app.MAINT_CFG.write_text(json.dumps({'identity_file':str(key),'known_hosts':str(known)}))
   app.TRANSFER_CFG=Path(app.DATA)/'t-halb.json';app.TRANSFER_CFG.write_text(json.dumps({'identity_file':str(key),'known_hosts':str(Path(app.DATA)/'weg')}))
   r=self.call('/api/connections',headers=thead)[2];self.assertEqual(r['maintenance'],{'configured':True,'ready':True});self.assertEqual(r['transfer'],{'configured':True,'ready':False})
   self.assertEqual(self.call('/api/maintenance',headers=head)[2]['ready'],True)
   self.assertNotIn(str(key),json.dumps(r))
   known.write_text('');self.assertEqual(self.call('/api/connections',headers=thead)[2]['maintenance'],{'configured':True,'ready':False})
   known.write_text('y');key.write_text('');self.assertEqual(self.call('/api/connections',headers=thead)[2]['maintenance'],{'configured':True,'ready':False})
   key.write_text('x');app.TRANSFER_CFG.write_text(app.MAINT_CFG.read_text())
   self.assertEqual(self.call('/api/connections',headers=thead)[2]['transfer'],{'configured':True,'ready':True})
   if os.geteuid()!=0:  # C17-010: vorhanden, aber für den Dienstnutzer gesperrt
    key.chmod(0)
    try:
     self.assertEqual(self.call('/api/connections',headers=thead)[2]['transfer'],{'configured':True,'ready':False})
     with self.assertRaisesRegex(RuntimeError,'nicht lesbar'):app.sftp('pc.local',['ls'])
    finally:key.chmod(0o600)
   app.TRANSFER_CFG=old_t;app.MAINT_CFG=Path(app.DATA)/'fehlt.json'
   status,_,r=self.call('/api/maintenance','POST',{'action':'status','device_ids':[401]},head);self.assertEqual(status,'400 Bad Request');self.assertIn('nicht konfiguriert',r['error'])
   app.MAINT_CFG=Path(app.DATA)/'maintenance.json';app.MAINT_CFG.write_text('{}')
   calls=[]
   def fake(host,action):
    calls.append((host,action))
    if host=='wa2.local':raise RuntimeError('Verbindung abgelehnt')
    return {'ok':True,'count':3,'upgradable':['a','b','c']} if action=='check' else {'ok':True,'hostname':host}
   app.maint_ssh=fake;app.spawn=lambda fn:fn()
   for bad in ({'action':'rm','device_ids':[401]},{'action':'status','device_ids':[]},{'action':'upgrade','device_ids':[401]},{'action':'reboot','device_ids':[401],'confirm':'ja'},{'action':'status','device_ids':[403]}):
    self.assertEqual(self.call('/api/maintenance','POST',bad,head)[0],'400 Bad Request',bad)
   self.assertEqual(calls,[])
   status,_,r=self.call('/api/maintenance','POST',{'action':'check','device_ids':[401,402]},head);self.assertEqual(status,'202 Accepted');self.assertEqual(len(r['started']),2)
   self.assertEqual(sorted(calls),[('wa1.local','check'),('wa2.local','check')])
   state={x['id']:x for x in self.call('/api/maintenance',headers=head)[2]['devices']}
   self.assertEqual(state[401]['runs']['check']['status'],'ok');self.assertEqual(state[401]['runs']['check']['result']['count'],3)
   self.assertEqual(state[402]['runs']['check']['status'],'error');self.assertIn('abgelehnt',state[402]['runs']['check']['result']['error'])
   status,_,r=self.call('/api/maintenance','POST',{'action':'upgrade','device_ids':[401],'confirm':True},head);self.assertEqual(status,'202 Accepted')
   self.assertEqual(calls[-1],('wa1.local','upgrade'))
   # Doppelstart: laufender Auftrag blockiert
   with app.con() as c:c.execute("INSERT INTO maintenance_runs(id,device_id,action,username,started_at,status) VALUES(?,402,'status','admin',?,'running')",('f'*32,int(time.time())))
   status,_,r=self.call('/api/maintenance','POST',{'action':'status','device_ids':[402]},head);self.assertEqual(r['started'],[]);self.assertEqual(len(r['skipped']),1)
   # Neustart: Auftrag bleibt 'running' (Geraet gesperrt), bis der Client mit kleiner Laufzeit wieder antwortet
   answers=[RuntimeError('offline'),{'ok':True,'uptime_seconds':100000},{'ok':True,'uptime_seconds':0}]
   def fake_reboot(host,action):
    if action=='reboot':return {'ok':True,'message':'Neustart in 10 Sekunden'}
    a=answers.pop(0) if answers else {'ok':True,'uptime_seconds':999999}
    if isinstance(a,Exception):raise a
    return a
   queued=[];app.SLEEP=lambda s:None;app.maint_ssh=fake_reboot;app.spawn=queued.append
   self.assertEqual(self.call('/api/maintenance','POST',{'action':'reboot','device_ids':[401],'confirm':True},head)[0],'202 Accepted')
   queued.pop(0)();self.assertEqual(len(queued),1)
   run=lambda:next(d for d in self.call('/api/maintenance',headers=head)[2]['devices'] if d['id']==401)['runs']['reboot']
   self.assertEqual(run()['status'],'running');self.assertEqual(run()['result']['phase'],'reboot')
   status,_,r=self.call('/api/maintenance','POST',{'action':'status','device_ids':[401]},head);self.assertEqual(r['started'],[]);self.assertIn('Neustart läuft',r['skipped'][0]['error'])
   status,_,r=self.call('/api/maintenance','POST',{'action':'reboot','device_ids':[401],'confirm':True},head);self.assertEqual(r['started'],[])
   queued.pop(0)()
   self.assertEqual(answers,[]);self.assertEqual(run()['status'],'ok');self.assertEqual(run()['result']['message'],'Neustart abgeschlossen')
   self.assertEqual(self.call('/api/maintenance','POST',{'action':'status','device_ids':[401]},head)[0],'202 Accepted');queued.pop(0)()
   # Client kommt nicht wieder: Auftrag endet nach der Wartezeit mit Fehler und gibt das Geraet frei
   app.REBOOT_WAIT={'first':0,'every':0,'max':0}
   self.call('/api/maintenance','POST',{'action':'reboot','device_ids':[401],'confirm':True},head);queued.pop(0)();queued.pop(0)()
   self.assertEqual(run()['status'],'error');self.assertIn('nicht wieder erreichbar',run()['result']['error'])
   self.assertEqual(self.call('/api/maintenance','POST',{'action':'status','device_ids':[401]},head)[0],'202 Accepted')
   # Neustart des Dienstes markiert laufende Auftraege als unterbrochen
   app.init_db();self.assertEqual(app.con().execute("SELECT status FROM maintenance_runs WHERE id=?",('f'*32,)).fetchone()[0],'interrupted')
  finally: app.MAINT_CFG,app.maint_ssh,app.spawn,app.SLEEP,app.REBOOT_WAIT=old_cfg,old_ssh,old_spawn,old_sleep,old_wait
 def test_maint_ssh_builds_restricted_command(self):
  key=Path(app.DATA)/'maint_key';known=Path(app.DATA)/'maint_known';key.write_text('k');known.write_text('h')
  cfg=Path(app.DATA)/'maint2.json';cfg.write_text(json.dumps({'identity_file':str(key),'known_hosts':str(known)}));seen=[];old_cfg,old_run=app.MAINT_CFG,app.subprocess.run
  class R:returncode=0;stdout=b'noise\n{"ok": true, "count": 0}\n';stderr=b''
  try:
   app.MAINT_CFG=cfg;app.subprocess.run=lambda args,**kw:(seen.append((args,kw)),R())[1]
   self.assertEqual(app.maint_ssh('pc1.local','check'),{'ok':True,'count':0})
   args,kw=seen[0];self.assertEqual(args[-2:],['slmc-maint@pc1.local','check']);self.assertIn('-oStrictHostKeyChecking=yes',args);self.assertIn('-oBatchMode=yes',args);self.assertEqual(kw['timeout'],700)
   for bad in ('rm -rf /','status;id','','STATUS'):self.assertRaises(ValueError,app.maint_ssh,'pc1.local',bad)
   R.stdout=b'kein json';self.assertRaises(RuntimeError,app.maint_ssh,'pc1.local','status')
  finally: app.MAINT_CFG,app.subprocess.run=old_cfg,old_run
 def test_own_password_change_and_audit_view(self):
  head=self.admin_session()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,?,?)",('lehrer-pw',app.password_hash('AltesLehrerPasswort1'),'lehrkraft',app.now()))
  login=lambda pw:self.call('/api/login','POST',{'username':'lehrer-pw','password':pw})
  _,h1,l1=login('AltesLehrerPasswort1');t1={'Cookie':h1['Set-Cookie'],'X-CSRF-Token':l1['csrf']}
  _,h2,l2=login('AltesLehrerPasswort1');t2={'Cookie':h2['Set-Cookie'],'X-CSRF-Token':l2['csrf']}
  url='/api/me/password'
  self.assertEqual(self.call(url,'POST',{'current_password':'x','new_password':'NeuesLehrerPasswort2'})[0],'403 Forbidden')
  self.assertEqual(self.call(url,'POST',{'current_password':'AltesLehrerPasswort1','new_password':'NeuesLehrerPasswort2'},{'Cookie':t1['Cookie']})[0],'403 Forbidden')
  self.assertEqual(self.call(url,'POST',{'current_password':'falsch','new_password':'NeuesLehrerPasswort2'},t1)[0],'403 Forbidden')
  self.assertEqual(self.call(url,'POST',{'current_password':'AltesLehrerPasswort1','new_password':'kurz'},t1)[0],'400 Bad Request')
  self.assertEqual(self.call(url,'POST',{'current_password':'AltesLehrerPasswort1','new_password':'AltesLehrerPasswort1'},t1)[0],'400 Bad Request')
  self.assertEqual(self.call(url,'POST',{'current_password':1,'new_password':'NeuesLehrerPasswort2'},t1)[0],'400 Bad Request')
  status,h3,r3=self.call(url,'POST',{'current_password':'AltesLehrerPasswort1','new_password':'NeuesLehrerPasswort2'},t1);self.assertEqual(status,'200 OK');self.assertIn('HttpOnly',h3['Set-Cookie']);self.assertNotEqual(r3['csrf'],l1['csrf'])
  self.assertEqual(self.call('/api/inventory',headers=t1)[0],'403 Forbidden');self.assertEqual(self.call('/api/inventory',headers=t2)[0],'403 Forbidden')
  t3={'Cookie':h3['Set-Cookie'],'X-CSRF-Token':r3['csrf']};self.assertEqual(self.call('/api/inventory',headers=t3)[0],'200 OK')
  self.assertEqual(login('AltesLehrerPasswort1')[0],'401 Unauthorized');self.assertEqual(login('NeuesLehrerPasswort2')[0],'200 OK')
  self.assertEqual(self.call('/api/audit',headers=t3)[0],'403 Forbidden')
  status,_,payload=self.call('/api/audit?limit=5&action=eigenes_passwort',headers=head)
  self.assertEqual(status,'200 OK');self.assertTrue(payload['entries']);self.assertTrue(all('eigenes_passwort' in x['action'] for x in payload['entries']));self.assertLessEqual(len(payload['entries']),5);self.assertNotIn('result',payload['entries'][0]);self.assertNotIn('targets',payload['entries'][0]);self.assertEqual(payload['entries'][0]['target_count'],1)
  self.assertNotIn('NeuesLehrerPasswort2',json.dumps(payload))
  self.assertEqual(self.call('/api/audit?action=%25_',headers=head)[2]['entries'],[])
  self.assertEqual(self.call('/api/audit?limit=abc',headers=head)[0],'400 Bad Request')
 def test_new_veyon_actions_wake_and_user_lookup(self):
  head=self.admin_session()
  with app.con() as c:
   c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled,mac) VALUES(501,'Wk-1','wk1.local',1,'aa:bb:cc:dd:ee:01'),(502,'Wk-2','wk2.local',1,NULL),(503,'Wk-aus','wk3.local',0,'aa:bb:cc:dd:ee:03')")
  self.assertEqual(self.call('/api/devices','POST',{'name':'X','host':'x1.local','mac':'kaputt'},head)[0],'400 Bad Request')
  self.assertEqual(self.call('/api/devices','POST',{'name':'Mac-Neu','host':'mac-neu.local','mac':'AA-BB-CC-DD-EE-09'},head)[0],'201 Created')
  with app.con() as c:self.assertEqual(c.execute("SELECT mac FROM devices WHERE host='mac-neu.local'").fetchone()[0],'aa:bb:cc:dd:ee:09');nid=c.execute("SELECT id FROM devices WHERE host='mac-neu.local'").fetchone()[0]
  self.assertEqual(self.call(f'/api/devices/{nid}','PUT',{'name':'Mac-Neu','host':'mac-neu.local','enabled':True},head)[0],'200 OK')
  with app.con() as c:self.assertEqual(c.execute("SELECT mac FROM devices WHERE id=?",(nid,)).fetchone()[0],'aa:bb:cc:dd:ee:09')
  self.assertEqual(self.call(f'/api/devices/{nid}','PUT',{'name':'Mac-Neu','host':'mac-neu.local','mac':''},head)[0],'200 OK')
  with app.con() as c:self.assertIsNone(c.execute("SELECT mac FROM devices WHERE id=?",(nid,)).fetchone()[0])
  sent=[];old_wol,old_veyon,old_class=app.wake_on_lan,app.veyon,app.Veyon
  try:
   app.wake_on_lan=lambda mac:sent.append(mac)
   status,_,payload=self.call('/api/wake','POST',{'device_ids':[501,502,503]},head)
   self.assertEqual(status,'200 OK');self.assertEqual(sent,['aa:bb:cc:dd:ee:01']);res={x['id']:x for x in payload['results']};self.assertTrue(res[501]['ok']);self.assertFalse(res[502]['ok']);self.assertNotIn(503,res)
   self.assertEqual(self.call('/api/wake','POST',{'device_ids':[501]},{'Cookie':head['Cookie']})[0],'403 Forbidden')
   self.assertEqual(self.call('/api/wake','POST',{'device_ids':[]},head)[0],'400 Bad Request')
   calls=[]
   app.veyon=lambda host,name=None,payload=None,screen=False:calls.append((host,name))
   self.assertEqual(self.call('/api/action','POST',{'action':'abmelden','device_ids':[501]},head)[0],'400 Bad Request');self.assertEqual(calls,[])
   self.assertEqual(self.call('/api/action','POST',{'action':'sperren','device_ids':'x'},head)[0],'400 Bad Request')
   for act in ('eingaben_sperren','eingaben_entsperren','abmelden'):self.assertEqual(self.call('/api/action','POST',{'action':act,'device_ids':[501],'confirm':True},head)[2]['results'][0]['ok'],True)
   self.assertEqual([c[1] for c in calls],['eingaben_sperren','eingaben_entsperren','abmelden'])
   self.assertEqual(app.FEATURES['eingaben_sperren'][0],app.FEATURES['eingaben_entsperren'][0]);self.assertNotEqual(app.FEATURES['abmelden'][0],app.FEATURES['sperren'][0])
   with app.con() as c:
    c.execute("INSERT OR REPLACE INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities,report) VALUES(501,'fp501',1,?,'0.7.0','[]',?)",(int(time.time()),json.dumps({'user':'schueler1','graphical':True})))
   def veyon_must_not_run(*a,**k):raise AssertionError('Veyon darf für die Benutzeranzeige nicht angesprochen werden')
   app.Veyon=veyon_must_not_run
   status,_,payload=self.call('/api/devices/users','POST',{'device_ids':[501,502,503]},head)
   res={x['id']:x for x in payload['results']};self.assertEqual(status,'200 OK');self.assertEqual((res[501]['state'],res[501]['login']),('user','schueler1'));self.assertFalse(res[502]['ok']);self.assertEqual(res[502]['state'],'unregistered');self.assertNotIn(503,res)
   self.assertEqual(self.call('/api/devices/users','POST',{'device_ids':[501]},{'Cookie':head['Cookie']})[0],'403 Forbidden')
   audit=self.call('/api/audit?action=benutzer_abfrage',headers=head)[2]['entries'][0];self.assertEqual(audit['summary'],{'devices':2,'errors':1});self.assertNotIn('schueler1',json.dumps(audit))
   self.assertEqual(self.call('/api/devices/users','POST',{'device_ids':list(range(1,52))},head)[0],'400 Bad Request')
   with app.con() as c:c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,?,?)",('lehrer-mac',app.password_hash('LehrerPasswort123'),'lehrkraft',app.now()))
   _,th,tl=self.call('/api/login','POST',{'username':'lehrer-mac','password':'LehrerPasswort123'})
   self.assertNotIn('mac',self.call('/api/inventory',headers={'Cookie':th['Set-Cookie']})[2]['devices'][0]);self.assertIn('mac',self.call('/api/inventory',headers={'Cookie':head['Cookie']})[2]['devices'][0])
  finally:app.wake_on_lan,app.veyon,app.Veyon=old_wol,old_veyon,old_class
 def test_magic_packet(self):
  class S:
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def setsockopt(self,*a):pass
   def settimeout(self,t):pass
   def sendto(self,data,addr):packets.append((data,addr))
  packets=[];old=app.socket.socket
  try:
   app.socket.socket=lambda *a:S();app.wake_on_lan('aa:bb:cc:dd:ee:01')
  finally:app.socket.socket=old
  old_cfg=app.config
  try:
   app.config=lambda:{'wol_broadcast':'kein-ip','wol_port':9};self.assertRaises(RuntimeError,app.wake_on_lan,'aa:bb:cc:dd:ee:01')
   app.config=lambda:{'wol_broadcast':'10.1.1.255','wol_port':70000};self.assertRaises(RuntimeError,app.wake_on_lan,'aa:bb:cc:dd:ee:01')
  finally:app.config=old_cfg
  data,addr=packets[0];self.assertEqual(len(data),102);self.assertEqual(data[:6],b'\xff'*6);self.assertEqual(data[6:12],bytes.fromhex('aabbccddee01'));self.assertEqual(addr,('255.255.255.255',9))
 def fake_veyon(self,log,fail):
  class Fake:
   linger=5
   def __init__(self,host):self.host=host
   def login(self):
    if fail.get((self.host,'login')):raise app.VeyonError('Veyon nicht erreichbar')
    log.append(('login',self.host))
   def close(self):log.append(('close',self.host,self.linger))
   def request(self,method,path,body=None,binary=False):
    log.append(('get',self.host,path))
    status=fail.get((self.host,'get'))
    if status:
     if status==401:del fail[(self.host,'get')]
     raise app.VeyonError(f'Veyon HTTP {status}',status)
    return b'\x89PNG\r\n\x1a\nbild'
  return Fake
 def test_read_sessions_are_reused_and_recovered(self):
  log=[];fail={};old=app.Veyon,app.config,app.connection_limits;cfg={}
  try:
   app.Veyon=self.fake_veyon(log,fail);app.config=lambda:dict(cfg)
   count=lambda kind,host:sum(1 for x in log if x[0]==kind and x[1]==host)
   read=lambda host:app.veyon_read(host,'framebuffer',True)
   read('a');read('a');self.assertEqual((count('login','a'),count('get','a'),count('close','a')),(1,2,0))
   # 401 auf einer wiederverwendeten Verbindung: einmal neu anmelden und wiederholen
   fail[('a','get')]=401;read('a');self.assertEqual((count('login','a'),count('get','a'),count('close','a')),(2,4,1))
   # 503 (noch kein Bild) behält die Verbindung
   fail[('a','get')]=503;self.assertRaises(RuntimeError,read,'a');del fail[('a','get')];read('a');self.assertEqual(count('login','a'),2)
   # sonstige Fehler verwerfen die Verbindung, fehlgeschlagene Anmeldung belegt keinen Platz
   fail[('a','get')]=500;self.assertRaises(RuntimeError,read,'a');self.assertNotIn('a',app.SESSIONS.entries);del fail[('a','get')]
   fail[('b','login')]=True;self.assertRaises(RuntimeError,read,'b');self.assertNotIn('b',app.SESSIONS.entries);del fail[('b','login')]
   # nach Leerlauf neu anmelden (Veyon hat die alte Verbindung dann bald verworfen)
   read('a');app.SESSIONS.entries['a'].used-=app.SessionPool.IDLE+1;before=count('login','a');read('a');self.assertEqual(count('login','a'),before+1)
   # Platz für nur eine Lese-Verbindung: aktive bleibt, weiteres Gerät einmalig; lange ungenutzte wird verdrängt
   app.SESSIONS.clear();log.clear();app.connection_limits=lambda:(1,1,1)
   read('a');read('c');self.assertEqual(list(app.SESSIONS.entries),['a']);self.assertEqual(log[-1],('close','c',0))
   app.SESSIONS.entries['a'].used-=app.SessionPool.PROTECT+1;read('c');self.assertEqual(list(app.SESSIONS.entries),['c']);self.assertIn(('close','a',0),log)
   # abschaltbar: altes Verhalten mit Abbau nach jedem Abruf und 5 s Wartezeit
   app.SESSIONS.clear();log.clear();cfg.clear();cfg['session_reuse']=False
   read('a');read('a');self.assertEqual(log.count(('close','a',5)),2);self.assertEqual(app.SESSIONS.entries,{})
  finally:app.SESSIONS.clear();app.Veyon,app.config,app.connection_limits=old
 def test_connection_limits(self):
  old=app.config
  try:
   for value,expected in ((None,(10,18,2)),(96,(30,54,6)),('kaputt',(10,18,2)),(1,(2,4,1))):
    app.config=lambda:{} if value is None else {'webapi_connection_limit':value};self.assertEqual(app.connection_limits(),expected,value)
  finally:app.config=old
  limiter=app.Limiter()
  with limiter.slot(1):
   with self.assertRaises(RuntimeError):
    with limiter.slot(1,timeout=0.05):pass
  with limiter.slot(1,timeout=0.05):pass
 def test_screen_endpoint_and_optional_preview_width(self):
  head=self.admin_session()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(601,'Bild-1','bild1.local',1)")
  log=[];old=app.Veyon,app.config;cfg={}
  try:
   app.Veyon=self.fake_veyon(log,{});app.config=lambda:dict(cfg)
   status,h,_=self.call('/api/devices/601/screen?t=1&size=preview',headers=head);self.assertEqual((status,h['Content-Type']),('200 OK','image/png'))
   self.assertEqual(log[-1],('get','bild1.local','framebuffer'))
   cfg['preview_width']=640
   self.call('/api/devices/601/screen?size=preview',headers=head);self.assertEqual(log[-1][2],'framebuffer?format=jpeg&quality=70&width=640')
   self.call('/api/devices/601/screen?t=2',headers=head);self.assertEqual(log[-1][2],'framebuffer')
   self.assertEqual(self.call('/api/devices/601/screen')[0],'403 Forbidden')
  finally:app.SESSIONS.clear();app.Veyon,app.config=old
 def test_screenshot_archive_names_contain_capture_time(self):
  head=self.admin_session()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(611,'Raum 1/PC','shot1.local',1),(612,'Weg','shot2.local',1)")
  old=app.Veyon
  try:
   app.Veyon=self.fake_veyon([],{('shot2.local','login'):True})
   status,_,data=self.call('/api/screenshots','POST',{'device_ids':[611,612]},head);self.assertEqual(status,'200 OK')
   with zipfile.ZipFile(io.BytesIO(data)) as z:
    shot=[n for n in z.namelist() if n!='Ergebnis.json'];self.assertEqual(len(shot),1)
    self.assertRegex(shot[0],r'^611-Raum_1_PC-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d[+-]\d{4}\.png$')
    info=json.loads(z.read('Ergebnis.json'));self.assertIn(shot[0],info['captured']);self.assertEqual([e['id'] for e in info['errors']],[612])
  finally:app.SESSIONS.clear();app.Veyon=old
 def test_actions_run_in_parallel(self):
  head=self.admin_session()
  with app.con() as c:
   for i in range(621,629):c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(?,?,?,1)",(i,f'Par-{i}',f'par{i}.local'))
  barrier=threading.Barrier(8,timeout=5);old=app.veyon
  def fake(host,name=None,payload=None,screen=False):
   barrier.wait()
   if host=='par622.local':raise RuntimeError('Veyon nicht erreichbar')
  try:
   app.veyon=fake
   status,_,r=self.call('/api/action','POST',{'action':'sperren','device_ids':list(range(621,629))},head);self.assertEqual(status,'200 OK')
   self.assertEqual([x['id'] for x in r['results']],list(range(621,629)));self.assertEqual([x['id'] for x in r['results'] if not x['ok']],[622])
  finally:app.veyon=old
 def test_exam_start_reserves_devices_while_running(self):
  head=self.admin_session()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(631,'Res-1','res1.local',1)")
  entered,release,out=threading.Event(),threading.Event(),[];old=app.veyon_features
  def fake(host,calls):entered.set();release.wait(5)
  good={'title':'Reserviert','duration_minutes':45,'device_ids':[631],'file_ids':[]}
  try:
   app.veyon_features=fake
   first=threading.Thread(target=lambda:out.append(self.call('/api/exams','POST',good,head)));first.start();self.assertTrue(entered.wait(5))
   self.assertEqual(self.call('/api/exams','POST',good,head)[0],'400 Bad Request')
   release.set();first.join(5);self.assertEqual(out[0][0],'201 Created');self.assertEqual(app.EXAM_STARTING,set())
  finally:release.set();app.veyon_features=old
 def test_server_answers_while_another_request_is_busy(self):
  release=threading.Event();old=app.api
  def slow(env,start):
   if env['PATH_INFO']=='/api/slow':release.wait(5);return app.respond(start,'200 OK',{'slow':True})
   return old(env,start)
  server=None
  try:
   app.api=slow;server=app.make_app_server('127.0.0.1',0);threading.Thread(target=server.serve_forever,daemon=True).start()
   base=f'http://127.0.0.1:{server.server_port}';out=[]
   busy=threading.Thread(target=lambda:out.append(urllib.request.urlopen(base+'/api/slow',timeout=10).read()));busy.start()
   self.assertEqual(json.load(urllib.request.urlopen(base+'/api/health',timeout=2))['status'],'ok')
   release.set();busy.join(5);self.assertEqual(json.loads(out[0]),{'slow':True})
  finally:
   release.set();app.api=old
   if server:server.shutdown();server.server_close()
 def test_full_read_budget_does_not_block_commands(self):
  log=[];old=app.Veyon
  try:
   app.Veyon=self.fake_veyon(log,{})
   extra=app.connection_limits()[2]
   held=[app.READS.slot(extra) for _ in range(extra)]
   for h in held:h.__enter__()
   try:
    with app.COMMANDS.slot(app.connection_limits()[0],timeout=0.05):pass
   finally:
    for h in held:h.__exit__(None,None,None)
  finally:app.Veyon=old
 def test_login_retries_when_veyon_is_at_its_connection_limit(self):
  key=Path(app.DATA)/'veyon-key';key.write_text('k');answers=[429,429,None];old=app.config,app.Veyon.request,app.time.sleep
  def request(v,method,path,body=None,binary=False):
   status=answers.pop(0)
   if status:raise app.VeyonError('voll',status)
   return {'connection-uid':'u1'}
  try:
   app.config=lambda:{'key_file':str(key)};app.Veyon.request=request;app.time.sleep=lambda s:None
   v=app.Veyon('x');v.login();self.assertEqual((v.uid,answers),('u1',[]))
   answers[:]=[401,None];self.assertRaises(app.VeyonError,app.Veyon('x').login);self.assertEqual(answers,[None])
  finally:app.config,app.Veyon.request,app.time.sleep=old
 def test_admin_reset_or_delete_cannot_be_overtaken_by_login(self):
  head=self.admin_session();original=app.password_ok
  for method,data in (('PUT',{'role':'lehrkraft','password':'ZurueckGesetzt123'}),('DELETE',None)):
   name=f'race-{method.lower()}'
   with app.con() as c:c.execute("INSERT INTO users(username,password,role,created_at) VALUES(?,?,?,?)",(name,app.password_hash('AltesPasswort1234'),'lehrkraft',app.now()))
   uid=app.con().execute('SELECT id FROM users WHERE username=?',(name,)).fetchone()[0]
   checking,go,login,admin=threading.Event(),threading.Event(),[],[]
   def slow(pw,stored):
    checking.set();go.wait(5);return original(pw,stored)
   try:
    app.password_ok=slow
    a=threading.Thread(target=lambda:login.append(self.call('/api/login','POST',{'username':name,'password':'AltesPasswort1234'})));a.start();self.assertTrue(checking.wait(5))
    b=threading.Thread(target=lambda:admin.append(self.call(f'/api/users/{uid}',method,data,head)));b.start()
    b.join(0.3);self.assertTrue(b.is_alive(),'Verwaltung muss auf die laufende Anmeldung warten')
    go.set();a.join(5);b.join(5)
   finally:go.set();app.password_ok=original
   self.assertEqual(admin[0][0],'200 OK')
   self.assertEqual(app.con().execute('SELECT COUNT(*) FROM sessions WHERE user_id=?',(uid,)).fetchone()[0],0)
 def test_exam_can_only_be_ended_once_at_a_time(self):
  head=self.admin_session()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(641,'End-1','end1.local',1)")
  entered,release,out=threading.Event(),threading.Event(),[];old=app.veyon_features
  try:
   app.veyon_features=lambda host,calls:None
   exam=self.call('/api/exams','POST',{'title':'Ende','duration_minutes':45,'device_ids':[641],'file_ids':[]},head)[2]['exam']['id']
   def fake(host,calls):entered.set();release.wait(5)
   app.veyon_features=fake;url=f'/api/exams/{exam}/end'
   first=threading.Thread(target=lambda:out.append(self.call(url,'POST',{},head)));first.start();self.assertTrue(entered.wait(5))
   self.assertEqual(self.call(url,'POST',{},head)[0],'400 Bad Request')
   release.set();first.join(5);self.assertEqual(out[0][0],'200 OK');self.assertFalse(app.exams_close.open_exists(app.con()))
  finally:release.set();app.veyon_features=old
 def test_offer_is_checked_per_view_mode(self):
  video='m=video 9 UDP/TLS/RTP/SAVPF 96\r\na=mid:0\r\n';data='m=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\na=mid:1\r\n'
  head='v=0\r\na=group:BUNDLE 0 1\r\n'
  self.assertTrue(app.valid_offer(head+video+data,'steuern'))
  for mode in ('ansehen','vorschau'):
   self.assertTrue(app.valid_offer(head+video,mode));self.assertFalse(app.valid_offer(head+video+data,mode))
  for bad in (None,'',head+video,head+data+video,head+video+data+video,head+video+video,
              'v=0\r\n'+video+data,'v=0\r\na=group:BUNDLE 0\r\n'+video+data,head+'a=group:BUNDLE 0 1\r\n'+video+data,
              'v=0\r\n'+video+data+'a=group:BUNDLE 0 1\r\n',head+video+data.replace('a=mid:1\r\n',''),head+video+data.replace('mid:1','mid:0'),
              head+video+data.replace('m=application 9','m=application 0'),head+video+data.replace('UDP/DTLS/SCTP','TCP/DTLS/SCTP'),
              head+video+data.replace('webrtc-datachannel','5000'),head+video+data+'x'*app.agent_server.MAX_SDP):
   self.assertFalse(app.valid_offer(bad,'steuern'),repr(bad)[:200])

 def test_failed_logins_are_throttled_per_name_and_reset_on_success(self):
  app.LOGIN_THROTTLE=app.Throttle()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,?,?)",('lehrer-sperre',app.password_hash('GuteslehrerPasswort1'),'lehrkraft',app.now()))
  bad=lambda:self.call('/api/login','POST',{'username':'lehrer-sperre','password':'falsch'})
  for _ in range(app.Throttle.LIMIT-1):self.assertEqual(bad()[0],'401 Unauthorized')
  self.assertEqual(self.call('/api/login','POST',{'username':'lehrer-sperre','password':'GuteslehrerPasswort1'})[0],'200 OK')
  for _ in range(app.Throttle.LIMIT):status,headers,payload=bad()
  self.assertEqual(status,'401 Unauthorized')
  status,headers,payload=self.call('/api/login','POST',{'username':'lehrer-sperre','password':'GuteslehrerPasswort1'})
  self.assertEqual(status,'429 Too Many Requests');self.assertIn('Retry-After',headers);self.assertNotIn('Set-Cookie',headers)
  self.assertEqual(self.call('/api/login','POST',{'username':'admin','password':'SicheresTestpasswort!'})[0],'200 OK')
  app.LOGIN_THROTTLE.locked['login:lehrer-sperre']=time.monotonic()-1
  self.assertEqual(self.call('/api/login','POST',{'username':'lehrer-sperre','password':'GuteslehrerPasswort1'})[0],'200 OK')
  for name in ('unbekannt%d'%i for i in range(app.Throttle.KEYS+50)):app.LOGIN_THROTTLE.failure('login:'+name)
  self.assertLessEqual(len(app.LOGIN_THROTTLE.ufails),app.Throttle.KEYS)
  # Erfundene Namen verdrängen den Zähler eines echten Kontos nicht.
  app.LOGIN_THROTTLE=app.Throttle()
  for _ in range(app.Throttle.LIMIT-1):bad()
  for name in ('flut%d'%i for i in range(app.Throttle.KEYS+50)):app.LOGIN_THROTTLE.failure('login:'+name)
  self.assertEqual(bad()[0],'401 Unauthorized');self.assertEqual(bad()[0],'429 Too Many Requests')
  for i in range(app.Throttle.KEYS+50):app.LOGIN_THROTTLE.failure('login:gesperrt%d'%i);app.LOGIN_THROTTLE.failure('login:gesperrt%d'%i)
  # Gleichzeitige Anfragen unterlaufen eine bestehende Sperre nicht.
  app.LOGIN_THROTTLE=app.Throttle()
  for _ in range(app.Throttle.LIMIT):bad()
  out=[]
  threads=[threading.Thread(target=lambda:out.append(self.call('/api/login','POST',{'username':'lehrer-sperre','password':'GuteslehrerPasswort1'})[0])) for _ in range(8)]
  [x.start() for x in threads];[x.join() for x in threads]
  self.assertEqual(set(out),{'429 Too Many Requests'})
  app.LOGIN_THROTTLE=app.Throttle()
 def test_wrong_current_password_is_throttled(self):
  app.LOGIN_THROTTLE=app.Throttle()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,?,?)",('lehrer-pw2',app.password_hash('PasswortLehrerEins1'),'lehrkraft',app.now()))
  _,h,l=self.call('/api/login','POST',{'username':'lehrer-pw2','password':'PasswortLehrerEins1'});head={'Cookie':h['Set-Cookie'],'X-CSRF-Token':l['csrf']}
  for _ in range(app.Throttle.LIMIT):self.call('/api/me/password','POST',{'current_password':'x','new_password':'NeuesLehrerPasswort2'},head)
  status,headers,_=self.call('/api/me/password','POST',{'current_password':'PasswortLehrerEins1','new_password':'NeuesLehrerPasswort2'},head)
  self.assertEqual(status,'429 Too Many Requests');app.LOGIN_THROTTLE=app.Throttle()
 def test_expired_session_and_stale_csrf_are_refused(self):
  head=self.admin_session();self.assertEqual(self.call('/api/me',headers=head)[2]['user']['username'],'admin')
  self.assertEqual(self.call('/api/me/password','POST',{'current_password':'x','new_password':'y'},{'Cookie':head['Cookie'],'X-CSRF-Token':'veraltet'})[0],'403 Forbidden')
  with app.con() as c:c.execute("UPDATE sessions SET expires_at=?",(int(time.time())-1,))
  self.assertIsNone(self.call('/api/me',headers=head)[2]['user'])
  self.assertEqual(self.call('/api/devices/status',headers=head)[0],'403 Forbidden')

if __name__=='__main__': unittest.main()
