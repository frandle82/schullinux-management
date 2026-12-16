#!/usr/bin/env python3
"""Regressionstests der SFTP-Client-Synchronisation ohne Root-Rechte."""
import contextlib, importlib.machinery, importlib.util, io, os, pathlib, pwd, sys, tempfile, types, unittest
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
  self.assertTrue(self.run_sync()[0]);self.assertEqual(list(self.dst.iterdir()),[])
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
   self.assertFalse(ok);self.assertIn("'c'",err);self.assertEqual(sorted(p.name for p in self.dst.iterdir()),['a','b'])
 def test_limits_apply_to_destination_across_runs(self):
  a=self.home/'Abgabe'
  with mock.patch.object(ts,'MAX_ABGABE_FILES',2):
   (a/'a').write_text('1');(a/'b').write_text('2');self.assertTrue(self.run_sync()[0])
   (a/'a').rename(a/'z');(a/'b').write_text('neu');ok,err=self.run_sync()
  self.assertFalse(ok);self.assertEqual(sorted(p.name for p in self.dst.iterdir()),['a','b']);self.assertEqual((self.dst/'b').read_text(),'neu')
 def test_installer_checks_origin_and_profile_tool(self):
  s=(ROOT/'client/install-transfer-client.sh').read_text()
  for needle in ('-user schueler -o -perm -002',"grep -q '/run/schullinux-transfer/lock' /usr/local/sbin/schulprofil",'TimeoutStartSec='):self.assertIn(needle,s)
  self.assertLess(s.index('Unsicherer Ablageort'),s.index('install -d'))
 def test_keeps_free_space(self):
  (self.home/'Abgabe'/'a').write_text('x')
  with mock.patch.object(ts,'MIN_FREE',1<<62):ok,err=self.run_sync()
  self.assertFalse(ok);self.assertEqual(list(self.dst.iterdir()),[])
 def test_file_changed_during_copy_keeps_previous_version(self):
  (self.home/'Abgabe'/'a').write_text('neu');(self.dst/'a').write_text('alt')
  real=os.fstat;calls=[]
  def changing(fd):
   calls.append(fd);st=real(fd)
   return st if len(calls)==1 else types.SimpleNamespace(st_size=st.st_size,st_mtime_ns=st.st_mtime_ns+1)
  with mock.patch.object(ts.os,'fstat',changing):self.run_sync()
  self.assertEqual((self.dst/'a').read_text(),'alt');self.assertEqual([p.name for p in self.dst.iterdir()],['a'])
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
  self.assertEqual(sorted(p.name for p in self.dst.iterdir()),[old,'neu'])
 def test_student_cannot_use_restored_prefix_to_bypass_limits(self):
  (self.home/'Abgabe'/'frueher-20261201T000000Z-aaaaaa_x').write_text('x')
  ok,err=self.run_sync()
  self.assertTrue(ok);self.assertIn('nicht übertragen',err);self.assertEqual(list(self.dst.iterdir()),[])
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
if __name__=='__main__':unittest.main()
