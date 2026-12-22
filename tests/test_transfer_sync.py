#!/usr/bin/env python3
"""Regressionstests der SFTP-Client-Synchronisation ohne Root-Rechte."""
import contextlib, hashlib, importlib.machinery, importlib.util, io, json, os, pathlib, pwd, subprocess, sys, tempfile, types, unittest
from unittest import mock
ROOT=pathlib.Path(__file__).parents[1]
sys.dont_write_bytecode=True
loader=importlib.machinery.SourceFileLoader('transfer_sync',str(ROOT/'client/schullinux-transfer-sync'))
ts=importlib.util.module_from_spec(importlib.util.spec_from_loader('transfer_sync',loader));loader.exec_module(ts)

class SyncTest(unittest.TestCase):
 def setUp(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
  self.base=pathlib.Path(os.path.realpath(tmp.name))
  self.src=self.base/'unterricht';self.home=self.base/'home';self.dst=self.base/'abgabe';self.secret=self.base/'secret'
  for d in (self.src,self.home/'Unterricht',self.home/'Abgabe',self.dst):d.mkdir(parents=True)
  self.secret.write_text('geheim')
  self.me=pwd.getpwuid(os.geteuid())
  p=mock.patch.object(ts,'MIN_FREE',0);p.start();self.addCleanup(p.stop)
  p=mock.patch.object(ts,'STATE_DIR',str(self.base/'state'));p.start();self.addCleanup(p.stop)
 def shown(self):return sorted(p.name for p in self.dst.iterdir() if not p.name.startswith('.'))
 def run_sync(self):
  with contextlib.redirect_stderr(io.StringIO()) as err:
   ok=ts.sync(str(self.src),str(self.home),str(self.dst),self.me,self.me)
  return ok,err.getvalue()
 def test_copies_both_directions(self):
  (self.src/'blatt.txt').write_text('a');(self.home/'Abgabe'/'loesung.txt').write_text('b')
  self.assertTrue(self.run_sync()[0])
  self.assertEqual((self.home/'Unterricht'/'blatt.txt').read_text(),'a')
  self.assertEqual((self.dst/'loesung.txt').read_text(),'b')
  self.assertEqual((self.dst/'loesung.txt').stat().st_mode&0o777,0o640)
 def test_skips_links_fifos_and_hidden_files(self):
  a=self.home/'Abgabe'
  (a/'link').symlink_to(self.secret);os.link(self.secret,a/'hart');os.mkfifo(a/'fifo');(a/'.versteckt').write_text('x')
  self.assertTrue(self.run_sync()[0]);self.assertEqual(self.shown(),[])
 def test_removes_only_stale_part_files(self):
  old=(self.src/'.part-0123456789ab',self.src/'.part-fremd',self.src/'blatt.txt')
  for p in old+(self.src/'.part-ffffffffffff',):p.write_text('x')
  link=self.src/'.part-aaaaaaaaaaaa';link.symlink_to(self.secret)
  for p in old+(self.secret,):os.utime(p,(0,0))
  os.utime(link,(0,0),follow_symlinks=False)
  ts.sweep_parts(str(self.src),self.me)
  self.assertEqual(sorted(p.name for p in self.src.iterdir()),['.part-aaaaaaaaaaaa','.part-ffffffffffff','.part-fremd','blatt.txt'])
  self.assertEqual(self.secret.read_text(),'geheim')
 def test_destination_link_is_replaced_not_followed(self):
  (self.src/'blatt').write_text('neu');(self.home/'Unterricht'/'blatt').symlink_to(self.secret)
  self.assertTrue(self.run_sync()[0])
  self.assertEqual(self.secret.read_text(),'geheim');self.assertFalse((self.home/'Unterricht'/'blatt').is_symlink())
 def test_linked_directory_is_rejected_and_other_direction_runs(self):
  (self.home/'Unterricht').rmdir();(self.home/'Unterricht').symlink_to(self.base)
  (self.src/'blatt').write_text('a');(self.home/'Abgabe'/'loesung').write_text('b')
  ok,err=self.run_sync()
  self.assertFalse(ok);self.assertFalse((self.base/'blatt').exists());self.assertTrue((self.dst/'loesung').is_file())
 def test_directory_in_the_way_does_not_block_the_rest(self):
  (self.home/'Unterricht'/'a').mkdir();(self.src/'a').write_text('1');(self.src/'b').write_text('2')
  (self.home/'Abgabe'/'loesung').write_text('3')
  ok,err=self.run_sync()
  self.assertFalse(ok);self.assertIn("'a'",err)
  self.assertTrue((self.home/'Unterricht'/'b').is_file());self.assertTrue((self.dst/'loesung').is_file())
  self.assertEqual([p.name for p in (self.home/'Unterricht').iterdir() if p.name.startswith('.sync-')],[])
 def test_limits_submissions(self):
  for n in 'abc':(self.home/'Abgabe'/n).write_text('12345')
  for limit,value in (('MAX_ABGABE_FILES',2),('MAX_ABGABE_TOTAL',10)):
   with mock.patch.object(ts,limit,value):ok,err=self.run_sync()
   self.assertFalse(ok);self.assertIn("'c'",err);self.assertEqual(sorted(self.shown()),['a','b'])
 def test_limits_apply_to_destination_across_runs(self):
  a=self.home/'Abgabe'
  with mock.patch.object(ts,'MAX_ABGABE_FILES',2):
   (a/'a').write_text('1');(a/'b').write_text('2');self.assertTrue(self.run_sync()[0])
   (a/'a').rename(a/'z');(a/'b').write_text('neu');ok,err=self.run_sync()
  self.assertFalse(ok);self.assertEqual(sorted(self.shown()),['a','b']);self.assertEqual((self.dst/'b').read_text(),'neu')
 def test_installer_checks_origin_and_profile_tool(self):
  s=(ROOT/'client/install-transfer-client.sh').read_text()
  for needle in ('-user schueler -o -perm -002',"grep -q '/run/schullinux-transfer/lock' /usr/local/sbin/schulprofil",'TimeoutStartSec='):self.assertIn(needle,s)
  self.assertLess(s.index('Unsicherer Ablageort'),s.index('install -d'))
 def test_keeps_free_space(self):
  (self.home/'Abgabe'/'a').write_text('x')
  with mock.patch.object(ts,'MIN_FREE',1<<62):ok,err=self.run_sync()
  self.assertFalse(ok);self.assertEqual(self.shown(),[])
 def test_file_changed_during_copy_keeps_previous_version(self):
  (self.home/'Abgabe'/'a').write_text('neu');(self.dst/'a').write_text('alt')
  real=os.fstat;calls=[]
  def changing(fd):
   calls.append(fd);st=real(fd)
   return st if len(calls)==1 else types.SimpleNamespace(st_size=st.st_size,st_mtime_ns=st.st_mtime_ns+1)
  with mock.patch.object(ts.os,'fstat',changing):self.run_sync()
  self.assertEqual((self.dst/'a').read_text(),'alt');self.assertEqual(self.shown(),['a'])
 def test_drops_and_restores_privileges(self):
  calls=[];user=types.SimpleNamespace(pw_uid=1234,pw_gid=5678)
  names=('setgroups','setegid','seteuid')
  fakes={n:(lambda n:lambda v:calls.append((n,v)))(n) for n in names}
  with mock.patch.multiple(ts.os,geteuid=lambda:0,getegid=lambda:0,getgroups=lambda:[0],**fakes):
   with self.assertRaises(ValueError):
    with ts.as_user(user):raise ValueError
  self.assertEqual(calls,[('setgroups',[]),('setegid',5678),('seteuid',1234),('seteuid',0),('setegid',0),('setgroups',[0])])
 def test_lock_is_not_in_world_writable_directory(self):
  reset=(ROOT/'deployment/client/profilctl').read_text()
  self.assertEqual(ts.LOCK_DIR,'/run/schullinux-transfer')
  self.assertIn('install -d -m 700 '+ts.LOCK_DIR,reset);self.assertIn('exec 9>'+ts.LOCK_DIR+'/lock',reset)
  self.assertNotIn('/run/lock',reset)
 def test_restored_files_do_not_consume_submission_limits(self):
  old='frueher-20261201T000000Z-aaaaaa_alt';(self.dst/old).write_text('12345')
  (self.home/'Abgabe'/'neu').write_text('12345')
  with mock.patch.multiple(ts,MAX_ABGABE_FILES=1,MAX_ABGABE_TOTAL=5):self.assertTrue(self.run_sync()[0])
  self.assertEqual(sorted(self.shown()),[old,'neu'])
 def test_student_cannot_use_restored_prefix_to_bypass_limits(self):
  (self.home/'Abgabe'/'frueher-20261201T000000Z-aaaaaa_x').write_text('x')
  ok,err=self.run_sync()
  self.assertTrue(ok);self.assertIn('nicht übertragen',err);self.assertEqual(self.shown(),[])
FOLDER='20261216T080000Z-Ab12Cd'

class RestoreTest(unittest.TestCase):
 def setUp(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
  self.base=pathlib.Path(os.path.realpath(tmp.name))
  self.backup=self.base/FOLDER;self.dst=self.base/'abgabe';self.secret=self.base/'secret'
  for d in (self.backup/'home'/'unter'/'tiefer',self.backup/'austausch',self.dst):d.mkdir(parents=True)
  (self.backup/'gesehen').write_text('1\n');self.secret.write_text('geheim')
  self.me=pwd.getpwuid(os.geteuid())
  p=mock.patch.object(ts,'MIN_FREE',0);p.start();self.addCleanup(p.stop)
 def restore(self):
  with contextlib.redirect_stderr(io.StringIO()) as err,contextlib.redirect_stdout(io.StringIO()):
   ok=ts.restore(str(self.backup),FOLDER,str(self.dst),self.me)
  return ok,err.getvalue()
 def names(self):return sorted(p.name for p in self.dst.iterdir())
 def name(self,n):return f'frueher-{FOLDER}_{n}'
 def test_flattens_and_never_overwrites(self):
  (self.backup/'home'/'a.txt').write_text('neu');(self.backup/'home'/'unter'/'tiefer'/'a.txt').write_text('unten')
  (self.backup/'austausch'/'a.txt').write_text('neu')
  self.assertTrue(self.restore()[0])
  self.assertEqual(self.names(),[self.name('a.txt'),self.name('a_2.txt')])
  self.assertEqual((self.dst/self.name('a.txt')).read_text(),'neu')
  self.assertEqual((self.dst/self.name('a_2.txt')).read_text(),'unten')
  self.assertEqual((self.dst/self.name('a.txt')).stat().st_mode&0o777,0o640)
  self.assertTrue(self.restore()[0]);self.assertEqual(len(self.names()),2)
 def test_existing_target_is_kept(self):
  (self.backup/'home'/'a').write_text('neu');(self.dst/self.name('a')).write_text('alt')
  self.assertTrue(self.restore()[0])
  self.assertEqual((self.dst/self.name('a')).read_text(),'alt');self.assertEqual((self.dst/self.name('a_2')).read_text(),'neu')
 def test_publish_without_replace_refuses_existing_target(self):
  (self.backup/'home'/'a').write_text('neu');(self.dst/'ziel').symlink_to(self.secret)
  fd=ts.directory(str(self.dst));self.addCleanup(os.close,fd)
  with open(self.backup/'home'/'a','rb') as inp,self.assertRaises(FileExistsError):
   ts.publish(inp,os.fstat(inp.fileno()),'ziel',fd,replace=False)
  self.assertEqual(self.secret.read_text(),'geheim');self.assertEqual(self.names(),['ziel'])
 def test_skips_links_hardlinks_fifos_and_hidden(self):
  h=self.backup/'home'
  (h/'link').symlink_to(self.secret);(h/'ordner').symlink_to(self.base);os.link(self.secret,h/'hart');os.mkfifo(h/'fifo')
  (h/'.versteckt').write_text('x');(h/'.d').mkdir();(h/'.d'/'x').write_text('x')
  self.assertTrue(self.restore()[0]);self.assertEqual(self.names(),[]);self.assertEqual(self.secret.read_text(),'geheim')
 def test_home_replaced_by_link_or_file(self):
  import shutil
  shutil.rmtree(self.backup/'home');(self.backup/'home').symlink_to(self.base)
  self.assertTrue(self.restore()[0]);self.assertEqual(self.names(),[])
  (self.backup/'home').unlink();(self.backup/'home').write_text('x')
  self.assertTrue(self.restore()[0]);self.assertEqual(self.names(),[self.name('home')])
 def test_names_match_server_rule(self):
  allowed=lambda c:c.isalpha() or c in '0123456789 ._-()+,'
  cases=['Lo\u0308sung (1)+,.txt','a:b*c?"\'\n.txt','x'*200+'.odt','\u6f22'*80+'.pdf','punkt'+'.'*3,'ende '*30,
         'e.'+'x'*100,'frueher-20261201T000000Z-aaaaaa_'+self.name('a')]
  for case in cases:
   for number in (1,12):
    n=ts.restored_name(FOLDER,case,number)
    self.assertLessEqual(len(n),120,n);self.assertLessEqual(len(n.encode()),230,n)
    self.assertTrue(all(map(allowed,n)),n);self.assertEqual(n,n.strip());self.assertTrue(n.startswith(f'frueher-{FOLDER}_'))
  self.assertEqual(ts.restored_name(FOLDER,'Lo\u0308sung.txt'),self.name('L\u00f6sung.txt'))
  self.assertTrue(ts.restored_name(FOLDER,'x'*200+'.odt',3).endswith('_3.odt'))
  self.assertEqual(ts.restored_name(FOLDER,'frueher-20261201T000000Z-aaaaaa_a'),self.name('a'))
 def test_limits_for_restored_files(self):
  for n in 'abc':(self.backup/'home'/n).write_text(n*5)
  (self.dst/'aktuell').write_text('x'*50)
  with mock.patch.object(ts,'MAX_ABGABE_FILES',2):ok,err=self.restore()
  self.assertFalse(ok);self.assertEqual(self.names(),['aktuell',self.name('a'),self.name('b')])
  with mock.patch.object(ts,'MAX_ABGABE_TOTAL',10):self.assertFalse(self.restore()[0])
  self.assertEqual(len(self.names()),3)
 def test_main_rejects_other_arguments(self):
  for argv in (['--zurueckholen'],['--zurueckholen','../x'],['--zurueckholen',FOLDER+'/..'],['--zurueckholen',FOLDER+'\n'],['x',FOLDER]):
   with contextlib.redirect_stderr(io.StringIO()),mock.patch.object(ts.os,'makedirs') as made:
    self.assertEqual(ts.main(argv),2,argv);made.assert_not_called()


class Base(unittest.TestCase):
 """Gemeinsame Umgebung: Quelle (Chroot unterricht/), Schülerprofil und Chroot abgabe/ in einem Wegwerfverzeichnis."""
 def setUp(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
  self.base=pathlib.Path(os.path.realpath(tmp.name))
  self.src=self.base/'unterricht';self.home=self.base/'home';self.dst=self.base/'abgabe';self.secret=self.base/'secret'
  self.state=self.base/'state'
  self.u=self.home/'Unterricht';self.w=self.home/'Arbeitsdateien';self.a=self.home/'Abgabe'
  for d in (self.src,self.u,self.a,self.dst):d.mkdir(parents=True)
  self.secret.write_text('geheim')
  self.me=pwd.getpwuid(os.geteuid())
  for name,value in (('MIN_FREE',0),('STATE_DIR',str(self.state))):
   p=mock.patch.object(ts,name,value);p.start();self.addCleanup(p.stop)
  self.n=0
 def run_sync(self):
  with contextlib.redirect_stderr(io.StringIO()) as err,contextlib.redirect_stdout(io.StringIO()) as out:
   ok=ts.sync(str(self.src),str(self.home),str(self.dst),self.me,self.me)
  self.out=out.getvalue();return ok,err.getvalue()
 def send(self,name,text):
  """Wie der Server: unter Punktnamen schreiben, dann umbenennen (neuer Inode)."""
  self.n+=1;tmp=self.src/f'.part-{self.n}';tmp.write_text(text);os.replace(tmp,self.src/name)
 def edit(self,path,text):
  """Wie ein Schüler: Schreibrecht holen und die Datei an Ort und Stelle ändern."""
  os.chmod(path,0o644);path.write_text(text)
 def unlock(self):os.chmod(self.u,0o755)
 def tree(self):
  out={}
  for d in (self.u,self.w):
   for p in sorted(d.iterdir()):out[f'{d.name}/{p.name}']=(p.read_text(),p.stat().st_mode&0o777)
  return out
 def mode(self,path):return os.stat(path).st_mode&0o777

class DistributionTest(Base):
 def test_layout_originals_read_only_and_working_copy(self):
  self.send('blatt.txt','v1');self.assertTrue(self.run_sync()[0])
  self.assertEqual((self.u/'blatt.txt').read_text(),'v1');self.assertEqual(self.mode(self.u/'blatt.txt'),0o444)
  self.assertEqual((self.w/'blatt.txt').read_text(),'v1');self.assertEqual(self.mode(self.w/'blatt.txt'),0o644)
  self.assertEqual(self.mode(self.u),0o555)
  state=self.state/'state.json';self.assertEqual(self.mode(state),0o600);self.assertEqual(self.mode(self.state),0o700)
  self.assertEqual([p.name for p in self.u.iterdir()],['blatt.txt'])
 def test_edited_original_is_never_replaced_even_when_the_new_original_is_newer(self):
  self.send('blatt.txt','v1');self.run_sync()
  self.edit(self.u/'blatt.txt','meine Arbeit')
  self.send('blatt.txt','v2');ok,err=self.run_sync();self.assertTrue(ok,err)
  self.assertEqual((self.u/'blatt.txt').read_text(),'meine Arbeit')
  self.assertEqual((self.u/'blatt (neu von Lehrkraft).txt').read_text(),'v2')
  self.assertIn('neu von Lehrkraft',self.out);self.assertEqual(self.mode(self.u/'blatt (neu von Lehrkraft).txt'),0o444)
  before=self.tree()
  for _ in range(2):self.run_sync()
  self.assertEqual(self.tree(),before)  # kein Hinweis wird wiederholt
  self.send('blatt.txt','v3');self.run_sync()
  self.assertEqual((self.u/'blatt (neu von Lehrkraft 2).txt').read_text(),'v3')
  self.assertEqual((self.u/'blatt (neu von Lehrkraft).txt').read_text(),'v2');self.assertEqual((self.u/'blatt.txt').read_text(),'meine Arbeit')
 def test_edit_with_same_size_and_forged_timestamp_is_still_detected(self):
  self.send('blatt.txt','v1v1');self.run_sync()
  old=os.stat(self.u/'blatt.txt');self.edit(self.u/'blatt.txt','xxxx')
  os.utime(self.u/'blatt.txt',ns=(old.st_atime_ns,old.st_mtime_ns))
  self.send('blatt.txt','v2v2');self.run_sync()
  self.assertEqual((self.u/'blatt.txt').read_text(),'xxxx');self.assertEqual((self.u/'blatt (neu von Lehrkraft).txt').read_text(),'v2v2')
 def test_edit_without_a_new_original_creates_nothing(self):
  self.send('blatt.txt','v1');self.run_sync();self.edit(self.u/'blatt.txt','meine Arbeit')
  self.assertTrue(self.run_sync()[0]);self.assertEqual(sorted(p.name for p in self.u.iterdir()),['blatt.txt'])
  self.assertEqual((self.u/'blatt.txt').read_text(),'meine Arbeit')
 def test_unedited_original_is_updated_and_the_working_copy_is_left_alone(self):
  self.send('blatt.txt','v1');self.run_sync()
  self.send('blatt.txt','v2');self.assertTrue(self.run_sync()[0])
  self.assertEqual((self.u/'blatt.txt').read_text(),'v2');self.assertEqual(self.mode(self.u/'blatt.txt'),0o444)
  self.assertEqual((self.w/'blatt.txt').read_text(),'v1');self.assertEqual(sorted(p.name for p in self.u.iterdir()),['blatt.txt'])
  self.edit(self.w/'blatt.txt','meine Kopie');self.send('blatt.txt','v3');self.run_sync()
  self.assertEqual((self.w/'blatt.txt').read_text(),'meine Kopie');self.assertEqual((self.u/'blatt.txt').read_text(),'v3')
 def test_working_files_are_never_deleted_or_recreated(self):
  self.send('blatt.txt','v1');self.run_sync();self.edit(self.w/'blatt.txt','meine Kopie');(self.w/'eigen.txt').write_text('x')
  (self.src/'blatt.txt').unlink();self.assertTrue(self.run_sync()[0])  # Lehrkraft nimmt das Original zurück
  self.assertEqual((self.u/'blatt.txt').read_text(),'v1');self.assertEqual((self.w/'blatt.txt').read_text(),'meine Kopie')
  self.assertEqual((self.w/'eigen.txt').read_text(),'x')
  (self.w/'blatt.txt').unlink();self.send('blatt.txt','v2');self.run_sync()
  self.assertFalse((self.w/'blatt.txt').exists());self.assertEqual((self.u/'blatt.txt').read_text(),'v2')
 def test_existing_working_file_with_the_same_name_is_kept(self):
  self.w.mkdir();(self.w/'blatt.txt').write_text('mein');self.send('blatt.txt','v1');self.run_sync()
  self.assertEqual((self.w/'blatt.txt').read_text(),'mein');self.assertEqual((self.u/'blatt.txt').read_text(),'v1')
 def test_migration_keeps_files_and_is_idempotent(self):
  # Zustand einer Installation vor 0.16.0: beschreibbarer Ordner, keine Arbeitsdateien, kein Zustand.
  (self.u/'gleich.txt').write_text('g');(self.u/'bearbeitet.txt').write_text('mein Text');(self.u/'nur lokal.txt').write_text('l')
  self.send('gleich.txt','g');self.send('bearbeitet.txt','Original')
  self.assertFalse(self.w.exists())
  self.assertTrue(self.run_sync()[0])
  self.assertEqual((self.u/'bearbeitet.txt').read_text(),'mein Text');self.assertEqual((self.u/'nur lokal.txt').read_text(),'l')
  self.assertEqual((self.u/'bearbeitet (neu von Lehrkraft).txt').read_text(),'Original')
  self.assertEqual(self.mode(self.u/'gleich.txt'),0o444);self.assertEqual((self.w/'gleich.txt').read_text(),'g')
  self.assertFalse((self.w/'bearbeitet.txt').exists());self.assertEqual(self.mode(self.u),0o555)
  first=self.tree()
  for _ in range(2):self.assertTrue(self.run_sync()[0]);self.assertEqual(self.tree(),first)
  (self.state/'state.json').unlink();self.assertTrue(self.run_sync()[0]);self.assertEqual(self.tree(),first)  # Zustand verloren
  (self.state/'state.json').write_text('{kaputt');self.assertTrue(self.run_sync()[0]);self.assertEqual(self.tree(),first)
 def test_lost_state_never_overwrites(self):
  self.send('blatt.txt','v1');self.run_sync();(self.state/'state.json').write_text('[]')
  self.send('blatt.txt','v2');self.assertTrue(self.run_sync()[0])
  self.assertEqual((self.u/'blatt.txt').read_text(),'v1');self.assertEqual((self.u/'blatt (neu von Lehrkraft).txt').read_text(),'v2')
 def test_state_in_unwritable_place_is_reported_but_distribution_works(self):
  self.send('blatt.txt','v1')
  with mock.patch.object(ts,'STATE_DIR','/proc/nicht/moeglich'):ok,err=self.run_sync()
  self.assertFalse(ok);self.assertEqual((self.u/'blatt.txt').read_text(),'v1')
 def test_student_directories_are_not_followed(self):
  self.send('blatt.txt','v1');self.w.symlink_to(self.base)
  ok,err=self.run_sync()
  self.assertFalse(ok);self.assertEqual((self.u/'blatt.txt').read_text(),'v1');self.assertFalse((self.base/'blatt.txt').exists())
  self.w.unlink();self.w.mkdir();(self.w/'blatt.txt').symlink_to(self.secret)
  self.assertTrue(self.run_sync()[0]);self.assertTrue((self.w/'blatt.txt').is_symlink());self.assertEqual(self.secret.read_text(),'geheim')
 def test_planted_links_are_neither_followed_nor_used_as_new_names(self):
  self.send('blatt.txt','v1');self.run_sync();self.edit(self.u/'blatt.txt','mein');self.unlock()
  (self.u/'blatt (neu von Lehrkraft).txt').symlink_to(self.secret)
  self.send('blatt.txt','v2');self.assertTrue(self.run_sync()[0])
  self.assertEqual(self.secret.read_text(),'geheim');self.assertTrue((self.u/'blatt (neu von Lehrkraft).txt').is_symlink())
  self.assertEqual((self.u/'blatt (neu von Lehrkraft 2).txt').read_text(),'v2')
 def test_hard_link_to_a_foreign_file_is_never_written_through(self):
  self.send('blatt.txt','v1');self.unlock();os.link(self.secret,self.u/'blatt.txt')
  self.assertTrue(self.run_sync()[0]);self.assertEqual(self.secret.read_text(),'geheim')
  self.assertEqual((self.u/'blatt.txt').read_text(),'geheim')  # bearbeitet: bleibt, Original liegt daneben
  self.assertEqual((self.u/'blatt (neu von Lehrkraft).txt').read_text(),'v1')
 def test_source_links_and_hard_links_are_not_distributed(self):
  (self.src/'link').symlink_to(self.secret);os.link(self.secret,self.src/'hart');os.mkfifo(self.src/'fifo');(self.src/'.versteckt').write_text('x')
  self.assertTrue(self.run_sync()[0]);self.assertEqual(list(self.u.iterdir()),[]);self.assertEqual(list(self.w.iterdir()),[])
 def test_file_replaced_during_update_is_not_overwritten(self):
  self.send('blatt.txt','v1');self.run_sync();self.send('blatt.txt','v2')
  with mock.patch.object(ts,'same_file',return_value=False):self.assertTrue(self.run_sync()[0])
  self.assertEqual((self.u/'blatt.txt').read_text(),'v1');self.assertEqual((self.u/'blatt (neu von Lehrkraft).txt').read_text(),'v2')
 def test_in_place_edit_during_update_is_saved_as_own_file(self):
  self.send('blatt.txt','v1');self.run_sync();self.send('blatt.txt','v2');real=ts.publish
  def racing(inp,st,name,target_dir,replace=True,mode=0o640):
   if name=='blatt.txt' and replace:
    os.chmod(self.u/'blatt.txt',0o644)
    with open(self.u/'blatt.txt','ab') as f:f.write(b'+Schueler')  # Schüler speichert genau jetzt
   return real(inp,st,name,target_dir,replace,mode)
  with mock.patch.object(ts,'publish',racing):ok,err=self.run_sync()
  self.assertIn('Schülerfassung',err);self.assertEqual((self.u/'blatt (Schülerfassung).txt').read_text(),'v1+Schueler')
 def test_directory_or_link_to_directory_for_unterricht_is_rejected(self):
  self.send('blatt.txt','v1');self.u.rmdir();self.u.symlink_to(self.base)
  ok,err=self.run_sync();self.assertFalse(ok);self.assertFalse((self.base/'blatt.txt').exists())
 def test_new_names(self):
  self.assertEqual(ts.newer_name('a.txt',1),'a (neu von Lehrkraft).txt');self.assertEqual(ts.newer_name('a',2),'a (neu von Lehrkraft 2)')
  self.assertEqual(ts.newer_name('a.tar.gz',1),'a.tar (neu von Lehrkraft).gz')

class ManifestTest(Base):
 def manifest(self):return json.loads((self.dst/'.manifest.json').read_text())
 def sha(self,text):return hashlib.sha256(text.encode()).hexdigest()
 def test_contract(self):
  (self.a/'Lösung (1).odt').write_text('eins');(self.a/'b.txt').write_text('zwei');(self.a/'.versteckt').write_text('x')
  with mock.patch.object(ts,'time',types.SimpleNamespace(time=lambda:1800000000.9)):self.assertTrue(self.run_sync()[0])
  m=self.manifest()
  self.assertEqual(sorted(m),['complete','files','reset_at','version','written_at']);self.assertEqual(m['version'],1)
  self.assertIs(m['complete'],True);self.assertEqual(m['written_at'],1800000000);self.assertIsInstance(m['written_at'],int)
  self.assertEqual(m['files'],[{'name':'Lösung (1).odt','size':4,'sha256':self.sha('eins')},{'name':'b.txt','size':4,'sha256':self.sha('zwei')}])
  self.assertEqual(self.mode(self.dst/'.manifest.json'),0o640);self.assertEqual([p.name for p in self.dst.iterdir() if p.name.startswith('.manifest-')],[])
  for entry in m['files']:self.assertEqual((self.dst/entry['name']).read_bytes(),(self.a/entry['name']).read_bytes())
 def test_manifest_names_the_last_profile_reset(self):
  base=self.dst.parent;tool,mark=base/'schulprofil',base/'abgaben-reset'
  with mock.patch.object(ts,'PROFILE_TOOL',str(tool)),mock.patch.object(ts,'RESET_MARK',str(mark)),mock.patch.object(ts,'CLOSURE_OWNER',os.geteuid()):
   def reset():
    self.run_sync();return self.manifest().get('reset_at','fehlt')
   self.assertEqual(reset(),0)  # kein Profilreset eingerichtet
   tool.write_text('alt');self.assertEqual(reset(),'fehlt')  # altes Werkzeug vermerkt nichts
   tool.write_text('reset_marke=abgaben-reset');self.assertEqual(reset(),0)
   mark.write_text('1797861104\n');mark.chmod(0o644);self.assertEqual(reset(),1797861104)
   mark.chmod(0o666);self.assertEqual(reset(),'fehlt')
   mark.unlink();mark.symlink_to(tool);self.assertEqual(reset(),'fehlt')
 def test_empty_submission_is_complete(self):
  self.assertTrue(self.run_sync()[0]);m=self.manifest();self.assertIs(m['complete'],True);self.assertEqual(m['files'],[])
 def test_manifest_follows_changes_and_files_are_not_rewritten_needlessly(self):
  (self.a/'x.txt').write_text('1');self.run_sync();inode=os.stat(self.dst/'x.txt').st_ino
  self.assertTrue(self.run_sync()[0]);self.assertEqual(os.stat(self.dst/'x.txt').st_ino,inode)
  (self.a/'x.txt').write_text('22');self.run_sync();m=self.manifest()
  self.assertEqual(m['files'],[{'name':'x.txt','size':2,'sha256':self.sha('22')}]);self.assertIs(m['complete'],True)
 def test_manifest_hashes_what_is_really_in_the_pickup_directory(self):
  (self.a/'x.txt').write_text('1');self.run_sync();(self.dst/'y.txt').write_text('alt')
  (self.dst/'x.txt').write_text('9')  # Inhalt drüben geändert (gleiche Größe)
  self.assertTrue(self.run_sync()[0]);m=self.manifest()
  self.assertEqual({e['name']:e['sha256'] for e in m['files']},{'x.txt':self.sha('1'),'y.txt':self.sha('alt')})
  self.assertEqual((self.dst/'x.txt').read_text(),'1')
 def test_files_already_collected_stay_listed_and_nothing_is_deleted(self):
  (self.a/'x.txt').write_text('1');self.run_sync();(self.a/'x.txt').unlink()
  restored=f'frueher-{FOLDER}_alt.txt';(self.dst/restored).write_text('alt')
  self.assertTrue(self.run_sync()[0]);m=self.manifest()
  self.assertEqual(sorted(e['name'] for e in m['files']),sorted(['x.txt',restored]));self.assertIs(m['complete'],True)
  self.assertEqual((self.dst/'x.txt').read_text(),'1')
 def incomplete(self,setup,expected_files=()):
  setup();ok,err=self.run_sync();m=self.manifest()
  self.assertIs(m['complete'],False,err);self.assertEqual([e['name'] for e in m['files']],list(expected_files),err);return ok,err
 def test_incomplete_for_everything_that_is_not_delivered(self):
  def prepare(n,cb):
   for d in (self.a,self.dst):
    for p in d.iterdir():
     if p.is_dir() and not p.is_symlink():__import__('shutil').rmtree(p)
     else:p.unlink()
   (self.a/'ok.txt').write_text('ok');cb()
  cases={
   'Ordner':lambda:(self.a/'ordner').mkdir(),
   'Link':lambda:(self.a/'link').symlink_to(self.secret),
   'FIFO':lambda:os.mkfifo(self.a/'fifo'),
   'Hardlink':lambda:os.link(self.secret,self.a/'hart'),
   'Name':lambda:(self.a/'a;b').write_text('x'),
   'zurückgeholt':lambda:(self.a/f'frueher-{FOLDER}_x').write_text('x'),
  }
  for label,cb in cases.items():
   with self.subTest(label):
    prepare(label,cb);self.run_sync();m=self.manifest()
    self.assertIs(m['complete'],False);self.assertEqual([e['name'] for e in m['files']],['ok.txt'])
  with self.subTest('zu groß'):
   prepare('gross',lambda:(self.a/'gross').write_text('12345'))
   with mock.patch.object(ts,'MAX_FILE',3):self.run_sync()
   self.assertIs(self.manifest()['complete'],False);self.assertEqual([e['name'] for e in self.manifest()['files']],['ok.txt'])
  with self.subTest('Mengengrenze'):
   prepare('menge',lambda:(self.a/'zwei').write_text('2'))
   with mock.patch.object(ts,'MAX_ABGABE_FILES',1):ok,err=self.run_sync()
   self.assertFalse(ok);self.assertIs(self.manifest()['complete'],False)
  with self.subTest('Speicher'):
   prepare('platz',lambda:None)
   with mock.patch.object(ts,'MIN_FREE',1<<62):ok,err=self.run_sync()
   self.assertFalse(ok);self.assertIs(self.manifest()['complete'],False);self.assertEqual(self.manifest()['files'],[])
 def test_incomplete_when_a_file_changes_while_copying_then_complete_on_retry(self):
  (self.a/'a').write_text('neu');(self.dst/'a').write_text('alt');real=os.fstat;calls=[]
  def changing(fd):
   calls.append(fd);st=real(fd)
   return st if len(calls)==1 else types.SimpleNamespace(st_size=st.st_size,st_mtime_ns=st.st_mtime_ns+1)
  with mock.patch.object(ts.os,'fstat',changing):self.assertTrue(self.run_sync()[0])
  m=self.manifest();self.assertIs(m['complete'],False);self.assertEqual(m['files'],[{'name':'a','size':3,'sha256':self.sha('alt')}])
  self.assertTrue(self.run_sync()[0]);m=self.manifest()
  self.assertIs(m['complete'],True);self.assertEqual(m['files'],[{'name':'a','size':3,'sha256':self.sha('neu')}])
 def test_incomplete_when_a_file_changes_right_after_copying(self):
  (self.a/'a').write_text('eins');real=ts.publish
  def late(*args,**kwargs):
   result=real(*args,**kwargs)
   with open(self.a/'a','ab') as f:f.write(b'+')
   return result
  with mock.patch.object(ts,'publish',late):self.run_sync()
  self.assertIs(self.manifest()['complete'],False);self.assertTrue(self.run_sync()[0]);m=self.manifest()
  self.assertIs(m['complete'],True);self.assertEqual(m['files'][0]['sha256'],self.sha('eins+'))
 def test_failed_sync_still_writes_an_incomplete_manifest(self):
  (self.a/'a').write_text('x');self.run_sync();self.assertIs(self.manifest()['complete'],True)
  import shutil;shutil.rmtree(self.a);self.a.symlink_to(self.base)  # Abgabeordner durch Link ersetzt
  ok,err=self.run_sync();self.assertFalse(ok)
  m=self.manifest();self.assertIs(m['complete'],False);self.assertEqual([e['name'] for e in m['files']],['a'])  # nichts gelöscht
  self.assertEqual((self.dst/'a').read_text(),'x')
 def test_manifest_is_replaced_atomically(self):
  (self.a/'a').write_text('x');self.run_sync();old=(self.dst/'.manifest.json').read_bytes();real=os.replace
  def failing(src,dst,*args,**kwargs):
   if dst=='.manifest.json':raise OSError(28,'Platte voll')
   return real(src,dst,*args,**kwargs)
  (self.a/'b').write_text('y')
  with mock.patch.object(ts.os,'replace',failing):ok,err=self.run_sync()
  self.assertFalse(ok);self.assertIn('Platte voll',err)
  self.assertEqual((self.dst/'.manifest.json').read_bytes(),old);self.assertEqual([p.name for p in self.dst.iterdir() if p.name.startswith('.manifest-')],[])
  def broken(fd):raise OSError(5,'E/A-Fehler')
  with mock.patch.object(ts.os,'fsync',broken):self.assertFalse(self.run_sync()[0])
  self.assertEqual((self.dst/'.manifest.json').read_bytes(),old);self.assertEqual(sorted(p.name for p in self.dst.iterdir() if p.name.startswith('.')),['.manifest.json'])
  self.assertTrue(self.run_sync()[0]);self.assertEqual(len(self.manifest()['files']),2)
 def test_planted_manifest_link_is_replaced_not_followed(self):
  (self.dst/'.manifest.json').symlink_to(self.secret);self.assertTrue(self.run_sync()[0])
  self.assertEqual(self.secret.read_text(),'geheim');self.assertFalse((self.dst/'.manifest.json').is_symlink());self.assertEqual(self.manifest()['files'],[])
 def test_manifest_is_never_copied_back_or_counted(self):
  (self.a/'.manifest.json').write_text('{}');(self.a/'a').write_text('x')
  self.assertTrue(self.run_sync()[0]);self.assertEqual([e['name'] for e in self.manifest()['files']],['a'])
  self.assertEqual(ts.present(ts.directory(str(self.dst)),lambda n:not n.startswith('.')).keys(),{'a'})
 def test_accepted_names_match_the_server_rule(self):
  code=('import sys,json,app\nout=[]\nfor n in json.loads(sys.argv[1]):\n try:app.submission_name(n);out.append(True)\n except ValueError:out.append(False)\nprint(json.dumps(out))')
  names=['a.txt','Lösung (1).odt','Lo\u0308sung.odt','a;b','a&b','a#b','a[1]','a\'b','a'*120,'a'*121,'.','..','a/b','a\nb','','x%y','a~','a=b','\u6f22\u5b57.pdf','a\u200bb']
  env={**os.environ,'SCHULLINUX_DATA_DIR':str(self.base/'data'),'SCHULLINUX_DB':str(self.base/'data'/'db.sqlite'),'PYTHONDONTWRITEBYTECODE':'1'}
  run=subprocess.run([sys.executable,'-c',code,json.dumps(names)],cwd=ROOT,env=env,capture_output=True,text=True)
  if run.returncode:self.skipTest('app.py nicht importierbar: '+run.stderr[-200:])
  self.assertEqual([ts.acceptable_name(n) for n in names],json.loads(run.stdout.strip().splitlines()[-1]))

class ExamStartTest(unittest.TestCase):
 """C17-026: vor einer Prüfung werden alte Abgaben in eine Sicherung verschoben."""
 def setUp(self):
  tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
  self.base=pathlib.Path(os.path.realpath(tmp.name))
  self.home=self.base/'home';self.dst=self.base/'abgabe';self.backups=self.base/'var'/'abgaben';self.secret=self.base/'secret'
  for d in (self.home/'Abgabe'/'ordner',self.home/'Arbeitsdateien',self.dst,self.base/'var'):d.mkdir(parents=True)
  self.secret.write_text('geheim')
 def begin(self):
  with contextlib.redirect_stderr(io.StringIO()):return ts.exam_start(str(self.home),str(self.dst),str(self.backups))
 def saved(self):
  folders=list(self.backups.iterdir());self.assertEqual(len(folders),1);self.assertRegex(folders[0].name,ts.BACKUP_NAME);return folders[0]
 def test_moves_submissions_and_leaves_everything_else(self):
  (self.home/'Abgabe'/'a.txt').write_text('alt');(self.home/'Abgabe'/'ordner'/'b').write_text('b');(self.home/'Abgabe'/'.hidden').write_text('h')
  (self.home/'Abgabe'/'link').symlink_to(self.secret);(self.home/'Arbeitsdateien'/'w').write_text('arbeit')
  (self.dst/'a.txt').write_text('alt');(self.dst/'.manifest.json').write_text('{}')
  self.assertEqual(self.begin(),4)
  folder=self.saved()
  self.assertEqual(folder.stat().st_mode&0o777,0o700);self.assertTrue((folder/'gesehen').is_file())
  self.assertEqual((folder/'home'/'a.txt').read_text(),'alt');self.assertEqual((folder/'home'/'ordner'/'b').read_text(),'b')
  self.assertEqual((folder/'austausch'/'a.txt').read_text(),'alt')
  self.assertTrue((folder/'home'/'link').is_symlink());self.assertEqual(self.secret.read_text(),'geheim')
  self.assertEqual([p.name for p in (self.home/'Abgabe').iterdir()],['.hidden']);self.assertEqual(list(self.dst.iterdir()),[])
  self.assertEqual((self.home/'Arbeitsdateien'/'w').read_text(),'arbeit')
 def test_nothing_to_move_creates_no_backup(self):
  (self.home/'Abgabe'/'ordner').rmdir();(self.home/'Abgabe'/'.hidden').write_text('h')
  self.assertEqual(self.begin(),0);self.assertFalse(self.backups.exists())
 def test_submission_folder_replaced_by_a_link_is_not_followed(self):
  import shutil;shutil.rmtree(self.home/'Abgabe');outside=self.base/'aussen';outside.mkdir();(outside/'x').write_text('x')
  (self.home/'Abgabe').symlink_to(outside);(self.dst/'c').write_text('c')
  self.assertEqual(self.begin(),1);self.assertEqual((outside/'x').read_text(),'x')
 def test_restorable(self):
  (self.home/'Abgabe'/'a').write_text('1');self.begin();folder=self.saved()
  me=pwd.getpwuid(os.geteuid())
  with mock.patch.object(ts,'MIN_FREE',0),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
   self.assertTrue(ts.restore(str(folder),folder.name,str(self.dst),me))
  self.assertEqual([p.name for p in self.dst.iterdir()],[f'frueher-{folder.name}_a'])
class InstallerTest(unittest.TestCase):
 def test_installer_and_profile_tool_contract(self):
  s=(ROOT/'client/install-transfer-client.sh').read_text();reset=(ROOT/'deployment/client/profilctl').read_text()
  for needle in ('schullinux-transfer-sync.path','PathChanged=/home/schueler/Abgabe','Unit=schullinux-transfer-sync.service','StartLimitIntervalSec=0',
                 'enable --now schullinux-transfer-sync.timer schullinux-transfer-sync.path','install -d -m 700 /home/schueler/Arbeitsdateien',
                 'install -d -m 700 -o root -g root /var/lib/schullinux-transfer',"grep -q 'Arbeitsdateien' /usr/local/sbin/schulprofil","grep -q 'abgaben-reset' /usr/local/sbin/schulprofil","printf 'exam-start/1\\n' >/etc/schullinux-transfer-start","'^EXAM_START_PROTOCOL = 1$'"):self.assertIn(needle,s)
  self.assertIn('/var/lib/schullinux-transfer/state.json',reset);self.assertIn('.manifest',reset);self.assertIn("--exclude='/Arbeitsdateien/'",reset)
  self.assertIn('Arbeitsdateien',reset)
if __name__=='__main__':unittest.main()
