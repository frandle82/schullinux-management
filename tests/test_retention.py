#!/usr/bin/env python3
"""Aufbewahrung (0.16.0) und Prüfungsabschluss mit Manifest."""
import hashlib, io, json, os, shlex, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
TMP=tempfile.TemporaryDirectory(); os.environ.setdefault('SCHULLINUX_DATA_DIR',TMP.name); os.environ.setdefault('SCHULLINUX_DB',str(Path(TMP.name)/'db.sqlite')); os.environ.setdefault('SCHULLINUX_INITIAL_PASSWORD','SicheresTestpasswort!')
import app
DAY=86400
def hexid(n):return f'{n:032x}'
def sha(b):return hashlib.sha256(b).hexdigest()
class Base(unittest.TestCase):
 @classmethod
 def setUpClass(cls):app.init_db()
 def setUp(self):
  self.dir=tempfile.TemporaryDirectory();self.addCleanup(self.dir.cleanup)
  p=patch.object(app,'DATA',Path(self.dir.name));p.start();self.addCleanup(p.stop)
  (app.DATA/'uploads').mkdir();(app.DATA/'collections').mkdir()
  with app.con() as c:
   for k in app.RETENTION_KEYS:c.execute("DELETE FROM settings WHERE key=?",('retention_'+k,))
   c.execute("DELETE FROM archive_meta");c.execute("DELETE FROM transfers WHERE kind='collect'");c.execute("DELETE FROM exams");c.execute("DELETE FROM settings WHERE key LIKE 'retention_last%'")
  app.SESSIONS.clear()
 def finish(self,accepted):
  """Die Übertragung läuft jetzt in der Warteschlange (202): warten, bis sie fertig ist, und das Ergebnis wie früher zusammenstellen."""
  import transfers
  self.assertTrue(transfers.wait_idle(20))
  with app.con() as c:
   job=dict(c.execute("SELECT * FROM transfer_jobs WHERE id=?",(accepted['id'],)).fetchone());row=c.execute("SELECT details FROM transfers WHERE id=?",(job['archive_id'],)).fetchone()
  return {**accepted,'state':job['state'],'error_code':job['error_code'],'id':job['archive_id'] or accepted['id'],'job':accepted['id'],
          'download':f"/api/files/collections/{job['archive_id']}.zip" if job['archive_id'] else None,'results':json.loads(row[0]) if row else []}
 def call(self,path,method='GET',data=None,headers={}):
  raw=json.dumps(data or {}).encode();result=[];path,_,query=path.partition('?')
  env={'REQUEST_METHOD':method,'PATH_INFO':path,'QUERY_STRING':query,'CONTENT_LENGTH':str(len(raw)),'wsgi.input':io.BytesIO(raw),'HTTP_COOKIE':headers.get('Cookie',''),'HTTP_X_CSRF_TOKEN':headers.get('X-CSRF-Token','')}
  r=app.application(env,lambda s,h:result.extend([s,h]));out=b''.join(r)
  if hasattr(r,'close'):r.close()
  try:payload=json.loads(out)
  except ValueError:payload=out
  return result[0],dict(result[1]),payload
 def login(self,user='admin',password='SicheresTestpasswort!'):
  s,h,l=self.call('/api/login','POST',{'username':user,'password':password});self.assertEqual(s,'200 OK')
  return {'Cookie':h['Set-Cookie'],'X-CSRF-Token':l['csrf']}
 def teacher(self,name='lehrer-ret'):
  with app.con() as c:c.execute("INSERT OR IGNORE INTO users(username,password,role,created_at) VALUES(?,?,'lehrkraft',?)",(name,app.password_hash('LehrerPasswort123!'),app.now()))
  return self.login(name,'LehrerPasswort123!')
 def age(self,path,days):
  t=time.time()-days*DAY;os.utime(path,(t,t),follow_symlinks=False)
 def upload(self,n,days,name='a.pdf'):
  p=app.DATA/'uploads'/f'{hexid(n)}-{name}';p.write_bytes(b'x'*10);self.age(p,days);return p
 def archive(self,n,days,exam=None,owner='admin',status='vollstaendig',downloaded=False,confirmed=False):
  p=app.DATA/'collections'/f'{hexid(n)}.zip';p.write_bytes(b'PK');self.age(p,days)
  with app.con() as c:
   c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)",(hexid(n),app.now(),owner,'collect','abgaben.zip','completed','[]'))
   c.execute("INSERT OR REPLACE INTO archive_meta VALUES(?,?,?,?,?)",(hexid(n),exam,status,int(time.time()-days*DAY),int(time.time()) if downloaded else None))
   if confirmed:c.execute("INSERT INTO archive_confirm(archive_id,exam_id,confirmed_by,confirmed_at) VALUES(?,?,?,?)",(hexid(n),exam,'admin',int(time.time())))
  return p
 def exam(self,eid,status='ended',collection=None,files=()):
  res={'start':{'files':list(files)}}
  if collection:res['end']={'collection':{'id':collection}}
  with app.con() as c:c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES(?,?,?,?,?,?,?,?)",(eid,'Klausur','admin',status,1,2,'[]',json.dumps(res)))
class RetentionTest(Base):
 def test_defaults_without_configuration(self):
  with app.con() as c:self.assertEqual(app.retention_config(c),{'uploads_days':30,'collections_days':30,'exams_days':90})
 def test_default_periods_delete_by_category(self):
  keep_u,old_u=self.upload(1,29),self.upload(2,31)
  keep_c,old_c=self.archive(3,29),self.archive(4,31)
  self.exam(hexid(90),collection=hexid(5));exam_keep=self.archive(5,89,exam=hexid(90),confirmed=True);exam_old=self.archive(6,91,exam=hexid(90),confirmed=True)  # 0.17.0: Löschen nur nach Bestätigung
  r=app.retention_run()
  self.assertEqual(r['deleted'],{'uploads':1,'collections':1,'exams':1})
  self.assertEqual([p.exists() for p in (keep_u,old_u,keep_c,old_c,exam_keep,exam_old)],[True,False,True,False,True,False])
 def test_configuration_changes_periods(self):
  p=self.upload(1,10)
  with app.con() as c:app.retention_save(c,{'uploads_days':5},'t')
  self.assertEqual(app.retention_run()['deleted']['uploads'],1);self.assertFalse(p.exists())
 def test_validation(self):
  for bad in ({},{'uploads_days':0},{'uploads_days':3651},{'uploads_days':'30'},{'uploads_days':True},{'uploads_days':1.5},{'x_days':3},[1],None):
   with self.assertRaises(ValueError,msg=bad):app.retention_validate(bad)
  self.assertEqual(app.retention_validate({'exams_days':1,'uploads_days':3650}),{'exams_days':1,'uploads_days':3650})
 def test_corrupt_stored_value_falls_back_to_default(self):
  with app.con() as c:c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('retention_uploads_days','abc'),('retention_exams_days','0')");cfg=app.retention_config(c)
  self.assertEqual((cfg['uploads_days'],cfg['exams_days']),(30,90))
 def test_unsecured_exam_archive_is_kept_and_reported(self):
  self.exam(hexid(90),collection=hexid(7));p=self.archive(7,200,exam=hexid(90),status='teilweise')
  r=app.retention_run();self.assertTrue(p.exists());self.assertEqual(r['deleted']['exams'],0)
  self.assertEqual(r['unsecured_overdue'][0]['message'],'nicht bestätigt oder unvollständig gesichert, Ablauf überschritten');self.assertEqual(r['unsecured_overdue'][0]['id'],hexid(7))
  mine=app.con().execute("SELECT * FROM audit WHERE action='aufbewahrung_ungesichert'").fetchall();self.assertTrue(mine)
 def test_legacy_exam_archive_without_meta_is_linked_through_exam_results(self):
  self.exam(hexid(91),collection=hexid(8));p=app.DATA/'collections'/f'{hexid(8)}.zip';p.write_bytes(b'PK');self.age(p,100)
  with app.con() as c:c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)",(hexid(8),app.now(),'admin','collect','abgaben.zip','completed','[]'))
  app.retention_run();self.assertTrue(p.exists(),'ungesichert, obwohl älter als 90 Tage')
 def test_download_marks_archive_secured_then_it_can_expire(self):
  self.exam(hexid(92),collection=hexid(9));p=self.archive(9,100,exam=hexid(92));head=self.login()
  self.assertEqual(self.call(f'/api/files/collections/{hexid(9)}.zip',headers=head)[0],'200 OK')
  self.assertIsNotNone(app.con().execute("SELECT downloaded_at FROM archive_meta WHERE id=?",(hexid(9),)).fetchone()[0])
  app.retention_run();self.assertTrue(p.exists(),'Anpassung 0.17.0: ein Download ist keine Bestätigung')
  with app.con() as c:app.exams_close.confirm(c,{'username':'admin'},hexid(92))
  app.retention_run();self.assertFalse(p.exists())
 def test_partial_range_download_does_not_secure_but_final_range_does(self):
  p=self.archive(10,1);p.write_bytes(b'0123456789');head=self.login()
  def get(rng):
   out=[];env={'REQUEST_METHOD':'GET','PATH_INFO':f'/api/files/collections/{hexid(10)}.zip','QUERY_STRING':'','CONTENT_LENGTH':'0','wsgi.input':io.BytesIO(b''),'HTTP_COOKIE':head['Cookie'],'HTTP_RANGE':rng}
   r=app.application(env,lambda s,h:out.append(s));b=b''.join(r);getattr(r,'close',lambda:0)();return out[0],b
  mark=lambda:app.con().execute("SELECT downloaded_at FROM archive_meta WHERE id=?",(hexid(10),)).fetchone()[0]
  self.assertEqual(get('bytes=0-4')[0],'206 Partial Content');self.assertIsNone(mark())
  self.assertEqual(get('bytes=-1')[1],b'9');self.assertIsNone(mark(),'letztes Byte allein sichert nichts')
  self.assertEqual(get('bytes=5-')[1],b'56789');self.assertIsNone(mark(),'Rest ab N>0 sichert nichts')
  self.assertEqual(get('bytes=0-')[0],'206 Partial Content');self.assertIsNotNone(mark())
 def test_running_exam_files_and_archives_are_protected(self):
  self.exam(hexid(93),status='running',collection=hexid(11),files=['Aufgaben.pdf'])
  up=self.upload(12,400,'Aufgaben.pdf');other=self.upload(13,400,'alt.pdf');arch=self.archive(11,400,exam=hexid(93),downloaded=True)
  r=app.retention_run();self.assertEqual(r['protected'],2);self.assertTrue(up.exists() and arch.exists());self.assertFalse(other.exists())
 def test_active_transfer_or_ending_exam_defers_everything(self):
  p=self.upload(14,400)
  app.transfers._USED['normal']+=1
  try:self.assertTrue(app.retention_run()['deferred'])
  finally:app.transfers._USED['normal']-=1
  with app.con() as c:c.execute("INSERT INTO exam_closures(id,exam_id,attempt,state,created_at) VALUES('openx','x',1,'collecting',1)")  # Anpassung 0.17.0: offener Abschluss statt EXAM_ENDING
  try:self.assertTrue(app.retention_run()['deferred'])
  finally:
   with app.con() as c:c.execute("DELETE FROM exam_closures WHERE id='openx'")
  self.assertTrue(p.exists())
 def test_dry_run_deletes_nothing_and_writes_no_audit(self):
  p=self.upload(15,400);before=app.con().execute("SELECT COUNT(*) FROM audit WHERE action='aufbewahrung_loeschung'").fetchone()[0]
  r=app.retention_run(dry_run=True);self.assertEqual(r['deleted']['uploads'],1);self.assertTrue(p.exists())
  self.assertEqual(app.con().execute("SELECT COUNT(*) FROM audit WHERE action='aufbewahrung_loeschung'").fetchone()[0],before)
 def test_audit_has_counts_without_filenames(self):
  self.upload(16,400,'Mueller-Klassenarbeit.pdf');app.retention_run(actor='manage.py')
  row=app.con().execute("SELECT * FROM audit WHERE action='aufbewahrung_loeschung' ORDER BY id DESC").fetchone()
  self.assertEqual((row['username'],json.loads(row['result'])['count'],json.loads(row['result'])['category']),('manage.py',1,'uploads'))
  self.assertNotIn('Mueller',row['result']+row['targets'])
 def test_symlinks_and_foreign_files_are_never_followed_or_deleted(self):
  outside=Path(self.dir.name)/'outside';outside.mkdir();secret=outside/'geheim.txt';secret.write_text('x')
  link=app.DATA/'uploads'/f'{hexid(20)}-link.pdf';link.symlink_to(secret);self.age(link,400)
  dirlink=app.DATA/'collections'/hexid(21);dirlink.symlink_to(outside,target_is_directory=True);self.age(dirlink,400)
  zl=app.DATA/'collections'/f'{hexid(22)}.zip';zl.symlink_to(secret)
  foreign=app.DATA/'uploads'/'notiz.txt';foreign.write_text('f');self.age(foreign,400)
  app.retention_run()
  self.assertTrue(secret.exists() and (outside).exists() and foreign.exists())
  self.assertTrue(link.is_symlink() and dirlink.is_symlink() and zl.is_symlink())
 def test_symlinked_root_is_skipped(self):
  other=Path(self.dir.name)/'fremd';other.mkdir();f=other/f'{hexid(23)}-a.pdf';f.write_text('x');self.age(f,400)
  (app.DATA/'uploads').rmdir();(app.DATA/'uploads').symlink_to(other,target_is_directory=True)
  app.retention_run();self.assertTrue(f.exists())
 def test_stale_leftovers_are_removed_but_fresh_ones_stay(self):
  old=app.DATA/'collections'/hexid(24);old.mkdir();(old/'f').write_text('x');self.age(old,3)
  fresh=app.DATA/'collections'/hexid(25);fresh.mkdir()
  part=app.DATA/'collections'/f'{hexid(26)}.zip.part';part.write_text('x');self.age(part,3)
  app.retention_run();self.assertFalse(old.exists() or part.exists());self.assertTrue(fresh.exists())
 def test_expiring_list_scopes_and_links(self):
  self.archive(30,27,owner='lehrer-ret');self.archive(31,27,owner='admin');self.archive(32,10,owner='lehrer-ret');self.upload(33,26);self.upload(34,5)
  t=self.teacher();items=self.call('/api/retention/expiring',headers=t)[2]['items']
  self.assertEqual([x['id'] for x in items],[hexid(30)]);self.assertEqual(items[0]['download'],f'/api/files/collections/{hexid(30)}.zip')
  a=self.call('/api/retention/expiring',headers=self.login())[2]
  self.assertEqual({x['id'] for x in a['items']},{hexid(30),hexid(31),[p for p in os.listdir(app.DATA/'uploads') if p.startswith(hexid(33))][0]})
  self.assertEqual(a['days'],7);self.assertTrue(all(x['expires_at']-a['now']<7*DAY for x in a['items']))
 def test_expiring_marks_unsecured_exam_archives(self):
  self.exam(hexid(94),collection=hexid(35));self.archive(35,85,exam=hexid(94))
  item=self.call('/api/retention/expiring',headers=self.login())[2]['items'][0]
  self.assertEqual((item['category'],item['downloaded'],item['blocked_until_downloaded'],item['exam_title']),('exams',False,True,'Klausur'))
 def test_api_roles_and_csrf(self):
  t=self.teacher();admin=self.login()
  self.assertEqual(self.call('/api/retention',headers=t)[2]['editable'],False)
  self.assertEqual(self.call('/api/retention','PUT',{'uploads_days':7},t)[0],'403 Forbidden')
  self.assertEqual(self.call('/api/retention','PUT',{'uploads_days':7},{'Cookie':admin['Cookie'],'X-CSRF-Token':'falsch'})[0],'403 Forbidden')
  self.assertEqual(self.call('/api/retention','PUT',{'uploads_days':0},admin)[0],'400 Bad Request')
  s,_,v=self.call('/api/retention','PUT',{'uploads_days':7,'exams_days':120},admin);self.assertEqual((s,v),('200 OK',{'uploads_days':7,'collections_days':30,'exams_days':120}))
  g=self.call('/api/retention',headers=admin)[2];self.assertEqual((g['uploads_days'],g['editable'],g['defaults']['exams_days']),(7,True,90))
  self.assertEqual(self.call('/api/retention')[0],'403 Forbidden')
  self.assertTrue(app.con().execute("SELECT 1 FROM audit WHERE action='aufbewahrung_fristen'").fetchone())
 def test_tick_runs_daily_and_first_start_only_initialises(self):
  p=self.upload(40,400);t0=int(time.time())
  self.assertIsNone(app.retention_tick(t0));self.assertTrue(p.exists())
  self.assertIsNone(app.retention_tick(t0+3600))
  self.assertEqual(app.retention_tick(t0+DAY+1)['deleted']['uploads'],1);self.assertIsNone(app.retention_tick(t0+DAY+60))
 def test_parallel_run_is_refused_by_file_lock(self):
  import fcntl
  with open(app.DATA/'.retention.lock','a') as f:
   fcntl.flock(f,fcntl.LOCK_EX);self.assertEqual(app.retention_run()['deferred'],'läuft bereits')
class SpaceTest(Base):
 def test_free_space_reserve(self):
  with patch.object(app.shutil,'disk_usage',lambda p:type('U',(),{'free':400*2**20})()):
   with self.assertRaises(app.NoSpace):app.ensure_free_space(app.DATA)
  with patch.object(app.shutil,'disk_usage',lambda p:type('U',(),{'free':900*2**20})()):
   app.ensure_free_space(app.DATA,200*2**20)
   with self.assertRaises(app.NoSpace):app.ensure_free_space(app.DATA,460*2**20)
 def test_collect_fails_without_leaving_archive_when_disk_is_full(self):
  with patch.object(app.shutil,'disk_usage',lambda p:type('U',(),{'free':1})()):
   with self.assertRaises(app.NoSpace):app._collect_archive({'username':'admin'},[{'id':1,'name':'x','host':'h'}])
  self.assertEqual(list((app.DATA/'collections').iterdir()),[])
 def test_api_returns_507(self):
  head=self.login()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(970,'PC-970','pc970',1)")
  with patch.object(app.shutil,'disk_usage',lambda p:type('U',(),{'free':1})()):
   accepted=self.call('/api/files/collect','POST',{'device_ids':[970]},head);self.assertEqual(accepted[0],'202 Accepted')
   done=self.finish(accepted[2]);self.assertEqual((done['state'],done['error_code']),('failed','reserve'))  # 507-Grund steht am Auftrag
class ManifestTest(Base):
 def setUp(self):
  super().setUp()
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(980,'PC-980','pc980',1)")
  for n,v in (('MANIFEST_WAIT',0),('MANIFEST_MISSING_GRACE',0),('MANIFEST_SLEEP',lambda s:None)):
   p=patch.object(app,n,v);p.start();self.addCleanup(p.stop)
  self.files={'a.txt':b'alpha','b.txt':b'beta'};self.since=int(time.time())
 def manifest(self,files=None,complete=True,written=None,names=None):
  files=self.files if files is None else files
  return json.dumps({'version':1,'written_at':self.since+10 if written is None else written,'complete':complete,'files':[{'name':n,'size':len(b),'sha256':sha(b)} for n,b in files.items()]}).encode()
 def run_collect(self,manifest,served=None,exam='e1'):
  served=self.files if served is None else served
  def fake(host,commands):
   w=shlex.split(commands[0])
   if w[:2]==['ls','-ln']:
    name=w[2].split('/',1)[1]
    if name not in served:raise RuntimeError(f'File "{w[2]}" not found.')
    return f'-rw-r--r-- 1 1000 1000 {len(served[name])} 2026-12-19 00:00 {w[2]}\n'
   if w[0]=='ls':return ''.join(f'abgabe/{n}\n' for n in served)+('abgabe/.manifest.json\n' if manifest else '')
   name=w[1].split('/',1)[1]
   if name=='.manifest.json':
    if manifest is None:raise RuntimeError('File "/abgabe/.manifest.json" not found.')
    Path(w[2]).write_bytes(manifest);return ''
   Path(w[2]).write_bytes(served[name]);return ''
  app.COLLECT_CONTEXT.exam={'id':exam,'since':self.since}
  try:
   with patch.object(app,'sftp',fake):job,results=app._collect_archive({'username':'admin'},[{'id':980,'name':'PC-980','host':'pc980'}])
  finally:app.COLLECT_CONTEXT.exam=None
  return job,results[0]
 def test_ok(self):
  job,r=self.run_collect(self.manifest());self.assertEqual((r['status'],r['ok'],r['verification']['checked']),('ok',True,2))
  self.assertEqual(app.con().execute("SELECT status,exam_id FROM archive_meta WHERE id=?",(job,)).fetchone()[:],('vollstaendig','e1'))
 def test_wrong_size(self):
  m=json.loads(self.manifest());m['files'][0]['size']=99;_,r=self.run_collect(json.dumps(m).encode())
  self.assertEqual((r['status'],r['ok']),('fehler',False));self.assertIn('a.txt: Größe weicht ab',r['verification']['problems'])
 def test_wrong_hash(self):
  _,r=self.run_collect(self.manifest(),served={'a.txt':b'ALPHA','b.txt':b'beta'})
  self.assertEqual(r['status'],'fehler');self.assertIn('a.txt: Prüfsumme weicht ab',r['verification']['problems']);self.assertIn('a.txt',r['files'],'trotzdem gesichert')
 def test_missing_file(self):
  job,r=self.run_collect(self.manifest(),served={'a.txt':b'alpha'})
  self.assertEqual(r['status'],'fehler');self.assertIn('b.txt: fehlt',r['verification']['problems'])
  self.assertEqual(app.con().execute("SELECT status FROM archive_meta WHERE id=?",(job,)).fetchone()[0],'teilweise')
 def test_no_manifest_is_unverified_not_success(self):
  job,r=self.run_collect(None);self.assertEqual((r['status'],r['ok'],r['verification']['manifest']),('unverifiziert',False,'fehlt'))
  self.assertEqual(app.con().execute("SELECT status FROM archive_meta WHERE id=?",(job,)).fetchone()[0],'unverifiziert')
 def test_incomplete_manifest(self):
  _,r=self.run_collect(self.manifest(complete=False));self.assertEqual((r['status'],r['ok']),('unvollstaendig',False))
 def test_stale_manifest(self):
  _,r=self.run_collect(self.manifest(written=self.since-600));self.assertEqual((r['status'],r['verification']['manifest']),('unvollstaendig','veraltet'))
 def test_unlisted_file_is_unverified(self):
  _,r=self.run_collect(self.manifest(),served={**self.files,'c.txt':b'neu'});self.assertEqual((r['status'],r['verification']['unlisted']),('unverifiziert',1))
 def test_invalid_manifest_is_error(self):
  for raw in (b'{kaputt',json.dumps({'version':2}).encode(),json.dumps({'version':1,'written_at':1,'complete':'ja','files':[]}).encode(),json.dumps({'version':1,'written_at':self.since+1,'complete':True,'files':[{'name':'a','size':1,'sha256':'zz'}]}).encode()):
   self.assertEqual(self.run_collect(raw)[1]['status'],'fehler',raw)
 def test_nfd_names_match_nfc_manifest(self):
  import unicodedata
  nfd=unicodedata.normalize('NFD','Übung.txt');nfc=unicodedata.normalize('NFC',nfd)
  _,r=self.run_collect(self.manifest(files={nfc:b'x'}),served={nfd:b'x'});self.assertEqual(r['status'],'ok')
 def gather(self,fake,devices,wait=60,grace=15):
  t=[0]
  def mono():t[0]+=0.01;return t[0]
  def sleep(x):t[0]+=x
  with patch.object(app,'MANIFEST_WAIT',wait),patch.object(app,'MANIFEST_MISSING_GRACE',grace),patch.object(app,'MANIFEST_SLEEP',sleep),patch.object(app,'sftp',fake),patch.object(app.time,'monotonic',mono):
   r=app.gather_manifests(devices,app.DATA,{'since':self.since})
  return r,t[0]
 def test_waits_for_fresh_complete_manifest(self):
  calls=[];stale=self.manifest(written=self.since-100,complete=False);fresh=self.manifest()
  def fake(host,commands):
   calls.append(1);Path(shlex.split(commands[0])[2]).write_bytes(stale if len(calls)<3 else fresh);return ''
  r,_=self.gather(fake,[{'id':980,'host':'pc980'}]);self.assertEqual((r[980][1],len(calls)),('complete',3))
 def test_shared_deadline_for_many_devices_with_stale_manifests(self):
  stale=self.manifest(written=self.since-100)
  def fake(host,commands):Path(shlex.split(commands[0])[2]).write_bytes(stale);return ''
  r,elapsed=self.gather(fake,[{'id':i,'host':f'pc{i}'} for i in range(1000,1060)],wait=60)
  self.assertEqual({v[1] for v in r.values()},{'veraltet'});self.assertLess(elapsed,60+5+1,'60 Geräte brauchen zusammen nicht mehr als die Gesamtfrist')
 def test_missing_manifest_waits_only_grace_period(self):
  calls=[]
  def fake(host,commands):calls.append(1);raise RuntimeError('No such file or directory')
  r,elapsed=self.gather(fake,[{'id':980,'host':'pc980'}],wait=90);self.assertEqual(r[980][1],'fehlt');self.assertLess(elapsed,25)
  self.assertIn('Profilreset',app.verify_manifest(None,'fehlt',[],[],[])['problems'][0])
 def test_dotfiles_are_not_submissions(self):
  with patch.object(app,'sftp',lambda h,c:'abgabe/.manifest.json\nabgabe/.part-1\nabgabe/x.txt\n'):self.assertEqual(app.collection_files('h'),(['x.txt'],[]))
 def finish(self,collect_fn,lock=True,collect=True):
  with app.con() as c:c.execute("DELETE FROM exams WHERE id='fx'");c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES('fx','T','admin','running',1,2,'[980]','{}')")
  row=app.con().execute("SELECT * FROM exams WHERE id='fx'").fetchone();calls=[]
  def action(u,d,a,p):calls.append(a);return []
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(980,'PC-980','pc980',1)");c.execute("DELETE FROM exam_closures WHERE exam_id='fx'")
  fakes={'collect_from_device':lambda d,t:([],[],[]),'gather_manifests':lambda devices,work,ctx:{x['id']:(None,'fehlt',[]) for x in devices}}
  with patch.object(app,'device_action',action),patch.multiple(app,**fakes),patch.object(app.exams_close,'SLEEP',lambda s:time.sleep(0.02)):
   return app.finish_exam({'username':'admin'},{'collect':collect,'lock':lock},row),calls
 def test_finish_exam_reports_per_device_and_overall_and_locks_first(self):
  seen={}
  # Anpassung 0.17.0: kein Manifest und kein Agent -> Zeitprüfung, höchstens 'unverifiziert'; der Abschluss läuft über exams_close
  row,calls=self.finish(None);end=json.loads(row['results'])['end']['collection']
  self.assertEqual((end['status'],end['counts']['ok'],end['counts']['unverifiziert']),('unverifiziert',0,1))
  self.assertEqual(calls,['nachricht','sperren']);self.assertIn('download',end);self.assertIn('results',end)
  self.assertEqual(app.exams_close.view('fx')['summary']['unverifiziert'],1)
 def test_overall_is_worst_device_result(self):
  f=lambda *s:app.collection_summary([{'status':x} for x in s])['status']
  self.assertEqual((f('ok','ok'),f('ok','unverifiziert'),f('unverifiziert','unvollstaendig'),f('ok','unvollstaendig','fehler'),f('ok',None)),('ok','unverifiziert','unvollstaendig','fehler','fehler'))
 def test_lock_runs_even_if_collect_raises(self):
  calls=[]
  with app.con() as c:c.execute("DELETE FROM exams WHERE id='fy'");c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES('fy','T','admin','running',1,2,'[980]','{}')")
  row=app.con().execute("SELECT * FROM exams WHERE id='fy'").fetchone()
  def boom(*a,**k):raise OSError('Platte voll')
  with app.con() as c:c.execute("INSERT OR IGNORE INTO devices(id,name,host,enabled) VALUES(980,'PC-980','pc980',1)");c.execute("DELETE FROM exam_closures WHERE exam_id='fy'")
  with patch.object(app,'device_action',lambda u,d,a,p:calls.append(a) or []),patch.object(app.exams_close,'prepare',boom):
   with self.assertRaises(OSError):app.finish_exam({'username':'admin'},{'collect':True,'lock':True},row)
  self.assertEqual(calls,['nachricht','sperren']);self.assertEqual(app.con().execute("SELECT status FROM exams WHERE id='fy'").fetchone()[0],'running')
class EnrollAddressTest(Base):
 def test_ipv4_mapped_addresses_are_normalised(self):
  with patch.object(app,'trusted_proxies',lambda:[app.ipaddress.ip_network('127.0.0.0/8')]):
   e=lambda peer,real:app.enroll_address({'REMOTE_ADDR':peer,'HTTP_X_REAL_IP':real})
   self.assertEqual(e('::ffff:127.0.0.1','::ffff:10.1.1.8'),'10.1.1.8')
   self.assertEqual(e('127.0.0.1','10.1.1.8'),'10.1.1.8')
   self.assertIsNone(e('::ffff:10.9.9.9','10.1.1.8'),'kein vertrauenswürdiger Proxy')
   self.assertEqual(e('::1' if False else '::ffff:127.0.0.1','2001:db8::1'),'2001:db8::/64')
class TransferLockTest(Base):
 def test_retention_defers_while_another_process_holds_a_transfer(self):
  import fcntl
  p=self.upload(50,400)
  with open(app.DATA/'.transfer.lock','a') as f:
   fcntl.flock(f,fcntl.LOCK_SH);self.assertIn('Übertragung',app.retention_run()['deferred'])
  self.assertTrue(p.exists());self.assertFalse(app.retention_run()['deferred'])
 def test_transfer_lane_holds_shared_lock(self):
  import fcntl
  with app.transfer_lane('upload'):
   with open(app.DATA/'.transfer.lock','a') as f:
    with self.assertRaises(OSError):fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
if __name__=='__main__':unittest.main()
