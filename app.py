#!/usr/bin/env python3
"""SchulLinux Management Center – sichere WSGI-Anwendung für Veyon 4.11.7."""
import fcntl, traceback, http.client, ipaddress, threading, tempfile, base64, hashlib, hmac, json, logging, mimetypes, os, re, secrets, shlex, shutil, socket, sqlite3, ssl, subprocess, time, unicodedata, uuid, zipfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
from http import cookies
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server
from wsgiref.util import FileWrapper
import agent_server, agent_update, exams_close, library, onboarding, storage, sysmon, transfers, uploads

VERSION="0.17.0"; DATA=Path(os.getenv("SCHULLINUX_DATA_DIR","/var/lib/schullinux")); DB=Path(os.getenv("SCHULLINUX_DB",str(DATA/"db.sqlite"))); CFG=Path(os.getenv("SCHULLINUX_CONFIG","/etc/schullinux/veyon.json")); TRANSFER_CFG=Path(os.getenv("SCHULLINUX_TRANSFER_CONFIG","/etc/schullinux/transfer.json")); MAINT_CFG=Path(os.getenv("SCHULLINUX_MAINTENANCE_CONFIG","/etc/schullinux/maintenance.json")); MAINT_ACTIONS=("status","check","upgrade","reboot"); MAINT_TIMEOUT={"status":30,"check":700,"upgrade":3700,"reboot":30}; TTL=28800; MAX_UPLOAD=100*1024*1024
logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
LOG=logging.getLogger("schullinux")
agent_server.SERVER_VERSION=VERSION
FEATURES={"sperren":("ccb535a2-1d24-4cc1-a709-8b47d2b2ac79",True,{}),"entsperren":("ccb535a2-1d24-4cc1-a709-8b47d2b2ac79",False,{}),"herunterfahren":("6f5a27a0-0e2f-496e-afcc-7aae62eede10",True,{}),"neustarten":("4f7d98f0-395a-4fff-b968-e49b8d0f748c",True,{}),"nachricht":("e75ae9c8-ac17-4d00-8f0d-019348346208",True,None),"programm":("da9ca56a-b2ad-4fff-8f8a-929b2927b442",True,None),"webseite":("8a11a75d-b3db-48b6-b9cb-f8422ddd5b0c",True,None),
# Aus dem Veyon-4.11.7-Quellcode belegt (ScreenLockFeaturePlugin.cpp:28, UserSessionControlPlugin.cpp:23); Wirkung von Eingabesperre und Abmelden über die WebAPI ist noch im Pilot zu bestätigen.
"eingaben_sperren":("e4a77879-e544-4fec-bc18-e534f33b934c",True,{}),"eingaben_entsperren":("e4a77879-e544-4fec-bc18-e534f33b934c",False,{}),"abmelden":("7311d43d-ab53-439e-a03a-8cb25f7ed526",True,{})}
# Aus dem Veyon-4.11.7-Quellcode (plugins/demo/DemoFeaturePlugin.cpp) belegt; Argumentnamen sind camelCase.
DEMO={"server":"e4b6e743-1f5b-491d-9364-e091086200f4","fullscreen":"7b6231bd-eb89-45d3-af32-f70663b2f878","window":"ae45c3db-dc2e-4204-ae8b-374cdab8c62c"}
# ACCOUNT_LOCK: Passwortprüfung und Sitzung schreiben sowie Zurücksetzen/Löschen dürfen sich nicht überlappen.
ACCOUNT_LOCK,MAINT_LOCK,EXAM_LOCK=threading.Lock(),threading.Lock(),threading.Lock()
class Throttle:
 """Begrenzt fehlgeschlagene Anmeldungen: je Schlüssel LIMIT Fehlversuche in WINDOW Sekunden, danach LOCK Sekunden Sperre.
 Zähler bestehender Konten (known) werden nie wegen Platzmangel verdrängt; ihre Zahl ist durch die Zahl der Benutzer begrenzt.
 Erfundene Namen teilen sich einen Speicher mit fester Obergrenze, damit sie weder den Speicher füllen noch Zähler echter Konten löschen.
 Nur im Speicher (ein Neustart hebt alle Sperren auf); Zeitbasis ist monotonic."""
 LIMIT,WINDOW,LOCK,KEYS=5,600,300,2000
 def __init__(self):self.lock=threading.Lock();self.fails={};self.locked={};self.ufails={};self.ulocked={}
 def retry_after(self,key):
  with self.lock:
   now=time.monotonic();until=max(self.locked.get(key,0),self.ulocked.get(key,0))
   if until>now:return int(until-now)+1
   self.locked.pop(key,None);self.ulocked.pop(key,None);return 0
 def failure(self,key,known=False):
  with self.lock:
   now=time.monotonic();fails,locked=(self.fails,self.locked) if known else (self.ufails,self.ulocked)
   recent=[x for x in fails.get(key,[]) if x>now-self.WINDOW]+[now]
   if len(recent)>=self.LIMIT:fails.pop(key,None);locked[key]=now+self.LOCK
   else:fails[key]=recent
   if not known:
    while len(fails)>self.KEYS:fails.pop(next(iter(fails)))
   for store in (locked,):
    if len(store)>self.KEYS:
     for k in [k for k,v in store.items() if v<=now]:del store[k]
     while not known and len(store)>self.KEYS:store.pop(next(iter(store)))
 def success(self,key):
  with self.lock:
   for store in (self.fails,self.locked,self.ufails,self.ulocked):store.pop(key,None)
LOGIN_THROTTLE=Throttle()
DUMMY_HASH=base64.b64encode(b"\0"*16+hashlib.pbkdf2_hmac("sha256",b"kein Konto",b"\0"*16,310000)).decode()
EXAM_STARTING=set()  # Beenden wird seit 0.17.0 über die Zeile exam_closures (eindeutiger Teilindex) serialisiert
# Automatischer Abschluss: erst nach der Nachfrist, weil die Clients nur einmal pro Minute synchronisieren.
# Länger Überfälliges (z. B. nach Serverausfall) bleibt liegen, damit keine Geräte späterer Stunden gesperrt werden.
EXAM_AUTO_GRACE,EXAM_AUTO_LATEST=75,15*60
def now(): return datetime.now(timezone.utc).isoformat()
SYNCHRONOUS=os.getenv("SCHULLINUX_SQLITE_SYNCHRONOUS","FULL").upper() if os.getenv("SCHULLINUX_SQLITE_SYNCHRONOUS","FULL").upper() in ("FULL","NORMAL") else "FULL"
LOCK_WAIT_LOG=float(os.environ.get("SCHULLINUX_LOCK_WAIT_LOG","1"))  # Sekunden; 0 schaltet die Diagnose ab
_WRITE_WORDS=("BEGIN","INSERT","UPDATE","DELETE","REPLACE")
BUSY_TIMEOUT=15  # Sekunden: höchstes Warten auf die Schreibsperre, zuerst in der Warteschlange (WRITE_QUEUE), danach im busy_timeout von SQLite
class WriteQueue:
 """Schreiber dieses Prozesses kommen der Reihe nach an die Schreibsperre (C17-037). SQLite selbst fragt nur in Abständen bis 100 ms nach:
 bei langsamem Commit (fsync) überholen neue Schreiber die wartenden, bis einzelne am busy_timeout scheitern.
 Reine Reihenfolge, keine zweite Sperre: nach Ablauf der Wartezeit, bei Verschachtelung im selben Thread und für andere Prozesse
 (manage.py) entscheidet wie bisher SQLite; die Warteschlange kann deshalb nicht verklemmen."""
 def __init__(self):self.lock=threading.RLock();self.waiting=deque();self.holder=None  # RLock: __del__ einer Verbindung darf hier jederzeit freigeben
 def enter(self,timeout):
  """Eine Platzmarke, sobald dieser Schreiber an der Reihe ist; None: ohne Marke weiter (verschachtelt oder Wartezeit abgelaufen)."""
  me=threading.get_ident()
  with self.lock:
   if self.holder is None:self.holder=(me,None);return self.holder
   if self.holder[0]==me:return None  # derselbe Thread schreibt schon über eine andere Verbindung: auf sich selbst warten wäre sinnlos
   ticket=(me,threading.Event());self.waiting.append(ticket)
  ticket[1].wait(timeout)
  with self.lock:
   if ticket[1].is_set():return ticket
   self.waiting.remove(ticket);return None
 def leave(self,ticket):
  with self.lock:
   if self.holder is not ticket:return
   self.holder=self.waiting.popleft() if self.waiting else None
   if self.holder:self.holder[1].set()
WRITE_QUEUE=WriteQueue()
class Connection(sqlite3.Connection):
 """Der with-Block beendet auch die Verbindung; sonst sammeln sich mit vielen Agenten offene Dateien bis zum Systemlimit.
 Schreibvorgänge stellen sich vor der ersten schreibenden Anweisung in WRITE_QUEUE an und geben den Platz mit Commit, Rollback oder Schließen ab.
 Diagnose C17-037: ein Schreibvorgang, der länger als LOCK_WAIT_LOG auf die Datenbanksperre wartet (oder daran scheitert), wird mit
 Wartezeit (samt Warteschlange), Anweisungsanfang und aufrufender Stelle protokolliert; ohne SQL-Parameter, also ohne personenbezogene Daten."""
 _held=_ticket=None
 def execute(self,sql,*a):return self._statement(super().execute,sql,a)
 def executemany(self,sql,*a):return self._statement(super().executemany,sql,a)
 def executescript(self,script):
  try:return super().executescript(script)
  finally:self._pass_on()
 def _statement(self,call,sql,a):
  if not sql.lstrip()[:7].upper().startswith(_WRITE_WORDS):
   try:return call(sql,*a)
   finally:self._pass_on()
  start=time.monotonic();entered=None
  # Nur vor Beginn der Transaktion anstellen: wer die Datenbanksperre schon hält, darf nicht auf andere warten.
  if self._ticket is None and not self.in_transaction:entered=self._ticket=WRITE_QUEUE.enter(BUSY_TIMEOUT)
  try:result=call(sql,*a)
  except sqlite3.OperationalError as e:
   if "locked" in str(e) or "busy" in str(e):
    if LOCK_WAIT_LOG:self._lock_report(sql,start,"gescheitert")
    if entered:self._leave()  # die Sperre wurde nicht erlangt
   self._pass_on();raise
  except BaseException:self._pass_on();raise
  self._pass_on()
  if LOCK_WAIT_LOG:
   if time.monotonic()-start>=LOCK_WAIT_LOG:self._lock_report(sql,start,"gewartet")
   if self._held is None and self.in_transaction:self._held=(time.monotonic(),self._where(sql),time.thread_time())  # ab hier hält diese Verbindung die Schreibsperre
  return result
 def _leave(self):
  ticket,self._ticket=self._ticket,None
  if ticket:WRITE_QUEUE.leave(ticket)
 def _pass_on(self):
  if self._ticket and not self.in_transaction:self._leave()
 def _release(self,how,call):
  held,self._held=self._held,None
  start=time.monotonic()
  try:return call()
  finally:
   self._pass_on()
   now=time.monotonic()
   if held and now-held[0]>=LOCK_WAIT_LOG:LOG.warning("Datenbanksperre gehalten: %.1f s (davon %s %.1f s, Rechenzeit des Threads %.2f s) ab %s [Thread %s]",now-held[0],how,now-start,time.thread_time()-held[2],held[1],threading.current_thread().name)
 def commit(self):return self._release("Commit",super().commit)
 def rollback(self):return self._release("Rollback",super().rollback)
 def close(self):
  try:super().close()
  finally:self._leave()
 def __del__(self):self._leave()  # nie geschlossene Verbindung: den Platz nicht behalten
 @staticmethod
 def _where(sql,skip=2):
  return "\"%s\" (%s)"%(" ".join(sql.split())[:50]," < ".join(f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}" for f in reversed(traceback.extract_stack(limit=9)[:-skip])))
 @staticmethod
 def _lock_report(sql,start,outcome):
  LOG.warning("Datenbanksperre %s: %.1f s bei %s [Thread %s]",outcome,time.monotonic()-start,Connection._where(sql,3),threading.current_thread().name)
 def __exit__(self,*error):
  try:
   if error[0] is None:self.commit()
   else:self.rollback()
  finally: self.close()
class SharedPool:
 """Ein dauerhaft begrenzter Thread-Pool statt eines neuen je Anfrage: weniger Thread-Aufbau, feste Obergrenze für gleichzeitige
 Netz-, SSH- und Dateivorgänge (Speicher auf 4-GB-Servern). Als Kontext verwendbar wie der bisherige Aufruf, wartet aber nicht auf fremde Aufgaben."""
 def __init__(self,workers,prefix):self.workers=workers;self.executor=ThreadPoolExecutor(max_workers=workers,thread_name_prefix=prefix)
 def __enter__(self):return self.executor
 def __exit__(self,*error):return False
POOL_ACT,POOL_PROBE,POOL_FILES=SharedPool(16,"sl-aktion"),SharedPool(8,"sl-pruefung"),SharedPool(8,"sl-dateien")
# Getrennt, damit Sperren und Nachrichten (POOL_ACT) nie hinter Statusabfragen oder Bildarchiven (POOL_PROBE) und diese nie hinter Übertragungen (POOL_FILES) warten.
class NoSpace(OSError):
 """Zu wenig freier Speicherplatz (Antwort 507): lieber ablehnen als die Platte füllen."""
Busy=transfers.Busy  # 429; die Plätze verwaltet transfers.py (Planer, Warteschlange, Sperrdatei .transfer.lock)
TRANSFER_LANES=4
EXAM_LANE_WAIT=transfers.EXAM_LANE_WAIT  # Prüfungsende wartet auf einen freien Übertragungsplatz, statt das Einsammeln zu verlieren (die Prüfung ist dann längst beendet)
LANE_WAIT=threading.local()  # seconds: wie lange dieser Thread auf einen Übertragungsplatz warten darf (Prüfungsende)
UPLOAD_WRITERS=max(1,int(os.environ.get("SCHULLINUX_UPLOAD_WRITERS","2")))  # gleichzeitig schreibende Upload-Abschnitte (C17-037: jeder endet mit fsync; viele zugleich stauen die Datenbank-Commits auf demselben Datenträger)
_UPLOAD_WRITERS=threading.BoundedSemaphore(UPLOAD_WRITERS)
@contextmanager
def upload_writer(wait):
 """Begrenzt die gleichzeitig schreibenden Upload-Abschnitte unabhängig von den Übertragungsplätzen; wartet höchstens `wait` Sekunden, dann 429 wie bei belegten Plätzen."""
 if not _UPLOAD_WRITERS.acquire(timeout=wait):raise transfers.Busy(f"Es werden bereits {UPLOAD_WRITERS} Upload-Abschnitte geschrieben. Bitte in einigen Sekunden erneut versuchen.")
 try:yield
 finally:_UPLOAD_WRITERS.release()
UPLOAD_CHUNK_WAIT=8  # Sekunden: ein Upload-Abschnitt (höchstens 8 MiB) wartet kurz auf einen Platz, statt bei belegten Plätzen sofort 429 zu bekommen (Lasttest 0.17.0: sonst verhungern Uploads)
@contextmanager
def transfer_lane(kind,wait=None):
 """Synchroner Übertragungsplatz für Altaufrufer (Prüfungsabschluss, Ein-Anfrage-Upload); belegt dieselben Plätze wie die Warteschlange.
 Mit LANE_WAIT (Prüfungsende) zählt der Aufruf als Abschluss und darf auch den reservierten Platz nutzen."""
 seconds=getattr(LANE_WAIT,"seconds",0)
 wait=seconds if wait is None else wait
 tw()
 with transfers.lane(kind,exam=seconds>0,wait=wait):yield
def tw():
 """Verdrahtung der Module für Dateien (bei jedem Aufruf aktuell, damit DATA/DB in Tests umgelenkt werden können)."""
 transfers.configure(con=con,data=DATA,executors={"distribute":exec_distribute,"collect":exec_collect,"exam_collect":exams_close.executor},activity=sysmon.activity)
 uploads.configure(DATA);library.configure(data_dir=DATA,consume=uploads.consume,status=uploads.status,in_use=library_in_use)
 exams_close.configure(con=con,data=DATA,device_action=lambda *a:device_action(*a),selected_devices=lambda ids:selected_devices(ids),agent_job=exam_agent_jobs,supported=exam_supported,
  fetch_raw=lambda *a:fetch_manifest_raw(*a),parse_manifest=lambda r:parse_manifest(r),gather_manifests=lambda *a:gather_manifests(*a),collect_from_device=lambda *a:collect_from_device(*a),
  verify_manifest=lambda *a:verify_manifest(*a),folder_name=lambda n:folder_name(n),audit=lambda *a:audit(*a),mark_exam=lambda *a:mark_exam(*a))
 return transfers
def library_in_use(item,version):
 with con() as c:return bool(c.execute("SELECT 1 FROM transfer_job_items i JOIN transfer_jobs j ON j.id=i.job_id WHERE i.source_kind='library' AND i.source_ref=? AND j.state IN ('queued','running','cancelling')",(f"{item}:{version}",)).fetchone())
def lib_user(u):return {"id":u["id"],"username":u["username"],"role":u["role"]}
def exam_supported(c):
 return agent_server.reachable(c,exams_close.CAPABILITY) if agent_server.config() and agent_server.control_mode(c)!="legacy" else set()
def exam_agent_jobs(username,batch,pairs):
 """Agentenaufträge 'abgabe-abschluss' {closure: Nonce}; die Nonce wird nie protokolliert (params stehen nur in agent_jobs)."""
 out={}
 with con() as c:
  c.execute("BEGIN IMMEDIATE");agent_server.sweep(c)
  for did,params in pairs:
   try:out[did]=agent_server.create_job(c,username,batch,did,"abgabe-abschluss",params)
   except agent_server.JobRefused:pass
 agent_server.notify(list(out));return out
def exam_begin_devices(username,ids,wait=30):
 """Vor einer Prüfung alte Abgaben auf den Geräten wegsichern (C17-026). None ohne Agentenbetrieb; sonst je Gerät {id, ok, moved|error}."""
 if not agent_server.config():return None
 jobs={}
 with con() as c:
  if agent_server.control_mode(c)=="legacy":return None
  able=set(agent_server.reachable(c,"exam-start/1"));c.execute("BEGIN IMMEDIATE");agent_server.sweep(c);batch=uuid.uuid4().hex
  for did in ids:
   if did not in able:continue
   try:jobs[did]=agent_server.create_job(c,username,batch,did,"abgabe-beginn",{})
   except agent_server.JobRefused:pass
 agent_server.notify(list(jobs))
 with con() as c:
  done=exams_close._agent_results(c,jobs,wait) if jobs else {}
  # Nie während der Prüfung nachholen: noch nicht zugestellte Aufträge verwerfen, sonst verschöben sie dann neue Abgaben.
  for job in jobs.values():c.execute("UPDATE agent_jobs SET status='cancelled',error_code='cancelled',error='Prüfung hat bereits begonnen',finished_at=? WHERE id=? AND status='pending'",(int(time.time()),job))
 out=[]
 for did in ids:
  status,data=done.get(jobs.get(did),(None,{}))
  if status=="success":out.append({"id":did,"ok":True,"moved":data.get("moved",0)})
  else:out.append({"id":did,"ok":False,"error":"Gerät nicht verbunden oder Client veraltet" if did not in jobs else "Wegsichern nicht bestätigt"})
 return out
def con():
 c=sqlite3.connect(DB,timeout=BUSY_TIMEOUT,factory=Connection); c.row_factory=sqlite3.Row; c.execute("PRAGMA foreign_keys=ON")
 if SYNCHRONOUS!="FULL":c.execute("PRAGMA synchronous="+SYNCHRONOUS)
 return c
def enable_wal():
 """Write-Ahead-Log: Leser blockieren den Schreiber nicht, Schreibvorgänge brauchen weniger Datenträgerzugriffe.
 Bleibt dauerhaft in der Datenbankdatei; ältere Versionen öffnen sie unverändert (docs/PERFORMANCE_OPTIMIZATION.md).
 Standard bleibt synchronous=FULL (jede bestätigte Transaktion ist dauerhaft; wichtig, damit eine zugestellte Auftrags-ID nach einem Stromausfall nicht erneut zugestellt wird).
 SCHULLINUX_SQLITE_SYNCHRONOUS=NORMAL ist im WAL-Modus gegen Beschädigung sicher, kann aber die zuletzt bestätigten Transaktionen kosten (nur nach Prüfung auf der Zielhardware, docs/PERFORMANCE_OPTIMIZATION.md)."""
 try:
  with con() as c: return c.execute("PRAGMA journal_mode=WAL").fetchone()[0]
 except sqlite3.Error: LOG.warning("WAL nicht aktivierbar; Datenbank bleibt im bisherigen Modus"); return "unbekannt"
def backup_before_migration():
 """SQLite-Sicherung per Backup-API vor der 0.17.0-Migration (nur wenn die Datenbank schon existiert und noch nicht migriert ist)."""
 try:
  if not DB.is_file() or DB.stat().st_size==0:return
  with con() as c:
   if c.execute("SELECT 1 FROM sqlite_master WHERE name='schema_migrations'").fetchone() and c.execute("SELECT 1 FROM schema_migrations WHERE version='0.17.0-files'").fetchone():return
   target=DATA/"backups";target.mkdir(mode=0o700,parents=True,exist_ok=True);storage.backup(c,target/f"db-vor-0.17.0-{int(time.time())}.sqlite")
 except sqlite3.Error:LOG.exception("Sicherung vor der Migration fehlgeschlagen")
def init_db(recover=True):
 """recover=False (manage.py-Unterbefehle außer serve): laufende Aufträge des Dienstes bleiben unberührt."""
 DATA.mkdir(parents=True,exist_ok=True)
 enable_wal()
 backup_before_migration()
 with con() as c:
  migrate(c)
  if recover:
   agent_server.recover(c)
   tw();transfers.recover(c);exams_close.recover(c);c.commit()  # Zeilen fremder Dienstlaufkennung: running/cancelling -> unknown, nie automatische Wiederholung
   c.execute("UPDATE maintenance_runs SET status='interrupted',finished_at=? WHERE status='running'",(int(time.time()),))
   damaged=exams_close.check_archives(c,DATA/"collections")  # C17-032
  else:damaged=[]
  pw=os.getenv("SCHULLINUX_INITIAL_PASSWORD")
  if pw and not c.execute("SELECT 1 FROM users").fetchone(): c.execute("INSERT INTO users(username,password,role,created_at) VALUES(?,?,?,?)",("admin",password_hash(pw),"administrator",now()))
 for exam_id in damaged:mark_exam(exam_id,exams_close.view(exam_id))  # erst nach dem Festschreiben: eigene Verbindung
def columns(c,table): return {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
def migrate(c):
 """Nicht-destruktive Migration der 0.1-Tabellen; IDs und Nutzdaten bleiben erhalten."""
 c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
 c.executescript("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password TEXT NOT NULL,role TEXT NOT NULL DEFAULT 'lehrkraft',created_at TEXT NOT NULL DEFAULT ''); CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,created_at TEXT NOT NULL DEFAULT ''); CREATE TABLE IF NOT EXISTS devices(id INTEGER PRIMARY KEY,name TEXT NOT NULL,host TEXT UNIQUE NOT NULL,room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,enabled INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL DEFAULT ''); CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,at TEXT NOT NULL,username TEXT NOT NULL,action TEXT NOT NULL,targets TEXT NOT NULL,result TEXT NOT NULL); CREATE TABLE IF NOT EXISTS transfers(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,username TEXT NOT NULL,kind TEXT NOT NULL,filename TEXT NOT NULL,status TEXT NOT NULL,details TEXT NOT NULL);")
 dcols=columns(c,"devices")
 if "host" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN host TEXT")
 if "ip" in dcols: c.execute("UPDATE devices SET host=ip WHERE host IS NULL OR host=''" )
 first_room_import="room" in dcols and "room_id" not in dcols
 if "room_id" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN room_id INTEGER")
 if "mac" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN mac TEXT")
 if "enabled" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
 if "created_at" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
 # Die alte Textspalte devices.room wird nur beim erstmaligen Anlegen von room_id uebernommen. Danach gilt ausschliesslich room_id,
 # sonst kaemen bei jedem Dienststart geloeschte Raeume und entfernte Zuordnungen zurueck. Die Spalte selbst bleibt erhalten.
 if first_room_import:
  for row in c.execute("SELECT DISTINCT room FROM devices WHERE room IS NOT NULL AND trim(room)<>''"):
   c.execute("INSERT OR IGNORE INTO rooms(name,created_at) VALUES(?,?)",(row[0],now()))
  c.execute("UPDATE devices SET room_id=(SELECT id FROM rooms WHERE rooms.name=devices.room) WHERE room_id IS NULL AND room IS NOT NULL")
 ucols=columns(c,"users")
 legacy_without_id="id" not in ucols
 # Die reale 0.1-Datenbank verwendete name/hash statt username/password und keine numerische ID.
 if "id" not in ucols:
  c.execute("ALTER TABLE users ADD COLUMN id INTEGER")
 c.execute("UPDATE users SET id=rowid WHERE id IS NULL")
 c.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_id_unique ON users(id)")
 c.execute("CREATE TRIGGER IF NOT EXISTS users_assign_id AFTER INSERT ON users WHEN NEW.id IS NULL BEGIN UPDATE users SET id=(SELECT COALESCE(MAX(id),0)+1 FROM users) WHERE rowid=NEW.rowid; END")
 if "username" not in ucols: c.execute("ALTER TABLE users ADD COLUMN username TEXT")
 if "password" not in ucols: c.execute("ALTER TABLE users ADD COLUMN password TEXT")
 if "name" in ucols: c.execute("UPDATE users SET username=name WHERE username IS NULL OR username=''" )
 if "hash" in ucols: c.execute("UPDATE users SET password=hash WHERE password IS NULL OR password=''" )
 c.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_username_unique ON users(username)")
 if "role" not in ucols: c.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'lehrkraft'")
 c.execute("UPDATE users SET role='administrator' WHERE lower(role)='admin'")
 if "created_at" not in ucols: c.execute("ALTER TABLE users ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
 # Die alte sessions-Tabelle referenziert keine numerische Nutzer-ID; Sitzungen sind flüchtig.
 if legacy_without_id: c.execute("DROP TABLE IF EXISTS sessions")
 c.execute("CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER NOT NULL,csrf TEXT NOT NULL,expires_at INTEGER NOT NULL)")
 c.execute("CREATE TABLE IF NOT EXISTS exams(id TEXT PRIMARY KEY,title TEXT NOT NULL,username TEXT NOT NULL,status TEXT NOT NULL,started_at INTEGER NOT NULL,ends_at INTEGER NOT NULL,ended_at INTEGER,devices TEXT NOT NULL,results TEXT NOT NULL DEFAULT '{}')")
 c.execute("CREATE TABLE IF NOT EXISTS maintenance_runs(id TEXT PRIMARY KEY,device_id INTEGER NOT NULL,action TEXT NOT NULL,username TEXT NOT NULL,started_at INTEGER NOT NULL,finished_at INTEGER,status TEXT NOT NULL,result TEXT NOT NULL DEFAULT '{}')")
 c.execute("CREATE INDEX IF NOT EXISTS maintenance_runs_device ON maintenance_runs(device_id,action)")
 c.execute("CREATE TABLE IF NOT EXISTS device_selection(user_id INTEGER PRIMARY KEY,device_ids TEXT NOT NULL,updated_at INTEGER NOT NULL)")
 c.execute("CREATE TABLE IF NOT EXISTS archive_meta(id TEXT PRIMARY KEY,exam_id TEXT,status TEXT NOT NULL DEFAULT 'unbekannt',created_at INTEGER NOT NULL,downloaded_at INTEGER)")  # 0.16.0, rein additiv
 agent_server.migrate(c)
 storage.migrate(c)  # 0.17.0: Einstellungen, Löschprotokoll, Upload- und Übertragungstabellen (additiv)
 library.migrate(c);exams_close.migrate(c)  # 0.17.0: Bibliothek, Prüfungsabschluss, archive_meta.confirmed_*
 c.execute("INSERT OR REPLACE INTO schema_migrations(version,applied_at) VALUES('0.3.0',?)",(now(),))
def password_hash(pw,salt=None):
 salt=salt or secrets.token_bytes(16); return base64.b64encode(salt+hashlib.pbkdf2_hmac("sha256",pw.encode(),salt,310000)).decode()
def password_ok(pw,stored):
 """Akzeptiert aktuelle PBKDF2-Hashes sowie Hashes der FastAPI-0.1-Installation."""
 if not isinstance(stored,str) or not stored:return False
 try:
  raw=base64.b64decode(stored,validate=True)
  if len(raw)==48:return hmac.compare_digest(raw[16:],hashlib.pbkdf2_hmac("sha256",pw.encode(),raw[:16],310000))
 except (ValueError,TypeError): pass
 try:
  import bcrypt
  if stored.startswith(("$2a$","$2b$","$2y$")): return bcrypt.checkpw(pw.encode(),stored.encode())
 except (ImportError,ValueError): pass
 try:
  import crypt
  checked=crypt.crypt(pw,stored)
  return bool(checked) and hmac.compare_digest(checked,stored)
 except (ImportError,ValueError): return False
def config():
 default={"api_url":"http://127.0.0.1:11080/api/v1","key_name":"users","key_file":"/etc/veyon/keys/private/users/key"}
 try:
  loaded=json.loads(CFG.read_text())
  # Alte 0.2.0-Konfigurationen enthielten Ziel-Schema/Port und würden Clients direkt ansprechen.
  return loaded if "api_url" in loaded else default
 except (FileNotFoundError,PermissionError):
  LOG.warning("Veyon-Konfiguration %s nicht lesbar; verwende sichere Standardverbindung",CFG)
  return default
class VeyonError(RuntimeError):
 def __init__(self,message,status=None): super().__init__(message); self.status=status
class Veyon:
 linger=5  # Sekunden zwischen letztem Aufruf und Abbau; Lese-Verbindungen ohne Befehle setzen 0.
 def __init__(self,host): self.host=host; self.cfg=config(); self.uid=None
 def request(self,method,path,body=None,binary=False):
  headers={"Accept":"application/json"}; data=None if body is None else json.dumps(body).encode()
  if self.uid: headers["Connection-Uid"]=self.uid
  if data: headers["Content-Type"]="application/json"
  # Veyon 4.11.7: die zentrale WebAPI steuert das Ziel über authentication/<host>.
  ctx=None; url=f"{self.cfg.get('api_url','http://127.0.0.1:11080/api/v1').rstrip('/')}/{path}"
  try:
   with urlopen(Request(url,data=data,headers=headers,method=method),timeout=30,context=ctx) as r:
    raw=r.read(); return raw if binary else json.loads(raw or b"{}")
  except HTTPError as e: raise VeyonError(f"Veyon HTTP {e.code}: {e.read(400).decode(errors='replace')}",e.code)
  except URLError as e: raise VeyonError(f"Veyon nicht erreichbar: {e.reason}")
  except (OSError,http.client.HTTPException) as e: raise VeyonError(f"Veyon-Verbindung abgebrochen: {e.__class__.__name__}")
 def login(self):
  p=Path(self.cfg.get("key_file",f"/etc/veyon/keys/private/{self.cfg.get('key_name','default')}/key"))
  if not p.is_file(): raise RuntimeError("Veyon-Schlüsseldatei fehlt")
  credentials={"method":"0c69b301-81b4-42d6-8fae-128cdd113314","credentials":{"keyname":self.cfg.get("key_name","default"),"keydata":p.read_text()}}
  for attempt in (1,2,3):
   try: r=self.request("POST",f"authentication/{self.host}",credentials); break
   except VeyonError as e:
    # Verbindungsgrenze erreicht: noch kein Befehl gesendet, also gefahrlos wiederholbar.
    if e.status!=429 or attempt==3: raise
    time.sleep(attempt)
  self.uid=r.get("connection-uid")
  if not self.uid: raise RuntimeError("Veyon-Authentifizierung fehlgeschlagen")
  time.sleep(2)
 def close(self):
  if self.uid:
   time.sleep(self.linger)
   try: self.request("DELETE",f"authentication/{self.host}")
   except RuntimeError: pass
 def feature(self,uid,active,args): return self.request("PUT",f"feature/{uid}",{"active":active,"arguments":args})
 def action(self,name,payload):
  uid,active,args=FEATURES[name]
  if name=="nachricht": args={"text":payload.get("text","")}
  if name=="programm": args={"applications":[payload["application"]]}
  if name=="webseite": args={"websiteUrls":[payload["url"]]}
  return self.request("PUT",f"feature/{uid}",{"active":active,"arguments":args})
def image_type(raw):
 return "png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else "jpeg" if raw.startswith(b"\xff\xd8\xff") else None
def connection_limits():
 """Aufteilung der WebAPI-Verbindungen (Veyon WebAPI/ConnectionLimit, Standard 32) in (Befehle, offene Lese-Verbindungen, einmalige Abrufe). Ein Sechzehntel bleibt frei, weil eine Verbindung bis zum Ende ihres Abbaus zählt."""
 try: total=int(config().get("webapi_connection_limit",32))
 except (TypeError,ValueError): total=32
 total=max(8,min(total,512)); commands=total*5//16; extra=max(1,total//16)
 return commands,total-commands-2*extra,extra
class Limiter:
 def __init__(self): self.cond=threading.Condition(); self.used=0
 @contextmanager
 def slot(self,limit,timeout=300):
  with self.cond:
   if not self.cond.wait_for(lambda:self.used<limit,timeout): raise RuntimeError("Veyon-WebAPI ausgelastet, bitte erneut versuchen")
   self.used+=1
  try: yield
  finally:
   with self.cond: self.used-=1; self.cond.notify_all()
COMMANDS,READS=Limiter(),Limiter()  # getrennt, damit Bildabrufe keine Befehle aufhalten
def veyon(host,name=None,payload=None,screen=False):
 with COMMANDS.slot(connection_limits()[0]):
  v=Veyon(host)
  try:
   v.login(); return v.request("GET","framebuffer",binary=True) if screen else v.action(name,payload)
  finally: v.close()
def veyon_features(host,calls):
 """Mehrere Feature-Aufrufe über eine Verbindung zu einem Gerät."""
 with COMMANDS.slot(connection_limits()[0]):
  v=Veyon(host)
  try:
   v.login()
   for uid,active,args in calls: v.feature(uid,active,args)
  finally: v.close()
def read_once(host,path,binary,linger,reuse=True):
 _,held,extra=connection_limits()
 with READS.slot(extra if reuse else held+extra,timeout=20):
  v=Veyon(host); v.linger=linger
  try:
   v.login(); return v.request("GET",path,binary=binary)
  finally: v.close()
class SessionEntry:
 def __init__(self): self.lock=threading.Lock(); self.v=None; self.users=0; self.used=0.0; self.opened=0.0
class SessionPool:
 """Offene Lese-Verbindungen je Gerät für Bilder, damit nicht jeder Abruf 2 s Anmeldung kostet. Befehle laufen weiter über eigene Verbindungen. IDLE liegt unter Veyons Leerlauf-Timeout (60 s)."""
 IDLE=45; MAX_AGE=1800; PROTECT=30
 def __init__(self): self.lock=threading.Lock(); self.entries={}
 def _checkout(self,host):
  capacity=connection_limits()[1]; stale=[]; t=time.monotonic()
  with self.lock:
   for h,e in list(self.entries.items()):
    if h!=host and not e.users and t-e.used>self.IDLE: stale.append(self.entries.pop(h))
   entry=self.entries.get(host)
   if entry is None:
    if len(self.entries)>=capacity:
     idle=[(e.used,h) for h,e in self.entries.items() if not e.users and t-e.used>self.PROTECT]
     if not idle: return None,stale
     stale.append(self.entries.pop(min(idle)[1]))
    entry=self.entries[host]=SessionEntry()
   entry.users+=1
  return entry,stale
 def _checkin(self,host,entry):
  with self.lock:
   entry.users-=1
   if not entry.users and entry.v is None and self.entries.get(host) is entry: del self.entries[host]
 def _disconnect(self,entry):
  v,entry.v=entry.v,None
  if v: v.close()
 def read(self,host,path,binary=False):
  entry,stale=self._checkout(host)
  for old in stale: self._disconnect(old)
  if entry is None: return read_once(host,path,binary,0)
  try:
   with entry.lock:
    t=time.monotonic()
    if entry.v and (t-entry.used>self.IDLE or t-entry.opened>self.MAX_AGE): self._disconnect(entry)
    reused=entry.v is not None
    while True:
     try:
      if entry.v is None:
       v=Veyon(host); v.linger=0; v.login(); entry.v=v; entry.opened=time.monotonic()
      result=entry.v.request("GET",path,binary=binary); entry.used=time.monotonic(); return result
     except RuntimeError as e:
      status=getattr(e,"status",None)
      # 503: Verbindung steht, Veyon hat noch kein Bild.
      if status==503 and entry.v: entry.used=time.monotonic(); raise
      self._disconnect(entry)
      if status==401 and reused: reused=False; continue
      raise
  finally: self._checkin(host,entry)
 def drop(self,host):
  with self.lock:
   entry=self.entries.get(host)
   if not entry or entry.users: return
   del self.entries[host]
  self._disconnect(entry)
 def clear(self):
  with self.lock: entries,self.entries=list(self.entries.values()),{}
  for entry in entries: self._disconnect(entry)
SESSIONS=SessionPool()
def veyon_read(host,path,binary=False):
 if config().get("session_reuse",True) is False: return read_once(host,path,binary,5,reuse=False)
 return SESSIONS.read(host,path,binary)
def screen_image(host,preview=False):
 """Bild eines Geräts. Ohne preview_width in veyon.json bleibt es beim unveränderten Endpunkt ohne Query (auch für Vorschauen)."""
 path="framebuffer"
 try: width=int(config().get("preview_width",0)) if preview else 0
 except (TypeError,ValueError): width=0
 if 160<=width<=3840: path+=f"?format=jpeg&quality=70&width={width}"
 raw=veyon_read(host,path,binary=True); kind=image_type(raw)
 if not kind:
  SESSIONS.drop(host); raise RuntimeError("Veyon lieferte kein unterstütztes Bildformat")
 return raw,kind
def agent_images(u,devices,width,fmt,timeout=25):
 """Bildschirmbilder über die Agenten (kein Veyon). Ergebnis: ({Geräte-ID: (Bytes,Format) oder Fehlertext}, Modus, Menge der Geräte mit Agent-Fähigkeit)."""
 with con() as c:
  mode=agent_server.control_mode(c);able=agent_server.reachable(c,"screenshot") if agent_server.config() and mode!="legacy" else set()
 out={};jobs={}
 targets=[x for x in devices if x["id"] in able]
 if targets:
  batch=uuid.uuid4().hex
  with con() as c:
   c.execute("BEGIN IMMEDIATE");agent_server.sweep(c)
   for x in targets:
    try:jobs[agent_server.create_job(c,u["username"],batch,x["id"],"screenshot",{"width":width,"format":fmt})]=x["id"]
    except agent_server.JobRefused as e:out[x["id"]]=str(e)
  agent_server.notify([x["id"] for x in targets])
 deadline=time.monotonic()+timeout;pending=dict(jobs)
 while pending:
  for job in list(pending):
   shot=agent_server.take_shot(job)
   if shot:out[pending.pop(job)]=(shot[1],shot[2])
  if not pending or time.monotonic()>=deadline:break
  with con() as c:
   rows=c.execute("SELECT id,status,error FROM agent_jobs WHERE id IN (%s)"%",".join("?"*len(pending)),list(pending)).fetchall()
  for r in rows:
   if r["id"] in pending and r["status"] in ("failed","expired","cancelled","unknown"):
    shot=agent_server.take_shot(r["id"]);out[pending.pop(r["id"])]=(shot[1],shot[2]) if shot else (r["error"] or "Bildschirm nicht verfügbar")
  time.sleep(0.2)
 if pending:
  with con() as c:
   for job in pending:c.execute("UPDATE agent_jobs SET status='cancelled',error_code='timeout',error='Zeitüberschreitung',finished_at=? WHERE id=? AND status='pending'",(int(time.time()),job))
  for job,did in pending.items():
   shot=agent_server.take_shot(job);out[did]=(shot[1],shot[2]) if shot else "Zeitüberschreitung: das Gerät hat kein Bild geliefert"
 return out,mode,able
def device_action(u,devices,act,d):
 """Aktion (z. B. sperren, nachricht) für mehrere Geräte aus Prüfungsabläufen: Agent-Auftrag; Veyon nur als Rückfall und nie in agent-only."""
 with con() as c:
  mode=agent_server.control_mode(c);able=agent_server.reachable(c,agent_server.JOB_ACTIONS[JOB_MAP[act]][0]) if agent_server.config() and mode!="legacy" else set()
 items={};targets=[x for x in devices if x["id"] in able];others=[x for x in devices if x["id"] not in able]
 if targets:
  params=job_params(act,d,u);batch=uuid.uuid4().hex
  with con() as c:
   c.execute("BEGIN IMMEDIATE");agent_server.sweep(c)
   for x in targets:
    try:items[x["id"]]={"id":x["id"],"ok":None,"via":"agent","job":agent_server.create_job(c,u["username"],batch,x["id"],JOB_MAP[act],params),"status":"pending"}
    except agent_server.JobRefused as e:items[x["id"]]={"id":x["id"],"ok":False,"via":"agent","status":"rejected","code":e.code,"error":str(e)}
  agent_server.notify([x["id"] for x in targets])
 if mode=="agent-only":items.update({x["id"]:rejected(x,"agent-unsupported","Der Agent dieses Geräts ist nicht verbunden oder unterstützt diese Aktion nicht") for x in others})
 elif others:
  items.update({r["id"]:{**r,"via":"veyon"} for r in run_parallel(others,lambda x:[(FEATURES[act][0],True,{"text":d["text"]} if act=="nachricht" else {})])})
 return [items[x["id"]] for x in devices]
def run_parallel(devices,calls_for):
 results=[]
 with POOL_ACT as pool:
  futures={pool.submit(veyon_features,x["host"],calls_for(x)):x for x in devices}
  for future in as_completed(futures):
   x=futures[future]
   try:future.result();results.append({"id":x["id"],"ok":True})
   except RuntimeError as e:results.append({"id":x["id"],"ok":False,"error":str(e)})
 return results
def respond(start,status,value,headers=()):
 raw=json.dumps(value,ensure_ascii=False).encode(); start(status,[("Content-Type","application/json; charset=utf-8"),("Content-Length",str(len(raw))),("Cache-Control","no-store")]+list(headers)); return [raw]
def session_cookie(token,max_age=None):
 secure="" if os.getenv("SCHULLINUX_TEST_INSECURE_COOKIE")=="1" else "; Secure"
 age="" if max_age is None else "; Max-Age=0"
 return f"slmc_session={token}{age}; HttpOnly{secure}; SameSite=Strict; Path=/"
def trusted_proxies():
  """Adressen, deren Weiterleitungsheader (X-Real-IP) gelten: nur Nginx auf demselben Rechner (Loopback), erweiterbar über SCHULLINUX_TRUSTED_PROXIES (kommagetrennte Adressen/Netze)."""
  networks=[]
  for item in (os.getenv("SCHULLINUX_TRUSTED_PROXIES") or "127.0.0.1,::1").split(","):
    item=item.strip()
    if not item:continue
    try:networks.append(ipaddress.ip_network(item,strict=False))
    except ValueError:LOG.warning("SCHULLINUX_TRUSTED_PROXIES: ungültiger Eintrag ignoriert")
  return networks
def enroll_address(env):
  """Adresse des Clients für die Begrenzung der Registrierung: nur aus X-Real-IP und nur, wenn die Verbindung von einem vertrauenswürdigen Proxy kommt.
  Von jedem anderen Absender wird der Header ignoriert (er ließe sich beliebig fälschen). Ohne den Header (ältere Nginx-Einrichtung) bleibt es bei der Begrenzung für alle."""
  def parse(value):
   address=ipaddress.ip_address((value or "").strip().split("%")[0])
   return address.ipv4_mapped if address.version==6 and address.ipv4_mapped else address  # ::ffff:a.b.c.d zählt als a.b.c.d
  try:peer=parse(env.get("REMOTE_ADDR"))
  except ValueError:return None
  if not any(peer in network for network in trusted_proxies()):return None
  try:address=parse(env.get("HTTP_X_REAL_IP"))
  except ValueError:return None
  return str(ipaddress.ip_network(f"{address}/64",strict=False).network_address)+"/64" if address.version==6 else str(address)  # IPv6: je /64, sonst wechselt ein Angreifer die Adresse im Präfix


class UploadBody:
 """Zählt den gelesenen Anfragekörper eines Upload-Abschnitts. Wird vor dem Ende geantwortet (Offset, belegt, Status), liest drain() den Rest:
 sonst bricht Nginx beim Weiterreichen ab und der Browser sieht 502 statt der Antwort (C17-050)."""
 def __init__(self,raw,length):self.raw,self.left=raw,length
 def read(self,size):
  try:piece=self.raw.read(min(size,self.left))
  except BaseException:self.left=0;raise  # verstummter Client: nicht noch einmal auf ihn warten
  self.left=self.left-len(piece) if piece else 0
  return piece
 def drain(self,limit=64<<20):
  if self.left>limit:return
  try:
   while self.left>0:self.read(65536)
  except (OSError,ValueError):pass
def body(env):
 n=int(env.get("CONTENT_LENGTH") or 0)
 if n>200000: raise ValueError("Anfrage zu groß")
 return json.loads(env["wsgi.input"].read(n) or b"{}")
def current(env):
 jar=cookies.SimpleCookie(env.get("HTTP_COOKIE","")); token=jar.get("slmc_session")
 if not token:return None
 with con() as c:return c.execute("SELECT u.*,s.csrf FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires_at>?",(token.value,int(time.time()))).fetchone()
def protect(env,admin=False):
 u=current(env)
 if not u: raise PermissionError("Anmeldung erforderlich")
 if env.get("HTTP_X_CSRF_TOKEN")!=u["csrf"]: raise PermissionError("Ungültiger CSRF-Token")
 if admin and u["role"]!="administrator": raise PermissionError("Administratorrechte erforderlich")
 return u
def protect_read(env,admin=False):
 u=current(env)
 if not u: raise PermissionError("Anmeldung erforderlich")
 if admin and u["role"]!="administrator": raise PermissionError("Administratorrechte erforderlich")
 return u
def name(x):
 x=str(x).strip()
 if not re.fullmatch(r"[\w äöüÄÖÜß.()/-]{1,80}",x):raise ValueError("Ungültiger Name")
 return x
def host(x):
 x=str(x).strip().lower()
 if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}",x):raise ValueError("Ungültiger Hostname")
 return x
def mac_address(x):
 x=str(x or "").strip().lower().replace("-",":")
 if not x:return None
 if not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}",x):raise ValueError("Ungültige MAC-Adresse (Format 00:11:22:33:44:55)")
 return x
def wake_on_lan(mac):
 """Magic Packet per UDP-Broadcast; die Veyon-WebAPI kann das ohne MAC-Adresse nicht."""
 cfg=config();packet=b"\xff"*6+bytes.fromhex(mac.replace(":",""))*16
 try:
  target=str(ipaddress.IPv4Address(str(cfg.get("wol_broadcast","255.255.255.255"))));port=int(cfg.get("wol_port",9))
  if not 1<=port<=65535:raise ValueError
 except ValueError:raise RuntimeError("Konfiguration wol_broadcast oder wol_port ungültig")
 with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
  s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1);s.settimeout(2)
  try:s.sendto(packet,(target,port))
  except OSError as e:raise RuntimeError(f"Wake-on-LAN fehlgeschlagen: {e.strerror or e.__class__.__name__}")
def audit(u,act,ids,result):
 with con() as c:c.execute("INSERT INTO audit(at,username,action,targets,result) VALUES(?,?,?,?,?)",(now(),u["username"],act,json.dumps(ids),json.dumps(result)))
def safe_filename(value):
 value=Path(str(value)).name
 if not uploads.valid_name(value):raise ValueError("Unsicherer Dateiname")
 return value
def allowed_char(c):
 kind=unicodedata.category(c)
 return c in " ._-()+," or kind[0] in "LM" or kind=="Nd"
def submission_name(value):
 """Name einer Abgabe: auch Umlaute (NFC und NFD), aber keine Pfad-, Glob- oder Quoting-Zeichen von sftp."""
 if not 0<len(value)<=120 or value in (".","..") or not all(map(allowed_char,value)):raise ValueError("Unsicherer Dateiname")
 return value
def folder_name(value):
 """Ordnername im ZIP aus einem Gerätenamen; lehnt nie ab."""
 return "".join(c if allowed_char(c) else "_" for c in str(value))[:80].strip(" .") or "Geraet"
def printable(value):return "".join(c if c.isprintable() else "?" for c in value)[:200]
def transfer_config():
 try: return json.loads(TRANSFER_CFG.read_text())
 except FileNotFoundError: raise RuntimeError("Dateiübertragung ist nicht konfiguriert")
class SftpLost(RuntimeError):
 """Verbindung zum Gerät nicht (mehr) vorhanden; weitere Versuche sind zwecklos."""
MAX_SKIPPED=200
COMPRESSED_SUFFIXES=frozenset({".zip",".jpg",".jpeg",".png",".gif",".webp",".mp3",".mp4",".m4a",".ogg",".mkv",".webm",".pdf",".docx",".xlsx",".pptx",".odt",".ods",".odp",".gz",".7z",".xz",".bz2"})
def sftp(host,commands):
 cfg=transfer_config(); key=Path(cfg["identity_file"]); known=Path(cfg["known_hosts"])
 if not readable_file(key) or not readable_file(known):raise RuntimeError("SFTP-Schlüssel oder known_hosts fehlt oder ist für den Dienst nicht lesbar")
 args=["sftp","-q","-b","-","-i",str(key),"-oBatchMode=yes","-oStrictHostKeyChecking=yes",f"-oUserKnownHostsFile={known}",f"-oConnectTimeout={int(cfg.get('connect_timeout',10))}",f"{cfg.get('user','slmc-transfer')}@{host}"]
 # UTF-8-Locale: sonst gibt sftp Umlaute in "ls" als Oktalfolgen aus.
 try:run=subprocess.run(args,input=("\n".join(commands)+"\n").encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=int(cfg.get("timeout",60)),env={**os.environ,"LC_ALL":"C.UTF-8"})
 except subprocess.TimeoutExpired:raise SftpLost("Zeitüberschreitung") # sonst wartet jede weitere Datei erneut
 if run.returncode:raise (SftpLost if run.returncode==255 else RuntimeError)(run.stderr.decode(errors="replace")[-400:])
 return run.stdout.decode(errors="replace")
def transfer_to_device(host,local,remote="unterricht",name=None):
 # Erst unter einem Punktnamen schreiben (der Abgleich am Client ignoriert ihn), dann umbenennen: ein abgebrochener Vorgang
 # hinterlässt nie eine abgeschnittene Datei unter dem endgültigen Namen. "-rm" ignoriert Fehler (Ziel existiert noch nicht).
 name=safe_filename(name or local.name);part=f"{remote}/.part-{uuid.uuid4().hex[:12]}"
 sftp(host,[f"put {shlex.quote(str(local))} {shlex.quote(part)}",f"-rm {shlex.quote(remote+'/'+name)}",f"rename {shlex.quote(part)} {shlex.quote(remote+'/'+name)}"])
def collection_files(host):
 """(abholbare Abgaben, Namen, die nicht abgeholt werden können) aus dem SFTP-Chroot."""
 output=sftp(host,["ls -1 abgabe"]); files=set(); skipped=[]
 for line in output.split("\n"):
  line=line.rstrip("\r")
  if not line or line.startswith("sftp> "):continue  # Echo des Stapelbefehls
  filename=line.rsplit("/",1)[-1]
  if filename.startswith("."):continue  # Punktdateien (z. B. .manifest.json, .part-*) sind keine Abgaben
  try:files.add(submission_name(filename))
  except ValueError:
   LOG.warning("Ignoriere unsicheren SFTP-Dateinamen von %s: %r",host,line);skipped.append(printable(filename or line))
 if len(skipped)>MAX_SKIPPED:skipped[MAX_SKIPPED:]=[f"… und {len(skipped)-MAX_SKIPPED} weitere"]
 return sorted(files),skipped
def sftp_submission_size(host,filename):
 """Dateigröße vor dem Abruf aus dem Chroot bestimmen. Ein übergroßes Schülerobjekt
 wird so nie vollständig auf den Server kopiert. Nicht eindeutig lesbare Antworten
 werden abgelehnt (fail closed), statt die Größenbegrenzung zu umgehen."""
 output=sftp(host,[f"ls -ln {shlex.quote('abgabe/'+filename)}"])
 for line in output.split("\n"):
  line=line.rstrip("\r")
  if not line or line.startswith("sftp> "):continue
  # OpenSSH-sftp: mode links uid gid size date time-or-year name. Die Linkanzahl kennt SFTP nicht, neuere Versionen geben dort "?" aus (C17-049).
  match=re.match(r"^[bcdlps-][rwxStTs-]{9}\s+(?:\d+|\?)\s+\d+\s+\d+\s+(\d+)\s+",line)
  if match:return int(match.group(1))
 raise ValueError("Dateigröße vor dem Abruf nicht feststellbar")
def collect_from_device(device,target):
 """(geholte (Name, Pfad), übersprungene Namen, Fehler); ein Fehler verwirft nur die betroffene Datei."""
 files,skipped=collection_files(device["host"]); received=[]; failed=[]
 for number,filename in enumerate(files):
  local=target/f"{device['id']}-{number}"  # lokal ohne Schülernamen: 120 Zeichen können 255 Bytes übersteigen
  try:
   if sftp_submission_size(device["host"],filename)>MAX_UPLOAD:
    raise ValueError(f"Datei größer als {MAX_UPLOAD//2**20} MB, vor dem Abruf verworfen")
   sftp(device["host"],[f"get {shlex.quote('abgabe/'+filename)} {shlex.quote(str(local))}"])
   os.chmod(local,0o600)  # sftp übernimmt die Rechte des Originals, auch ohne Leserecht
   if local.stat().st_size>MAX_UPLOAD:
    local.unlink(missing_ok=True);raise ValueError(f"Datei größer als {MAX_UPLOAD//2**20} MB, verworfen")  # Schutz gegen Größenwechsel zwischen Vorabprüfung und get
   received.append((filename,local))
  except Exception as e:
   LOG.warning("Abgabe %r von %s nicht abgeholt: %s",filename,device["host"],e)
   failed.append(f"{filename}: {str(e).strip()}")
   if isinstance(e,SftpLost):
    failed+=[f"{x}: nicht mehr abgerufen" for x in files[number+1:]];break
 return received,skipped,failed
def sync_directory(path):
 fd=os.open(path,os.O_RDONLY)
 try:os.fsync(fd)
 finally:os.close(fd)
def save_upload(env):
 user=protect(env); length=int(env.get("CONTENT_LENGTH") or 0)
 if length<1 or length>MAX_UPLOAD:raise ValueError("Dateigröße ungültig")
 filename=safe_filename(env.get("HTTP_X_FILENAME","")); directory=DATA/"uploads";directory.mkdir(mode=0o700,parents=True,exist_ok=True)
 ensure_free_space(directory,length);tw()
 with con() as c:session=uploads.begin_inline(c,user["id"],user["username"],filename,length)  # gleiche Reservierung wie die Abschnitts-Uploads (507/413)
 target=directory/f"{uuid.uuid4().hex}-{filename}";remaining=length;expected=env.get("HTTP_X_CONTENT_SHA256","").lower();digest=hashlib.sha256();ok=False
 try:
  with transfer_lane("upload"),target.open("xb") as out:
   while remaining:
    chunk=env["wsgi.input"].read(min(65536,remaining))
    if not chunk:raise ValueError("Unvollständiger Upload")
    out.write(chunk);digest.update(chunk);remaining-=len(chunk)
   out.flush();os.fsync(out.fileno());sync_directory(directory)  # erst dauerhaft, dann als übernommen gebucht
  if expected and expected!=digest.hexdigest():raise ValueError("Prüfsumme stimmt nicht überein; Datei verworfen")  # nie als Erfolg behandeln
  ok=True
 except BaseException:
  target.unlink(missing_ok=True);raise
 finally:
  with con() as c:uploads.end_inline(c,session,ok)
 os.chmod(target,0o600);return user,target,filename
def device_ids(value):
 if not isinstance(value,list) or not value or len(value)>100: raise ValueError("Empfängerauswahl ungültig")
 try: ids=[int(x) for x in value]
 except (TypeError,ValueError): raise ValueError("Empfängerauswahl ungültig")
 if any(x<1 for x in ids): raise ValueError("Empfängerauswahl ungültig")
 return list(dict.fromkeys(ids))
def selected_devices(ids):
 with con() as c:return [dict(x) for x in c.execute("SELECT id,name,host FROM devices WHERE id IN (%s) AND enabled=1"%",".join("?"*len(ids)),ids)]
def stored_selection(user_id):
 """Gemeinsame Geräteauswahl der Lehrkraft. Sie verfällt wie eine Sitzung, damit keine Auswahl vom Vortag wirkt."""
 with con() as c:
  row=c.execute("SELECT device_ids FROM device_selection WHERE user_id=? AND updated_at>?",(user_id,int(time.time())-TTL)).fetchone()
  if not row:return []
  known={r[0] for r in c.execute("SELECT id FROM devices")}
 return [x for x in json.loads(row[0]) if x in known]
def forget_device(c,device_id):
 """SQLite vergibt die ID eines gelöschten Geräts erneut: Agent und gespeicherte Auswahlen dürfen nicht übergehen."""
 agent_server.forget(c,device_id)
 for user_id,value in c.execute("SELECT user_id,device_ids FROM device_selection").fetchall():
  ids=json.loads(value)
  if device_id in ids:c.execute("UPDATE device_selection SET device_ids=? WHERE user_id=?",(json.dumps([x for x in ids if x!=device_id]),user_id))
MIN_FREE=500*1024*1024  # Mindestreserve beim Einsammeln und Hochladen (0.16.0)
def ensure_free_space(path,expected=0):
 """Fehler statt halbvolle Platte: frei muss mindestens max(500 MB, 2 x erwartete Größe) sein."""
 need=max(MIN_FREE,2*int(expected));free=shutil.disk_usage(path).free
 if free<need:raise NoSpace(f"Zu wenig freier Speicherplatz auf dem Server ({free//2**20} MB frei, mindestens {need//2**20} MB nötig)")
# ---- Prüfungsabschluss: Manifest des Clients (.manifest.json im Abgabeverzeichnis), siehe docs/API_VERTRAG_PRUEFUNGSABSCHLUSS.md ----
COLLECT_CONTEXT=threading.local()  # exam={"id","since"}: gesetzt von finish_exam, damit collect_archive(user,devices) unverändert bleibt
MANIFEST_NAME=".manifest.json";MANIFEST_WAIT=90;MANIFEST_POLL=5;MANIFEST_MISSING_GRACE=15;MANIFEST_SKEW=5;MANIFEST_MAX=2*1024*1024;MANIFEST_FILES=10000
MANIFEST_SLEEP=time.sleep
class ManifestError(ValueError):pass
def parse_manifest(raw):
 try:m=json.loads(raw)
 except ValueError:raise ManifestError("Manifest ist kein gültiges JSON")
 if not isinstance(m,dict) or m.get("version")!=1 or type(m.get("complete")) is not bool or isinstance(m.get("written_at"),bool) or not isinstance(m.get("written_at"),(int,float)) or not isinstance(m.get("files"),list) or len(m["files"])>MANIFEST_FILES:raise ManifestError("Manifest hat ein unbekanntes Format")
 seen={};
 for f in m["files"]:
  if not isinstance(f,dict) or not isinstance(f.get("name"),str) or type(f.get("size")) is not int or f["size"]<0 or not isinstance(f.get("sha256"),str) or not re.fullmatch(r"[0-9a-fA-F]{64}",f["sha256"]):raise ManifestError("Manifest enthält einen ungültigen Dateieintrag")
  key=unicodedata.normalize("NFC",f["name"])
  if key in seen:raise ManifestError("Manifest enthält einen Namen doppelt")
  seen[key]=(f["size"],f["sha256"].lower())
 reset=m.get("reset_at") # fehlt bei älteren Clients; dann ist ein Profilreset nicht ausschließbar (C17-024)
 if reset is not None and (type(reset) is not int or reset<0):raise ManifestError("Manifest hat ein unbekanntes Format")
 return {"written_at":m["written_at"],"complete":m["complete"],"files":seen,"reset_at":reset}
def fetch_manifest(host,work,device_id):
 """Manifest laden: None, wenn es nicht existiert (alter Client); andere Fehler werden weitergereicht."""
 local=work/f"{device_id}-manifest"
 try:sftp(host,[f"get {shlex.quote('abgabe/'+MANIFEST_NAME)} {shlex.quote(str(local))}"])
 except SftpLost:raise
 except RuntimeError as e:
  if re.search(r"not found|no such file",str(e),re.I):return None
  raise
 try:
  if local.stat().st_size>MANIFEST_MAX:raise ManifestError("Manifest ist zu groß")
  return parse_manifest(local.read_bytes())
 finally:local.unlink(missing_ok=True)
def fetch_manifest_raw(host,work,device_id):
 """Manifest-Bytes (für Hash und Abschluss-ID); None, wenn nicht vorhanden. Gleiche Grenzen wie fetch_manifest."""
 local=work/f"{device_id}-manifest-raw"
 try:sftp(host,[f"get {shlex.quote('abgabe/'+MANIFEST_NAME)} {shlex.quote(str(local))}"])
 except SftpLost:raise
 except RuntimeError as e:
  if re.search(r"not found|no such file",str(e),re.I):return None
  raise
 try:
  if local.stat().st_size>MANIFEST_MAX:raise ManifestError("Manifest ist zu groß")
  return local.read_bytes()
 finally:local.unlink(missing_ok=True)
def gather_manifests(devices,work,ctx):
 """Manifeste aller Geräte rundenweise und parallel abfragen, mit EINER gemeinsamen Frist (MANIFEST_WAIT ab Beginn) statt je Gerät.
 Ergebnis {Geräte-ID: (Manifest|None, Zustand, Probleme)}; Zustand: complete | unvollstaendig | veraltet | fehlt | ungueltig | fehler."""
 t0=time.monotonic();deadline=t0+MANIFEST_WAIT;last={};final={};pending={x["id"]:x for x in devices}
 def one(device):
  try:return device["id"],fetch_manifest(device["host"],work,device["id"]),None
  except ManifestError as e:return device["id"],None,("ungueltig",str(e))
  except Exception as e:return device["id"],None,("fehler",f"Manifest nicht lesbar: {printable(str(e))}")
 while pending:
  with ThreadPoolExecutor(max_workers=min(16,len(pending))) as pool:answers=list(pool.map(one,list(pending.values())))
  for did,m,err in answers:
   if err:final[did]=(None,err[0],[err[1]]);pending.pop(did,None);continue
   if m is not None:last[did]=m
   fresh=did in last and last[did]["written_at"]>=ctx["since"]-MANIFEST_SKEW
   if m is not None and fresh and m["complete"]:final[did]=(m,"complete",[]);pending.pop(did,None)
  now=time.monotonic()
  for did in list(pending):  # Geräte ganz ohne Manifest geben nach der Karenzzeit auf (älterer Client)
   if did not in last and now>=min(deadline,t0+MANIFEST_MISSING_GRACE):final[did]=(None,"fehlt",[]);pending.pop(did)
  if not pending or now>=deadline:break
  MANIFEST_SLEEP(min(MANIFEST_POLL,deadline-now))
 for did in pending:
  m=last[did];fresh=m["written_at"]>=ctx["since"]-MANIFEST_SKEW;final[did]=(m,"unvollstaendig" if fresh else "veraltet",[])
 return final
def file_sha256(path):
 h=hashlib.sha256()
 with open(path,"rb") as f:
  for chunk in iter(lambda:f.read(1<<20),b""):h.update(chunk)
 return h.hexdigest()
def verify_manifest(manifest,state,received,failed,problems):
 """Prüfergebnis je Gerät: ok | unvollstaendig | unverifiziert | fehler. 'ok' nur bei frischem, vollständigem und übereinstimmendem Manifest."""
 mismatches=[];unlisted=0;checked=0
 if manifest is not None and state in ("complete","unvollstaendig"):
  local={unicodedata.normalize("NFC",n):p for n,p in received}
  for name,(size,digest) in manifest["files"].items():
   path=local.get(name)
   if path is None:mismatches.append(f"{name}: fehlt");continue
   checked+=1
   try:
    if path.stat().st_size!=size:mismatches.append(f"{name}: Größe weicht ab")
    elif file_sha256(path)!=digest:mismatches.append(f"{name}: Prüfsumme weicht ab")
   except OSError:mismatches.append(f"{name}: nicht lesbar")
  unlisted=sum(1 for n in local if n not in manifest["files"])
 if failed:status="fehler";problems.extend(failed[:5])
 elif state in ("ungueltig","fehler"):status="fehler"
 elif state=="fehlt":status="unverifiziert";problems.append("Kein Manifest vorhanden (älterer Client oder Profilreset): Vollständigkeit nicht prüfbar. Nach einem Profilreset liegen die Abgaben gesichert auf dem Gerät (schulprofil zurueckholen)")
 elif state=="veraltet":status="unvollstaendig";problems.append("Manifest wurde nach dem Prüfungsende nicht erneuert")
 elif mismatches and state=="complete":status="fehler"
 elif state=="unvollstaendig":status="unvollstaendig";problems.append("Client meldet die Synchronisation als nicht abgeschlossen")
 elif unlisted:status="unverifiziert";problems.append(f"{unlisted} Datei(en) nicht im Manifest aufgeführt")
 else:status="ok"
 problems.extend(mismatches[:20])
 summary={"ok":"Vollständig und geprüft","fehler":"Fehler beim Abholen oder Prüfen","unvollstaendig":"Unvollständig","unverifiziert":"Nicht verifizierbar"}[status]
 return {"status":status,"manifest":state,"complete":None if manifest is None else manifest["complete"],"checked":checked,"unlisted":unlisted,"problems":problems[:25],"summary":summary}
def collect_verified(device,target,fetched):
 """Wie collect_from_device, plus Manifestprüfung (fetched = Ergebnis von gather_manifests); was gesammelt werden konnte, wird immer gesichert."""
 manifest,state,problems=fetched[0],fetched[1],list(fetched[2])
 received,skipped,failed=collect_from_device(device,target)
 return received,skipped,failed,verify_manifest(manifest,state,received,failed,problems)
VERIFY_ORDER=("fehler","unvollstaendig","unverifiziert","ok")
def collection_summary(results):
 """Gesamtergebnis = schlechtestes Geräteergebnis; Geräte ohne Prüfung (kein Status) zählen als Fehler."""
 counts={k:0 for k in VERIFY_ORDER}
 for x in results:counts[x.get("status") if x.get("status") in counts else "fehler"]+=1
 return {"status":next((k for k in VERIFY_ORDER if counts[k]),"ok"),"counts":counts}
def collect_archive(user,devices):
 with transfer_lane("zip"):return _collect_archive(user,devices)
def _collect_archive(user,devices):
 job=uuid.uuid4().hex; ctx=getattr(COLLECT_CONTEXT,"exam",None); work=DATA/"collections"/job;work.mkdir(mode=0o700,parents=True,exist_ok=False);results=[];received={}
 archive=DATA/"collections"/f"{job}.zip"; partial=DATA/"collections"/f"{job}.zip.part"
 try:
  ensure_free_space(work)
  fetched=gather_manifests(devices,work,ctx) if ctx else {}  # eine gemeinsame Wartefrist für alle Geräte, vor dem Abholen
  with POOL_FILES as pool:
   futures={(pool.submit(collect_verified,x,work,fetched[x["id"]]) if ctx else pool.submit(collect_from_device,x,work)):x for x in devices}
   for future in as_completed(futures):
    device=futures[future];entry={"id":device["id"],"name":device["name"],"ok":False,"files":[],"skipped":[]};results.append(entry)
    if ctx:entry["status"]="fehler"
    try:
     outcome=future.result();files,entry["skipped"],failed=outcome[:3];received[device["id"]]=files
     entry["ok"]=not failed;entry["files"]=[x[0] for x in files]
     if failed:entry["error"]=f"{len(failed)} Datei(en) nicht abgeholt: "+"; ".join(failed)[:600]
     if len(outcome)>3:
      check=outcome[3];entry["verification"]=check;entry["status"]=check["status"];entry["ok"]=check["status"]=="ok"
      if not entry["ok"] and "error" not in entry:entry["error"]=(check["summary"]+": "+"; ".join(check["problems"]))[:600]
    except Exception as e:
     LOG.warning("Abgabeabruf von %s fehlgeschlagen: %s",device["host"],e);entry["error"]=str(e)
  ensure_free_space(work,sum(p.stat().st_size for files in received.values() for _,p in files if p.exists()))
  # Erst das vollständige Archiv bekommt den Namen; jeder Fehler beim Schreiben bricht den Auftrag ab.
  # Stufe 1 und ohne erneutes Packen bereits komprimierter Formate: deutlich weniger CPU, kaum größere Archive (0.16.0).
  with zipfile.ZipFile(partial,"w",zipfile.ZIP_DEFLATED,compresslevel=1) as z:
   for result in results:
    for filename,source in received.get(result["id"],[]):
     z.write(source,f"{folder_name(result['name'])}-{result['id']}/{filename}",compress_type=zipfile.ZIP_STORED if Path(filename).suffix.lower() in COMPRESSED_SUFFIXES else None)
  os.chmod(partial,0o600);storage.publish(partial,archive)
 finally:
  partial.unlink(missing_ok=True);shutil.rmtree(work,ignore_errors=True)
 overall=collection_summary(results)["status"] if ctx else None
 archive_status="vollstaendig" if overall in (None,"ok") else "teilweise" if overall in ("fehler","unvollstaendig") else "unverifiziert"
 with con() as c:
  c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)",(job,now(),user["username"],"collect","abgaben.zip","completed" if archive_status=="vollstaendig" else "partial",json.dumps(results)))
  c.execute("INSERT OR REPLACE INTO archive_meta(id,exam_id,status,created_at,downloaded_at) VALUES(?,?,?,?,NULL)",(job,ctx["id"] if ctx else None,archive_status,int(time.time())))
 return job,results
# ---- Aufbewahrung (0.16.0): Fristen, Löschlauf, Ablaufliste ----
RETENTION_KEYS=("uploads_days","collections_days","exams_days");RETENTION_DEFAULTS={"uploads_days":30,"collections_days":30,"exams_days":90}
RETENTION_MIN,RETENTION_MAX,RETENTION_WARN_DAYS,RETENTION_INTERVAL,LEFTOVER_AGE=1,3650,7,86400,86400
ARCHIVE_RE=re.compile(r"[0-9a-f]{32}\.zip");LEFTOVER_RE=re.compile(r"[0-9a-f]{32}(\.zip\.part)?")
def retention_config(c):
 values={}
 for key,default in RETENTION_DEFAULTS.items():
  try:v=int(agent_server.get_setting(c,"retention_"+key,default))
  except (TypeError,ValueError):v=default
  values[key]=v if RETENTION_MIN<=v<=RETENTION_MAX else default
 return values
def retention_validate(d):
 """Nur bekannte Schlüssel, ganze Zahlen von 1 bis 3650 Tagen; mindestens ein Wert."""
 if not isinstance(d,dict):raise ValueError("Aufbewahrungsfristen ungültig")
 unknown=set(d)-set(RETENTION_KEYS)
 if unknown or not d:raise ValueError("Erlaubt sind: "+", ".join(RETENTION_KEYS))
 for k,v in d.items():
  if type(v) is not int or not RETENTION_MIN<=v<=RETENTION_MAX:raise ValueError(f"{k}: ganze Zahl von {RETENTION_MIN} bis {RETENTION_MAX} Tagen erforderlich")
 return dict(d)
def retention_save(c,d,username):
 for k,v in retention_validate(d).items():agent_server.set_setting(c,"retention_"+k,str(v),username)
 return retention_config(c)
def retention_status(c):
 try:last=json.loads(agent_server.get_setting(c,"retention_last_result","null"))
 except ValueError:last=None
 return {**retention_config(c),"defaults":dict(RETENTION_DEFAULTS),"min_days":RETENTION_MIN,"max_days":RETENTION_MAX,"warn_days":RETENTION_WARN_DAYS,"last_run":int(agent_server.get_setting(c,"retention_last_run","0") or 0) or None,"last_result":last}
def mark_downloaded(archive_id):
 with con() as c:
  c.execute("INSERT OR IGNORE INTO archive_meta(id,exam_id,status,created_at,downloaded_at) VALUES(?,NULL,'unbekannt',?,NULL)",(archive_id,int(time.time())))
  c.execute("UPDATE archive_meta SET downloaded_at=? WHERE id=? AND downloaded_at IS NULL",(int(time.time()),archive_id))
class Tracked:
 """Antwort-Iterator, der nach vollständigem Senden einen Callback ausführt (Download-Vermerk)."""
 def __init__(self,body,done):self.body,self.done=body,done
 def __iter__(self):
  for chunk in self.body:yield chunk
  self.done()
 def close(self):
  close=getattr(self.body,"close",None)
  if close:close()
def download_tracked(start,path,filename,env,archive_id):
 """download() plus Vermerk 'heruntergeladen' bei vollständiger Auslieferung (200 oder Range bis zum Ende)."""
 seen=[]
 def wrapped(status,headers):seen.append((status,dict(headers)));return start(status,headers)
 body=download(wrapped,path,filename,env);status,headers=seen[0]
 if status.startswith("200"):full=True
 else:
  m=re.fullmatch(r"bytes 0-(\d+)/(\d+)",headers.get("Content-Range",""))
  full=status.startswith("206") and bool(m) and int(m[1])+1==int(m[2])  # nur Byte 0 bis Dateiende
 if not full:return body
 if headers.get("Content-Length") is None:mark_downloaded(archive_id);return body  # Nginx liefert aus: Auslieferung nicht beobachtbar
 return Tracked(body,lambda:mark_downloaded(archive_id))
def retention_items(c,now_ts):
 """Alle löschbaren Elemente in DATA/uploads und DATA/collections (nur reguläre Dateien/Ordner, nie Symlinks)."""
 cfg=retention_config(c);day=86400;items=[]
 exam_of={r["id"]:r["exam_id"] for r in c.execute("SELECT id,exam_id FROM archive_meta WHERE exam_id IS NOT NULL")}
 running=set();running_files=set()
 for r in c.execute("SELECT id,status,results FROM exams"):
  try:end=json.loads(r["results"]).get("end",{}).get("collection",{}).get("id")
  except (ValueError,AttributeError):end=None
  if end:exam_of.setdefault(end,r["id"])
  if r["status"]=="running":
   running.add(r["id"])
   try:running_files|=set(json.loads(r["results"]).get("start",{}).get("files",[]))
   except (ValueError,AttributeError):pass
 meta={r["id"]:r for r in c.execute("SELECT * FROM archive_meta")}
 confirmed_ids={r[0] for r in c.execute("SELECT archive_id FROM archive_confirm")}
 owners={r["id"]:r["username"] for r in c.execute("SELECT id,username FROM transfers WHERE kind='collect'")}
 def scan(root):
  if root.is_symlink() or not root.is_dir():return []
  with os.scandir(root) as it:return list(it)
 for e in scan(DATA/"uploads"):
  if uploads.valid_file_id(e.name) and e.is_file(follow_symlinks=False):
   st=e.stat(follow_symlinks=False)
   items.append({"id":e.name,"category":"uploads","kind":"upload","path":Path(e.path),"size":st.st_size,"created":int(st.st_mtime),"expires_at":int(st.st_mtime)+cfg["uploads_days"]*day,"exam_id":None,"owner":None,"downloaded":False,"protected":"laufende_pruefung" if e.name.split("-",1)[1] in running_files else None})
 for e in scan(DATA/"collections"):
  if not LEFTOVER_RE.fullmatch(e.name) and not ARCHIVE_RE.fullmatch(e.name):continue
  if e.is_symlink():continue
  st=e.stat(follow_symlinks=False)
  if ARCHIVE_RE.fullmatch(e.name) and e.is_file(follow_symlinks=False):
   aid=e.name[:-4];exam=exam_of.get(aid);m=meta.get(aid)
   items.append({"id":aid,"category":"exams" if exam else "collections","kind":"archive","path":Path(e.path),"size":st.st_size,"created":int(st.st_mtime),"expires_at":int(st.st_mtime)+cfg["exams_days" if exam else "collections_days"]*day,"exam_id":exam,"owner":owners.get(aid),"status":m["status"] if m else None,"downloaded":bool(m and m["downloaded_at"]),"confirmed":aid in confirmed_ids,"secured":exams_close.exam_secured(c,exam) if exam else True,"protected":"laufende_pruefung" if exam in running else None})
  elif LEFTOVER_RE.fullmatch(e.name) and (e.is_dir(follow_symlinks=False) or e.is_file(follow_symlinks=False)):
   items.append({"id":e.name,"category":"collections","kind":"leftover","path":Path(e.path),"size":0,"created":int(st.st_mtime),"expires_at":int(st.st_mtime)+LEFTOVER_AGE,"exam_id":None,"owner":None,"downloaded":True,"protected":None})
 return items
def open_transfer_jobs():
 with con() as c:return transfers.open_jobs(c)
def retention_run(dry_run=False,now_ts=None,actor="system"):
 """Löscht abgelaufene Elemente. Prüfungsabgaben nur nach mindestens einem Download; laufende Prüfungen/Übertragungen bleiben unberührt."""
 now_ts=int(time.time()) if now_ts is None else now_ts
 result={"dry_run":dry_run,"deleted":{k:0 for k in ("uploads","collections","exams")},"bytes":{k:0 for k in ("uploads","collections","exams")},"unsecured_overdue":[],"protected":0,"errors":0,"deferred":False}
 DATA.mkdir(parents=True,exist_ok=True)
 with open(DATA/".retention.lock","a") as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except OSError:result["deferred"]="läuft bereits";return result
  with EXAM_LOCK:busy=bool(EXAM_STARTING)
  with con() as c:busy=busy or exams_close.open_exists(c)
  if busy or transfers.active() or tw() and open_transfer_jobs():result["deferred"]="Prüfung oder Übertragung läuft";return result
  try:tlock=open(DATA/".transfer.lock","a");fcntl.flock(tlock,fcntl.LOCK_EX|fcntl.LOCK_NB)  # gehalten bis zum Ende des Laufs
  except OSError:result["deferred"]="Übertragung in einem anderen Prozess läuft";return result
  with con() as c:items=retention_items(c,now_ts)
  for it in items:
   if it["expires_at"]>now_ts:continue
   if it["protected"]:result["protected"]+=1;continue
   if it["category"]=="exams" and not (it["confirmed"] and it["secured"]):  # nur nach ausdrücklicher Bestätigung der Lehrkraft UND vollständiger Sicherung; ein Download zählt nie
    result["unsecured_overdue"].append({"id":it["id"],"exam":it["exam_id"],"status":it.get("status"),"expired_at":it["expires_at"],"confirmed":it["confirmed"],"message":"nicht bestätigt oder unvollständig gesichert, Ablauf überschritten"});continue
   if dry_run:result["deleted"][it["category"]]+=1;result["bytes"][it["category"]]+=it["size"];continue
   try:
    path=it["path"]
    if path.is_symlink():continue
    if path.is_dir():shutil.rmtree(path)
    else:os.unlink(path)
    result["deleted"][it["category"]]+=1;result["bytes"][it["category"]]+=it["size"]
   except FileNotFoundError:pass
   except OSError as e:result["errors"]+=1;LOG.warning("Aufbewahrung: %s nicht gelöscht: %s",it["kind"],e.__class__.__name__)
  try:
   with con() as c:
    for category,n in result["deleted"].items():
     if n:storage.log_deletion(c,actor,category,"",n,result["bytes"][category],"retention" if actor=="system" else "admin",dry_run)
  except sqlite3.Error:LOG.warning("Löschprotokoll nicht geschrieben")
  if not dry_run:
   user={"username":actor}
   for category,n in result["deleted"].items():
    if n:audit(user,"aufbewahrung_loeschung",[],{"category":category,"count":n,"bytes":result["bytes"][category]})
   if result["unsecured_overdue"]:audit(user,"aufbewahrung_ungesichert",[],{"count":len(result["unsecured_overdue"])})
 return result
def retention_tick(now_ts=None):
 """Einmal täglich aus dem Hintergrundthread. Die erste Ausführung nach der Aktualisierung folgt 24 h nach dem ersten Start."""
 now_ts=int(time.time()) if now_ts is None else now_ts
 with con() as c:
  last=agent_server.get_setting(c,"retention_last_run",None)
  if last is None:agent_server.set_setting(c,"retention_last_run",str(now_ts),"system");return None
 if now_ts-int(last or 0)<RETENTION_INTERVAL:return None
 try:result=retention_run(now_ts=now_ts)
 except Exception:
  with con() as c:agent_server.set_setting(c,"retention_last_run",str(now_ts-RETENTION_INTERVAL+3600),"system")  # Wiederholung in einer Stunde
  raise
 if not result["deferred"]:
  with con() as c:
   agent_server.set_setting(c,"retention_last_run",str(now_ts),"system")
   agent_server.set_setting(c,"retention_last_result",json.dumps({"at":now_ts,"deleted":result["deleted"],"unsecured_overdue":len(result["unsecured_overdue"]),"errors":result["errors"]}),"system")
 return result
def retention_expiring(user,now_ts=None):
 """Elemente, die in den nächsten RETENTION_WARN_DAYS Tagen ablaufen oder bereits abgelaufen, aber noch vorhanden sind."""
 now_ts=int(time.time()) if now_ts is None else now_ts;limit=now_ts+RETENTION_WARN_DAYS*86400;admin=user["role"]=="administrator";out=[]
 with con() as c:items=retention_items(c,now_ts);titles={r["id"]:r["title"] for r in c.execute("SELECT id,title FROM exams")}
 for it in items:
  if it["kind"]=="leftover" or it["expires_at"]>limit:continue
  if it["kind"]=="upload" and not admin:continue
  if it["kind"]=="archive" and not admin and it["owner"]!=user["username"]:continue
  secured=it["downloaded"] if it["category"]=="exams" else None
  out.append({"id":it["id"],"category":it["category"],"kind":it["kind"],"size":it["size"],"expires_at":it["expires_at"],"expired":it["expires_at"]<=now_ts,"exam":it["exam_id"],"exam_title":titles.get(it["exam_id"]),"archive_status":it.get("status"),"downloaded":it["downloaded"] if it["kind"]=="archive" else None,
   "blocked_until_downloaded":bool(it["category"]=="exams" and not (it.get("confirmed") and it.get("secured"))),"confirmed":it.get("confirmed"),"secured":it.get("secured"),"download":f"/api/files/collections/{it['id']}.zip" if it["kind"]=="archive" else None})
 return sorted(out,key=lambda x:x["expires_at"])
def library_source(ref):
 """Bibliotheksversion 'Material:Version' als lokale Quelle; Pfad-Containment, Größe und SHA-256 werden vor dem Senden geprüft."""
 item,_,version=ref.partition(":")
 with con() as c:row=c.execute("SELECT v.path,v.size,v.sha256,v.filename FROM library_versions v JOIN library_items i ON i.id=v.item_id WHERE v.item_id=? AND v.version=? AND v.deleted_at IS NULL AND i.deleted_at IS NULL",(item,int(version))).fetchone()
 if not row:raise ValueError("Material nicht gefunden")
 local=Path(library._resolve(row["path"]))
 if not local.is_file() or local.is_symlink() or local.stat().st_size!=row["size"] or file_sha256(local)!=row["sha256"]:raise ValueError("Material stimmt nicht mit der Bibliothek überein")
 return local,row["filename"],row["size"],row["sha256"]
def exec_distribute(job,items,ctl):
 """Ausführer der Warteschlange (eigener Thread je Platz): je Gerät Teilauftrag, Abbruch nur an Teilauftragsgrenzen. Größe + SHA-256 per Rücklesen im Chroot geprüft."""
 owner={"username":job["owner_name"]};fname=None
 if items[0]["source_kind"]=="library":local,fname,size,sha=library_source(items[0]["source_ref"]);fname=uploads.clean_name(fname);results=[]  # Bibliotheksnamen dürfen Zeichen tragen, die sftp nicht bekommt
 else:
  file_id=items[0]["source_ref"];root=(DATA/"uploads").resolve();local=(root/file_id).resolve()
  if not uploads.valid_file_id(file_id) or root not in local.parents or local.is_symlink() or not local.is_file():raise ValueError("Upload nicht gefunden")
  size=local.stat().st_size;sha=file_sha256(local);results=[]
  fname=safe_filename(local.name.split("-",1)[1])  # der Speichername trägt einen Code; das Gerät bekommt den Namen der Datei (C17-036)
 def one(item):
  if ctl.cancelled():return None  # bleibt pending und wird als abgebrochen abgeschlossen
  device=next(iter(selected_devices([item["device_id"]] if item["device_id"] else [])),None)
  ctl.start_item(item["seq"])
  if not device:ctl.finish_item(item["seq"],"failed",error_code="device_gone",error="Gerät nicht mehr aktiv");return {"id":item["device_id"],"ok":False,"error":"Gerät nicht mehr aktiv"}
  try:
   transfer_to_device(device["host"],local,name=fname);state,check=remote_check(device["host"],fname or local.name,size,sha)
   ctl.finish_item(item["seq"],state,size if state=="ok" else 0,size,sha,check,"" if state=="ok" else "mismatch","" if state=="ok" else "Größe oder Prüfsumme am Gerät weicht ab")
   return {"id":device["id"],"ok":state=="ok"}
  except Exception as e:
   ctl.finish_item(item["seq"],"failed",error_code="sftp",error=str(e));return {"id":device["id"],"ok":False,"error":str(e)}
 with ThreadPoolExecutor(max_workers=min(4,len(items)),thread_name_prefix="sl-verteilen") as pool:results=[x for x in pool.map(one,items) if x]
 job_id=uuid.uuid4().hex
 with con() as c:c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)",(job_id,now(),owner["username"],"distribute",safe_filename(fname or local.name.split("-",1)[1]),"completed",json.dumps(results)))
 audit(owner,"dateiverteilung",[x["device_id"] for x in items],results)
def remote_check(host,name,size,sha):
 """('ok'|'mismatch', Prüfung): liest die Datei im Chroot zurück; ist sie dort schon vom Gerät abgeholt, bleibt ok nur 'unverifiziert' (nie fälschlich bestätigt)."""
 work=Path(tempfile.mkdtemp(dir=DATA,prefix=".verify-"));copy=work/"copy"
 try:
  try:sftp(host,[f"get {shlex.quote('unterricht/'+safe_filename(name))} {shlex.quote(str(copy))}"])
  except Exception:return "ok","unverifiziert"
  if not copy.is_file() or copy.is_symlink():return "ok","unverifiziert"
  return ("ok","size+sha256") if copy.stat().st_size==size and file_sha256(copy)==sha else ("mismatch","abweichend")
 finally:shutil.rmtree(work,ignore_errors=True)
def exec_collect(job,items,ctl):
 """Einsammeln als ein Auftrag je Gerätegruppe: das ZIP entsteht atomar (.part+rename), Abbruch daher nur vor dem Start."""
 if ctl.cancelled():return
 devices=selected_devices([x["device_id"] for x in items if x["device_id"]])
 try:archive,results=_collect_archive({"username":job["owner_name"]},devices)
 except NoSpace as e:raise storage.NoSpace(str(e))
 ctl.set_archive(archive);by={x["id"]:x for x in results}
 for item in items:
  r=by.get(item["device_id"])
  if r is None:ctl.finish_item(item["seq"],"failed",error_code="device_gone",error="Gerät nicht mehr aktiv")
  elif r.get("ok"):ctl.finish_item(item["seq"],"ok",0,verification=r.get("status","") or "gesichert")
  else:ctl.finish_item(item["seq"],"failed",error_code="collect",error=r.get("error","Fehler"))
 audit({"username":job["owner_name"]},"dateien_einsammeln",[x["device_id"] for x in items],results)
def distribute_files(devices,files):
 with transfer_lane("verteilen"):return _distribute_files(devices,files)
def _distribute_files(devices,files):
 results=[]
 def one(x):
  for f in files:transfer_to_device(x["host"],f,name=f.name.split("-",1)[1])  # ohne den Code des Speichernamens (C17-036)
 with POOL_FILES as pool:
  futures={pool.submit(one,x):x for x in devices}
  for future in as_completed(futures):
   x=futures[future]
   try:future.result();results.append({"id":x["id"],"ok":True})
   except Exception as e:results.append({"id":x["id"],"ok":False,"error":str(e)})
 return results
def exam_resolve_messages(rows):
 """Beim Start offene Nachrichtenaufträge nachlesen und endgültige Ergebnisse festhalten (C17-028). ok bleibt None, solange der Auftrag offen ist."""
 opened=lambda results:[e for e in results.get("start",{}).get("message_results",[]) if e.get("ok") is None and e.get("job")]
 rows=[dict(r) for r in rows]
 if not any(opened(json.loads(r["results"])) for r in rows):return rows
 with con() as c:
  c.execute("BEGIN IMMEDIATE");agent_server.sweep_due(c)
  for r in rows:
   # innerhalb der Schreibsperre neu lesen, damit ein gleichzeitiges Prüfungsende nicht überschrieben wird
   current=c.execute("SELECT results FROM exams WHERE id=?",(r["id"],)).fetchone()
   if not current:continue
   results=json.loads(current["results"]);changed=False;unknown=[]
   for e in opened(results):
    job=c.execute("SELECT status FROM agent_jobs WHERE id=?",(e["job"],)).fetchone()
    status=job["status"] if job else None
    if status in ("success","failed","expired","cancelled"):e.update(ok=status=="success",status=status);changed=True
    elif status=="unknown":unknown.append(e)
   if changed:c.execute("UPDATE exams SET results=? WHERE id=?",(json.dumps(results),r["id"]))
   for e in unknown:e.update(ok=False,status="unknown")  # nicht festhalten: ein spätes Ergebnis kann noch eintreffen
   r["results"]=json.dumps(results)
 return rows
def exam_row(r,full=False):
 d={"id":r["id"],"title":r["title"],"username":r["username"],"status":r["status"],"started_at":r["started_at"],"ends_at":r["ends_at"],"ended_at":r["ended_at"],"device_ids":json.loads(r["devices"])}
 if full:d["results"]=json.loads(r["results"])
 return d
def maintenance_config():
 try:return json.loads(MAINT_CFG.read_text())
 except (FileNotFoundError,PermissionError):raise ValueError("Wartung ist nicht konfiguriert (siehe deployment/README.md)")
def non_empty_file(path):
 # Liest wirklich: stat() allein meldet eine für den Dienstnutzer gesperrte Datei als vorhanden (C17-010).
 try:
  p=Path(str(path))
  if not p.is_file():return False
  with p.open("rb") as handle:return bool(handle.read(1))
 except OSError:return False
def readable_file(path):
 try:return Path(path).is_file() and os.access(path,os.R_OK)
 except OSError:return False
def channel_state(cfg_path):
 """Gemeinsamer Verbindungsstatus eines SSH-Kanals: configured=Konfiguration lesbar, ready=Schlüssel und known_hosts für den Dienst lesbar und nicht leer (leere known_hosts lässt jede Verbindung scheitern). Keine Pfade oder Schlüsselinhalte nach außen."""
 try:cfg=json.loads(Path(cfg_path).read_text())
 except (OSError,ValueError):return {"configured":False,"ready":False}
 if not isinstance(cfg,dict):return {"configured":False,"ready":False}
 ready=all(cfg.get(k) and non_empty_file(cfg[k]) for k in ("identity_file","known_hosts"))
 return {"configured":True,"ready":ready}
def maint_ssh(host,action,data=None):
 """Fuehrt genau eine Whitelist-Aktion per SSH aus; der Client erzwingt sie zusaetzlich per Forced-Command."""
 if action not in MAINT_ACTIONS+INTERNET_ACTIONS:raise ValueError("Aktion ungültig")
 cfg=maintenance_config();key=Path(cfg.get("identity_file",""));known=Path(cfg.get("known_hosts",""))
 if not key.is_file() or not known.is_file():raise RuntimeError("SSH-Schlüssel oder known_hosts der Wartung fehlt")
 args=["ssh","-q","-T","-i",str(key),"-oBatchMode=yes","-oIdentitiesOnly=yes","-oStrictHostKeyChecking=yes",f"-oUserKnownHostsFile={known}","-oLogLevel=ERROR",f"-oConnectTimeout={int(cfg.get('connect_timeout',10))}",f"{cfg.get('user','slmc-maint')}@{host}",action]
 try:run=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=MAINT_TIMEOUT.get(action,60),**({"stdin":subprocess.DEVNULL} if data is None else {"input":data}))
 except subprocess.TimeoutExpired:raise RuntimeError("Zeitüberschreitung")
 lines=run.stdout[:65536].decode(errors="replace").strip().splitlines()
 try:result=json.loads(lines[-1]) if lines else None
 except json.JSONDecodeError:result=None
 if not isinstance(result,dict):raise RuntimeError(run.stderr.decode(errors="replace")[-300:].strip() or "Keine gültige Antwort des Clients")
 return result
INTERNET_ACTIONS=("internet-on","internet-off","internet-status")
DOMAIN=re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z]{2,63}|xn--[a-z0-9-]{2,59})")
def clean_domains(value):
 """Eingaben wie "https://Wikipedia.org/wiki" auf den Domainnamen kürzen; gleiche Regel wie auf dem Client."""
 if not isinstance(value,list) or len(value)>200:raise ValueError("Höchstens 200 Domains")
 result=[]
 for raw in value:
  text=str(raw).strip().lower()
  if not text:continue
  name=re.split(r"[/?#]",re.sub(r"^https?://","",text),maxsplit=1)[0].split(":")[0].rstrip(".")
  if name.startswith("*."):name=name[2:]
  try:name=name.encode("idna").decode("ascii")
  except UnicodeError:raise ValueError(f"Ungültige Domain: {text[:80]}")
  if not DOMAIN.fullmatch(name):raise ValueError(f"Ungültige Domain: {text[:80]}")
  if name not in result:result.append(name)
 return result
def internet_whitelist():
 try:return clean_domains(json.loads((DATA/"internet-whitelist.json").read_text()))
 except (FileNotFoundError,ValueError):return []
PRIVATE_NETS=tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","fc00::/7","fe80::/10"))
LOCAL_SUFFIXES=("lan","internal","intern","home.arpa","fritz.box")
def clean_networks(value):
 """Schulnetze und interne Namensendungen; nur private Netze, gleiche Regel wie auf dem Client."""
 if not isinstance(value,list) or len(value)>20:raise ValueError("Höchstens 20 Einträge")
 nets=[];suffixes=[]
 for raw in value:
  text=str(raw).strip().lower().rstrip(".")
  if not text:continue
  try:net=ipaddress.ip_network(text,strict=False)
  except ValueError:
   # Unter Endungen wird alles aufgelöst; eine öffentliche Domain öffnete so DNS-Tunnel.
   if len(text)>253 or not re.fullmatch(r"([a-z0-9-]{1,63}\.)*[a-z0-9-]{1,63}",text) or not any(text==s or text.endswith("."+s) for s in LOCAL_SUFFIXES):raise ValueError(f"Weder privates Netz noch interne Endung ({', '.join('.'+s for s in LOCAL_SUFFIXES)}): {text[:80]}")
   if text not in suffixes:suffixes.append(text)
   continue
  if not any(net.version==p.version and net.subnet_of(p) for p in PRIVATE_NETS):raise ValueError(f"Nur private Netze sind erlaubt: {text[:80]}")
  if str(net) not in nets:nets.append(str(net))
 if suffixes and not nets:raise ValueError("Zu den Endungen fehlt mindestens ein Schulnetz, z. B. 10.1.1.0/24")
 return nets+suffixes
def internet_networks():
 try:return clean_networks(json.loads((DATA/"internet-networks.json").read_text()))
 except (FileNotFoundError,ValueError):return []
def internet_payload():
 """Ohne vorgegebene Netze bleibt es bei der reinen Domainliste, die auch ältere Clients verstehen."""
 networks=internet_networks()
 return {"domains":internet_whitelist(),"networks":networks} if networks else internet_whitelist()
def internet_error(error):
 return "Client veraltet: install-maintenance-client.sh erneut ausführen" if error=="Whitelist ungültig" else error
def save_setting(filename,value):
 DATA.mkdir(parents=True,exist_ok=True);tmp=DATA/f"{filename}.{uuid.uuid4().hex}";tmp.write_text(json.dumps(value));tmp.replace(DATA/filename)
def internet_apply(devices,action):
 data=json.dumps(internet_payload()).encode() if action=="internet-on" else None
 def one(x):
  try:
   r=maint_ssh(x["host"],action,data)
   return {"id":x["id"],"name":x["name"],"ok":bool(r.get("ok")),"blocked":r.get("blocked"),"filter_running":r.get("filter_running"),"error":internet_error(str(r.get("error",""))[:300])}
  except Exception as e:
   LOG.warning("Internetsperre %s auf %s fehlgeschlagen: %s",action,x["host"],e);return {"id":x["id"],"name":x["name"],"ok":False,"error":str(e)}
 with POOL_ACT as pool:return list(pool.map(one,devices))
INTERNET_WAIT=10
LIVE_WAIT=17  # über der Frist des Agenten (15 s), unter agent_server.LIVE_ANSWER
# Jeder wartende Start belegt einen der MAX_REQUESTS Plätze; Vorschauen dürfen die Oberfläche nicht lahmlegen.
PREVIEW_WAITS=threading.BoundedSemaphore(8)
# Zwei Fenster je Lehrkraft genügen; eine allein soll nicht alle Plätze belegen.
PREVIEW_USER_WAITS,PREVIEW_USER_LOCK={},threading.Lock()
@contextmanager
def preview_slot(username):
 with PREVIEW_USER_LOCK:
  if PREVIEW_USER_WAITS.get(username,0)>=2 or not PREVIEW_WAITS.acquire(blocking=False):raise ValueError("Gerade starten zu viele Vorschauen; bitte später erneut")
  PREVIEW_USER_WAITS[username]=PREVIEW_USER_WAITS.get(username,0)+1
 try:yield
 finally:
  with PREVIEW_USER_LOCK:
   PREVIEW_USER_WAITS[username]-=1;PREVIEW_WAITS.release()
def internet_set(devices,action,username):
 """Sperren, freigeben oder abfragen: über den Agenten, wenn er verbunden ist und es kann, sonst über den Wartungskanal."""
 with con() as c:able=agent_server.reachable(c,"internet-lock") if agent_server.config() else set()
 by_agent=[x for x in devices if x["id"] in able];by_ssh=[x for x in devices if x["id"] not in able]
 locked={"internet-on":True,"internet-off":False}.get(action);results={};states={}
 channel=channel_state(MAINT_CFG)["configured"]
 if locked is not None:
  # Vor allem anderen: ein älterer Agent-Auftrag darf die jetzige Absicht nicht später umkehren.
  with con() as c:agent_server.cancel(c,[x["id"] for x in devices])
 if by_ssh and not by_agent:maintenance_config()
 if by_agent and locked is not None:
  payload=internet_payload()
  with con() as c:commands={x["id"]:agent_server.request_lock(c,x["id"],locked,payload,username) for x in by_agent}
  agent_server.notify([x["id"] for x in by_agent]);states=agent_server.wait_results(con,commands,INTERNET_WAIT)
 elif by_agent:
  with con() as c:states={s["device_id"]:{**s,"answered":True} for s in agent_server.lock_states(c)}
 for x in by_agent:
  s=states.get(x["id"],{})
  if not s.get("answered"):error=f"Noch keine Rückmeldung; der Auftrag gilt {agent_server.COMMAND_TTL//60} Minuten"
  elif locked is not None and s.get("error"):error=internet_error(s["error"])
  elif s.get("blocked") is None or (locked is not None and s["blocked"]!=locked):error="Der Client meldet nicht den erwarteten Zustand"
  else:error=""
  results[x["id"]]={"id":x["id"],"name":x["name"],"ok":not error,"blocked":s.get("blocked"),"filter_running":s.get("filter_running"),"error":error}
 if by_ssh:
  over_ssh=internet_apply(by_ssh,action) if channel or not by_agent else [{"id":x["id"],"name":x["name"],"ok":False,"error":"Weder Agent verbunden noch Wartungskanal eingerichtet"} for x in by_ssh]
  with con() as c:
   for r in over_ssh:
    if r["ok"]:agent_server.record(c,r["id"],locked,username,r.get("blocked"),r.get("filter_running"))
  results.update({r["id"]:r for r in over_ssh})
 return [results[x["id"]] for x in devices]
def spawn(fn):threading.Thread(target=fn,daemon=True).start()
def maint_finish(run_id,status,result):
 with con() as c:c.execute("UPDATE maintenance_runs SET status=?,finished_at=?,result=? WHERE id=?",(status,int(time.time()),json.dumps(result,ensure_ascii=False)[:20000],run_id))
REBOOT_WAIT={"first":15,"every":10,"max":600}; SLEEP=time.sleep
def maint_progress(run_id,result):
 with con() as c:c.execute("UPDATE maintenance_runs SET result=? WHERE id=? AND status='running'",(json.dumps(result,ensure_ascii=False),run_id))
def maint_reboot_wait(run_id,host,t0):
 """Haelt den Neustart-Auftrag auf 'running', bis der Client mit kleinerer Laufzeit als seit dem Auftrag vergangen wieder antwortet (oder nach REBOOT_WAIT['max'] Sekunden). So bleibt das Geraet fuer weitere Wartung gesperrt und das Dashboard zeigt den Zustand."""
 try:
  SLEEP(REBOOT_WAIT["first"])
  while time.time()<t0+REBOOT_WAIT["max"]:
   try:
    st=maint_ssh(host,"status");up=st.get("uptime_seconds")
    if st.get("ok") and isinstance(up,int) and up<=time.time()-t0:
     maint_finish(run_id,"ok",{"ok":True,"message":"Neustart abgeschlossen","seconds":int(time.time()-t0)});return
   except Exception:pass
   SLEEP(REBOOT_WAIT["every"])
  maint_finish(run_id,"error",{"ok":False,"error":"Client nach dem Neustart nicht wieder erreichbar"})
 except Exception as e:
  LOG.warning("Neustart-Überwachung für %s fehlgeschlagen: %s",host,e);maint_finish(run_id,"error",{"ok":False,"error":"Überwachung des Neustarts fehlgeschlagen"})
def maint_one(run_id,host,action):
 try:
  result=maint_ssh(host,action)
  if action=="reboot" and result.get("ok"):
   t0=time.time();maint_progress(run_id,{"ok":True,"phase":"reboot","message":"Neustart ausgeführt, Client noch nicht wieder erreichbar","since":int(t0)});spawn(lambda:maint_reboot_wait(run_id,host,t0));return
  maint_finish(run_id,"ok" if result.get("ok") else "error",result)
 except Exception as e:
  LOG.warning("Wartung %s auf %s fehlgeschlagen: %s",action,host,e);maint_finish(run_id,"error",{"ok":False,"error":str(e)})
def maint_batch(jobs):
 with ThreadPoolExecutor(max_workers=4) as pool:  # je Lauf eigene Plätze: ein langes Upgrade darf kurze Aktionen anderer Räume nicht aufhalten
  for job in jobs:pool.submit(maint_one,*job)
def maint_state():
 with con() as c:
  devices=[dict(x) for x in c.execute("SELECT d.id,d.name,d.host,d.enabled,d.room_id,r.name room FROM devices d LEFT JOIN rooms r ON r.id=d.room_id ORDER BY r.name,d.name")]
  runs={}
  for r in c.execute("SELECT * FROM maintenance_runs WHERE rowid IN (SELECT MAX(rowid) FROM maintenance_runs GROUP BY device_id,action)"):
   runs.setdefault(r["device_id"],{})[r["action"]]={"status":r["status"],"username":r["username"],"started_at":r["started_at"],"finished_at":r["finished_at"],"result":json.loads(r["result"])}
 for d in devices:d["runs"]=runs.get(d["id"],{})
 return devices
def content_disposition(filename):
 """RFC 6266/5987: ASCII-Rückfall filename="..." plus filename*=UTF-8''..., nie Steuerzeichen, Anführungszeichen oder Nicht-Latin-1 im Header (WSGI verlangt Latin-1)."""
 name=str(filename).replace("\\","/").rsplit("/",1)[-1] or "download"
 fallback="".join(ch if " "<=ch<="~" and ch not in '"\\;%' else "_" for ch in name)[:150] or "download"
 return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name,safe='')}"
def download(start,path,filename,env=None,ctype="application/zip"):
 """Archiv ausliefern. Ist SCHULLINUX_NGINX_ACCEL=1 gesetzt (Umgebung des Dienstes, nicht vom Client beeinflussbar) und der interne Ort
 /_protected/collections/ in Nginx eingerichtet (docs/PERFORMANCE_OPTIMIZATION.md, optional), liefert Nginx die Datei aus und der
 Anfrageplatz ist sofort wieder frei. Ohne diese Einrichtung (alle bestehenden Installationen) gilt der bisherige Weg;
 die Berechtigung prüft immer zuvor der Server."""
 headers=[("Content-Type",ctype),("Content-Disposition",content_disposition(filename)),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff")]
 if os.getenv("SCHULLINUX_NGINX_ACCEL")=="1" and path.parent==(DATA/"collections").resolve() and re.fullmatch(r"[0-9a-f]{32}\.zip",path.name):
  start("200 OK",headers+[("X-Accel-Redirect","/_protected/collections/"+path.name)]);return [b""]
 size=path.stat().st_size;headers.append(("Accept-Ranges","bytes"))
 # Wiederaufnahme eines unterbrochenen Downloads (0.16.0): eine einzelne Bytespanne; mehrere Spannen werden wie eine volle Anfrage behandelt.
 match=re.fullmatch(r"bytes=(\d*)-(\d*)",(env or {}).get("HTTP_RANGE","").strip())
 if match and (match[1] or match[2]):
  first,last=(int(match[1]),min(int(match[2]),size-1) if match[2] else size-1) if match[1] else (max(0,size-int(match[2])),size-1)
  if first>=size or first>last:
   start("416 Range Not Satisfiable",[("Content-Range",f"bytes */{size}"),("Content-Length","0")]);return [b""]
  def part():
   with path.open("rb") as handle:
    handle.seek(first);left=last-first+1
    while left:
     chunk=handle.read(min(65536,left))
     if not chunk:return
     left-=len(chunk);yield chunk
  start("206 Partial Content",headers+[("Content-Range",f"bytes {first}-{last}/{size}"),("Content-Length",str(last-first+1))]);return part()
 start("200 OK",headers+[("Content-Length",str(size))]); return FileWrapper(path.open("rb"),65536)
def mark_exam(exam_id,v):
  """Ergebnis des Abschlusses in exams.results['end'] übernehmen; die Prüfung wird 'ended', sobald Nachricht und Sperre ausgeführt sind und ein Archiv entstand."""
  with con() as c:
   r=c.execute("SELECT * FROM exams WHERE id=?",(exam_id,)).fetchone()
   if not r or not v:return
   results=json.loads(r["results"]);end=results.get("end",{});end.update(v.get("details",{}));end["closure"]=v["id"];end["attempt"]=v["attempt"]
   archive=v["archive_id"] or end.get("collection",{}).get("id")  # ohne verbliebenes Archiv: Zeilen trotzdem nachführen
   if archive:
    rows=[{"id":x["device_id"],"name":x["name"],"ok":x["state"]=="ok","status":x["state"] if x["state"] in exams_close.VERDICTS else "fehler","files":[],"skipped":[],**({"error":x["error"] or x["label"]} if x["state"]!="ok" else {}),"verification":{"status":x["state"],"summary":x["label"]}} for x in v["devices"]]
    end["collection"]={"id":archive,"download":f"/api/files/collections/{archive}.zip","results":rows,**collection_summary(rows)}
   results["end"]=end
   if r["status"]=="running" and (v["archive_id"] or v["state"]=="done"):c.execute("UPDATE exams SET status='ended',ended_at=?,results=? WHERE id=? AND status='running'",(int(time.time()),json.dumps(results),exam_id))
   else:c.execute("UPDATE exams SET results=? WHERE id=?",(json.dumps(results),exam_id))
def finish_exam(u,d,row,auto=False):
 """Prüfungsende über exams_close: Nachricht, optionale Speicherphase, Sperre (nie von Übertragungsplätzen abhängig), finale Synchronisation mit
 Abschluss-ID, Einsammeln als P0-Auftrag, Prüfung, Archiv. Bei Fehlern vor dem Archiv bleibt die Prüfung 'running' (erneutes Einsammeln möglich)."""
 tw();ids=json.loads(row["devices"])
 try:v=exams_close.run(dict(u),row,d,auto=auto)
 except Exception:
  audit(u,"pruefung_ende_einsammeln_fehlgeschlagen",ids,{"exam":row["id"],"locked":bool(d.get("lock"))});raise
 if auto:
  with con() as c:
   r=c.execute("SELECT results FROM exams WHERE id=?",(row["id"],)).fetchone();res=json.loads(r["results"]);res.setdefault("end",{})["auto"]=True;c.execute("UPDATE exams SET results=? WHERE id=?",(json.dumps(res),row["id"]))
 collection=json.loads(con().execute("SELECT results FROM exams WHERE id=?",(row["id"],)).fetchone()["results"]).get("end",{}).get("collection",{})
 audit(u,"pruefung_ende",ids,{"exam":row["id"],"auto":auto,"collect":bool(d.get("collect")),"lock":bool(d.get("lock")),"collection_errors":sum(1 for x in collection.get("results",[]) if not x["ok"] or x.get("skipped")),"collection_status":collection.get("status"),"collection_counts":collection.get("counts")})
 with con() as c:return c.execute("SELECT * FROM exams WHERE id=?",(row["id"],)).fetchone()
def claim_exam(exam_id):
 """Vorabprüfung für das Beenden; die verbindliche Serialisierung (auch zwischen Prozessen) leistet der eindeutige Teilindex von exam_closures."""
 with con() as c:
  row=c.execute("SELECT status FROM exams WHERE id=?",(exam_id,)).fetchone()
  if not row or row["status"]!="running":raise ValueError("Die Prüfung ist bereits beendet")
  if c.execute("SELECT 1 FROM exam_closures WHERE exam_id=? AND state IN ('claimed','messaging','locking','collecting','archiving')",(exam_id,)).fetchone():raise ValueError("Die Prüfung wird bereits beendet")
def release_exam(exam_id):return None
EXAM_RECONNECT_WAIT=330  # Agenten versuchen es nach einem Serverausfall spätestens nach 300 s erneut
SERVICE_STARTED=(time.time(),time.monotonic())
def agents_pending(ids,lock):
 """Hat sich seit dem Dienststart noch ein Agent dieser Geräte nicht (mit den nötigen Fähigkeiten) zurückgemeldet?"""
 if not agent_server.config():return False
 with con() as c:
  if agent_server.control_mode(c)=="legacy":return False
  agents=agent_server.list_agents(c)
 need={agent_server.JOB_ACTIONS[JOB_MAP[act]][0] for act in (("nachricht","sperren") if lock else ("nachricht",))}
 started=int(SERVICE_STARTED[0])
 return any(a["device_id"] in ids and a["state"]!="gesperrt" and not ((a["last_seen_at"] or 0)>=started and need<=set(a["capabilities"])) for a in agents)
def end_due_exams(now_ts=None):
 now_ts=int(time.time()) if now_ts is None else now_ts;tw()
 with con() as c:
  rows=c.execute("SELECT * FROM exams WHERE status='running' AND ends_at<=? AND ends_at>=?",(now_ts-EXAM_AUTO_GRACE,now_ts-EXAM_AUTO_LATEST)).fetchall()
  closed={r[0] for r in c.execute("SELECT DISTINCT exam_id FROM exam_closures")}
 for row in rows:
  options=json.loads(row["results"]).get("start",{}).get("auto_end")
  if not options or row["id"] in closed:continue  # vorhandene Abschlusszeile (auch nach Neustart oder Fehler): nie ein zweites Mal Nachricht und Sperre
  # Kurz nach dem Dienststart erreichen Nachricht und Sperre niemanden (C17-020): warten, aber nie über das Nachholfenster hinaus.
  if time.monotonic()-SERVICE_STARTED[1]<EXAM_RECONNECT_WAIT and row["ends_at"]>=now_ts-EXAM_AUTO_LATEST+60 and agents_pending(json.loads(row["devices"]),options.get("lock")):continue
  try:claim_exam(row["id"])
  except ValueError:continue
  try:finish_exam({"username":row["username"]},options,row,auto=True)
  except Exception:LOG.exception("Automatisches Prüfungsende %s fehlgeschlagen",row["id"])  # Abschlusszeile verhindert die Wiederholung
STORAGE_TICK=[0.0]
def storage_tick(interval=300,now_ts=None):
 """Abgleich der Reservierungen und Upload-Bereinigung alle 5 Minuten (im vorhandenen Hintergrundthread)."""
 if time.monotonic()-STORAGE_TICK[0]<interval:return None
 STORAGE_TICK[0]=time.monotonic();tw()
 with con() as c:counts=storage.reconcile(c,transfers.BOOT_ID,now=now_ts);c.commit();counts["uploads_cleaned"]=uploads.cleanup(c,now=now_ts)
 return counts
def watch_exams(interval=10):
 while True:
  try:end_due_exams()
  except Exception:LOG.exception("Prüfungsüberwachung fehlgeschlagen")
  try:exams_close.tick()
  except Exception:LOG.exception("Prüfungsüberwachung fehlgeschlagen")
  try:retention_tick()
  except Exception:LOG.exception("Aufbewahrungslauf fehlgeschlagen")
  try:storage_tick()
  except Exception:LOG.exception("Speicherabgleich fehlgeschlagen")
  time.sleep(interval)
def valid_offer(offer,mode):
 "Ansehen/Vorschau: genau ein Video. Steuern: Video, danach der DataChannel, beide in einer BUNDLE-Gruppe."
 if not isinstance(offer,str) or len(offer)>agent_server.MAX_SDP or not offer.startswith("v=0"):return False
 if mode!="steuern":return offer.count("\nm=")==1 and "\nm=video " in offer
 session,media=[],[]
 for line in (x.rstrip("\r") for x in offer.split("\n")):
  if line.startswith("m="):media.append([line])
  else:(media[-1] if media else session).append(line)
 if len(media)!=2 or not media[0][0].startswith("m=video ") or not re.fullmatch(r"m=application [1-9][0-9]{0,4} UDP/DTLS/SCTP webrtc-datachannel",media[1][0]):return False
 groups=[x.split()[1:] for x in session if x.startswith("a=group:BUNDLE ")]
 mids=[[x[6:] for x in section if x.startswith("a=mid:")] for section in media]
 return len(groups)==1 and all(len(x)==1 for x in mids) and mids[0]!=mids[1] and all(x[0] in groups[0] for x in mids)
def start_live(env,start,u,device_id,offer,mode):
 "Sitzung anlegen und auf die Antwort des Clients warten."
 with ACCOUNT_LOCK:
  protect(env)  # Die Anmeldung kann inzwischen beendet worden sein.
  with con() as c:
   needed={"vorschau":"preview","steuern":"control"}.get(mode,"live")
   if not agent_server.config() or device_id not in agent_server.reachable(c,needed):raise ValueError("Für dieses Gerät ist die "+("Fernsteuerung" if mode=="steuern" else "Live-Ansicht")+" nicht verfügbar")
   session=agent_server.live_create(c,u["username"],device_id,offer,mode)
 answer=None
 try:agent_server.notify([device_id]);answer,error=agent_server.live_wait(con,session,LIVE_WAIT)
 except BaseException:
  with con() as c:agent_server.live_end(c,"id=?",(session,))
  agent_server.notify([device_id]);raise
 if not answer:
  with con() as c:agent_server.live_end(c,"id=?",(session,))
  agent_server.notify([device_id])
  return respond(start,"504 Gateway Timeout",{"error":error or "Der Client hat nicht rechtzeitig geantwortet"})
 return respond(start,"201 Created",{"id":session,"answer":answer,"renew_after":agent_server.renew_after(mode)})
JOB_MAP={"sperren":"screen-lock","entsperren":"screen-unlock","eingaben_sperren":"input-lock","eingaben_entsperren":"input-unlock","nachricht":"message","programm":"launch","webseite":"open-url","abmelden":"logout","neustarten":"reboot","herunterfahren":"shutdown","benutzerinfo":"user-info"}
POWER_ACTIONS=("abmelden","neustarten","herunterfahren")
ACTION_RATE,ACTION_RATE_LOCK,ACTION_RATE_LIMIT,ACTION_RATE_WINDOW={},threading.Lock(),30,60
def rate_allowed(username):
 """Höchstens ACTION_RATE_LIMIT auftragserzeugende Anfragen je Benutzer und Minute (nur im Speicher)."""
 t=time.monotonic()
 with ACTION_RATE_LOCK:
  recent=[x for x in ACTION_RATE.get(username,[]) if x>t-ACTION_RATE_WINDOW]
  if len(recent)>=ACTION_RATE_LIMIT:ACTION_RATE[username]=recent;return False
  ACTION_RATE[username]=recent+[t];return True
def job_text(value,limit,what="Text"):
 if not isinstance(value,str) or not value.strip():raise ValueError(f"{what} fehlt")
 value=value.strip()
 if len(value)>limit:raise ValueError(f"{what} ist zu lang (höchstens {limit} Zeichen)")
 if any(ord(ch)<32 and ch not in "\n\t" or ord(ch)==127 or unicodedata.category(ch) in ("Cf","Zl","Zp") for ch in value):raise ValueError(f"{what} enthält Steuerzeichen")
 return value
def job_seconds(d,default,limit):
 value=d.get("seconds",default)
 if type(value) is not int or not 10<=value<=limit:raise ValueError(f"Dauer ungültig (10 bis {limit} Sekunden)")
 return value
def clean_url(value):
 """Nur http/https mit Host, ohne Leer- und Steuerzeichen, höchstens 2000 Zeichen. Gibt (URL, Hostname) zurück."""
 if not isinstance(value,str) or not 0<len(value)<=2000 or any(ord(ch)<=32 or ord(ch)==127 or ch=="\\" or unicodedata.category(ch) in ("Cf","Zl","Zp") for ch in value):raise ValueError("Ungültige URL (nur http und https)")
 try:parts=urlsplit(value);name=parts.hostname;parts.port
 except ValueError:raise ValueError("Ungültige URL (nur http und https)")
 if parts.scheme not in ("http","https") or not name or parts.username is not None or parts.password is not None:raise ValueError("Ungültige URL (nur http und https)")
 return value,name
def url_allowed(name):
 return any(name==x or name.endswith("."+x) for x in internet_whitelist())
def job_params(act,d,u):
 if act=="sperren":return {"text":job_text(d.get("text") or "Der Bildschirm wurde von der Lehrkraft gesperrt.",500),"seconds":job_seconds(d,3600,14400)}
 if act=="eingaben_sperren":return {"seconds":job_seconds(d,600,3600)}
 if act=="nachricht":return {"text":job_text(d.get("text"),1000,"Nachricht"),"sender":u["username"][:80],"confirm":d.get("confirm_read") is True}
 if act=="programm":return {"app":d["app"]}
 if act=="webseite":return {"url":d["url"]}
 return {}
def veyon_payload(act,d):
 return {**d,"application":d.get("app") or d.get("application") or ""} if act=="programm" else d
def veyon_item(x,act,d):
 try:veyon(x["host"],act,veyon_payload(act,d));return {"id":x["id"],"ok":True,"via":"veyon"}
 except RuntimeError as e:return {"id":x["id"],"ok":False,"via":"veyon","error":str(e)}
def rejected(x,code,message):return {"id":x["id"],"ok":False,"via":None,"status":"rejected","code":code,"error":message}
def retry_via_veyon(u,d,act,ids):
 job_id=d.get("retry_of")
 if act not in FEATURES or not isinstance(job_id,str) or not re.fullmatch(r"[0-9a-f]{32}",job_id) or len(ids)!=1:raise ValueError("Wiederholung über Veyon: genau ein Gerät und ein Auftrag erforderlich")
 devices=selected_devices(ids)
 if not devices:raise ValueError("Gerät nicht gefunden oder deaktiviert")
 with con() as c:
  agent_server.sweep_if_needed(c);row=c.execute("SELECT * FROM agent_jobs WHERE id=?",(job_id,)).fetchone()
  if not row or (u["role"]!="administrator" and row["requested_by"]!=u["username"]) or row["device_id"]!=ids[0] or row["action"]!=JOB_MAP.get(act):raise ValueError("Auftrag nicht gefunden")
  stored=agent_server.result_of(row)
  if stored.get("veyon_retry") or not (row["status"] in ("expired","cancelled") or row["status"]=="failed" and stored.get("executed") is False):raise ValueError("Der Auftrag darf nicht über Veyon wiederholt werden (nur nach 'nichts ausgeführt', Ablauf oder Abbruch, und nur einmal)")
  stored_params=json.loads(row["params"] or "{}")
  blocked=guard_devices(c,act,d,devices,stored_params.get("url"))
  if blocked:raise PermissionError(next(iter(blocked.values()))[1])
  stored["veyon_retry"]=True
  if not c.execute("UPDATE agent_jobs SET result=? WHERE id=? AND result=?",(json.dumps(stored),job_id,row["result"])).rowcount:raise ValueError("Der Auftrag wird bereits wiederholt")
 item={**veyon_item(devices[0],act,{**stored_params,"action":act}),"job":job_id};audit(u,act,ids,[item]);return "200 OK",{"batch":None,"results":[item]}
def guard_devices(c,act,d,devices,url=None):
 """Prüfung laufender Prüfungen und Internetsperre, unabhängig von Betriebsart und Übertragungsweg."""
 rejects={};exam=set()
 if act in POWER_ACTIONS and d.get("force_exam") is not True:
  for r in c.execute("SELECT devices FROM exams WHERE status='running'"):exam|=set(json.loads(r["devices"]))
 locked=set()
 if act=="webseite" and url and not url_allowed(clean_url(url)[1]):locked={r[0] for r in c.execute("SELECT device_id FROM internet_lock_states WHERE locked=1")}
 for x in devices:
  if x["id"] in exam:rejects[x["id"]]=("exam","Das Gerät gehört zu einer laufenden Prüfung")
  elif x["id"] in locked:rejects[x["id"]]=("internet-locked","Das Gerät hat eine aktive Internetsperre; die Domain ist nicht freigegeben")
 return rejects
def app_catalog(admin):
 with con() as c:rows=[{"id":r["id"],"name":r["name"],"enabled":bool(r["enabled"])} for r in c.execute("SELECT * FROM app_catalog ORDER BY name,id")]
 return rows if admin else [x for x in rows if x["enabled"]]
def run_action(u,d):
 """POST /api/action: (HTTP-Status, Antwort). Betriebsart und Rückfall: docs/AGENT_JOBS.md."""
 act=d.get("action")
 if act not in FEATURES and act!="benutzerinfo":raise ValueError("Aktion oder Geräteauswahl ungültig")
 ids=device_ids(d.get("device_ids"));admin=u["role"]=="administrator"
 with con() as c:mode=agent_server.control_mode(c)
 modern=mode!="legacy"
 if act=="benutzerinfo" and not modern:raise ValueError("Aktion in der Betriebsart legacy nicht verfügbar")
 if act in ("abmelden","herunterfahren","neustarten") and d.get("confirm") is not True:raise ValueError("Bestätigung erforderlich")
 if act in ("herunterfahren","neustarten") and not admin:raise PermissionError("Diese Aktion ist Administratoren vorbehalten")
 if act in POWER_ACTIONS and d.get("force_exam") is True and not admin:raise PermissionError("Prüfungen übergehen dürfen nur Administratoren")
 if act=="webseite":
  url=d.get("url","")
  if not isinstance(url,str) or not re.match(r"^https?://",url):raise ValueError("Nur HTTP(S)-URLs sind erlaubt")
  host_name=clean_url(url)[1] if modern else None
 app_id=d.get("app") if act=="programm" else None
 if act=="programm":
  if app_id is not None:
   if not isinstance(app_id,str) or not agent_server.APP_ID.fullmatch(app_id) or "application" in d:raise ValueError("Ungültige Programm-ID")
   with con() as c:
    if not c.execute("SELECT 1 FROM app_catalog WHERE id=? AND enabled=1",(app_id,)).fetchone():raise ValueError("Programm ist nicht im Katalog freigegeben")
  elif modern:raise ValueError("Programm-ID erforderlich (Katalog)")
  elif not isinstance(d.get("application",""),str) or not re.match(r"^[\w .:/\\-]{1,250}$",d.get("application","")):raise ValueError("Ungültiger Programmaufruf")
 if d.get("via")=="veyon":return retry_via_veyon(u,d,act,ids)
 if d.get("via") is not None:raise ValueError("Ungültiger Übertragungsweg")
 with con() as c:
  devices=[dict(x) for x in c.execute("SELECT * FROM devices WHERE id IN (%s) AND enabled=1 ORDER BY id"%",".join("?"*len(ids)),ids)]
  able=set();rejects=guard_devices(c,act,d,devices,d.get("url") if act=="webseite" else None)
  if modern:
   capability=agent_server.JOB_ACTIONS[JOB_MAP[act]][0]
   if agent_server.config() and not (act=="programm" and app_id is None):able=agent_server.reachable(c,capability)
   for x in devices:
    if x["id"] in rejects:pass
    elif x["id"] not in able and (mode=="agent-only" or act=="benutzerinfo"):rejects[x["id"]]=("agent-unsupported","Der Agent dieses Geräts ist nicht verbunden oder unterstützt diese Aktion nicht")
 targets=[x for x in devices if x["id"] in able and x["id"] not in rejects];fallback=[x for x in devices if x["id"] not in able and x["id"] not in rejects]
 items={x["id"]:rejected(x,*rejects[x["id"]]) for x in devices if x["id"] in rejects}
 batch=None
 if targets:
  params=job_params(act,d,u)
  if not rate_allowed(u["username"]):return "429 Too Many Requests",{"error":f"Höchstens {ACTION_RATE_LIMIT} Anfragen je Minute; bitte kurz warten"}
  batch=uuid.uuid4().hex;name_=JOB_MAP[act];created=0
  with con() as c:
   c.execute("BEGIN IMMEDIATE");agent_server.sweep(c)
   for x in targets:
    try:job=agent_server.create_job(c,u["username"],batch,x["id"],name_,params);items[x["id"]]={"id":x["id"],"ok":None,"via":"agent","job":job,"status":"pending"};created+=1
    except agent_server.JobRefused as e:items[x["id"]]={"id":x["id"],"ok":False,"via":"agent","status":"rejected","code":e.code,"error":str(e)}
  if not created:batch=None
  else:agent_server.notify([x["id"] for x in targets])
 if fallback:
  with POOL_ACT as pool:items.update({r["id"]:r for r in pool.map(lambda x:veyon_item(x,act,d),fallback)})
 results=[items[x["id"]] for x in devices]
 audit(u,act,ids,results);return "200 OK",{"batch":batch,"results":results}
def public_key_of(cfg_path):
 """Öffentlicher Schlüssel (eine Zeile) zum privaten Schlüssel einer Kanal-Konfiguration; leer, wenn nicht eingerichtet."""
 try:
  cfg=json.loads(Path(cfg_path).read_text());line=Path(str(cfg["identity_file"])+".pub").read_text().strip().splitlines()[0]
  return line if re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/=]{20,100}( [ -~]{0,60})?",line) else ""
 except (OSError,ValueError,KeyError,IndexError,TypeError):return ""
def enrollment_extras(device_id):
 """Was das Gerät zur Einrichtung braucht und nicht geheim ist: Name, gewählte Funktionen, öffentliche SSH-Schlüssel des Servers, Schulnetze."""
 with con() as c:
  dev=c.execute("SELECT name FROM devices WHERE id=?",(device_id,)).fetchone();agent=c.execute("SELECT features FROM agents WHERE device_id=?",(device_id,)).fetchone()
 return {"device_name":dev["name"] if dev else "","features":json.loads(agent["features"] if agent else "{}"),"server_version":VERSION,
  "ssh":{"transfer_public_key":public_key_of(TRANSFER_CFG),"maintenance_public_key":public_key_of(MAINT_CFG)},"school_networks":internet_networks()}
def tls_fingerprint():
 """SHA-256 des Webzertifikats (DER) als Hex; leer, wenn die Datei nicht lesbar ist. Nur das Zertifikat, nie der Schlüssel."""
 try:
  match=re.search(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----",Path(os.getenv("SCHULLINUX_TLS_CERT","/etc/schullinux/tls.crt")).read_text(),re.S)
  return hashlib.sha256(ssl.PEM_cert_to_DER_cert(match.group(0))).hexdigest() if match else ""
 except (OSError,ValueError):return ""
KNOWN_HOSTS_LOCK=threading.Lock()
def known_hosts_files():
 for cfg_path in (MAINT_CFG,TRANSFER_CFG):
  try:yield Path(json.loads(cfg_path.read_text())["known_hosts"])
  except (OSError,ValueError,KeyError,TypeError):continue
def update_known_hosts(host_name,keys):
 """Einträge für host_name in den known_hosts-Dateien von Wartung und Dateiübertragung ersetzen (keys leer: entfernen).
 Alte Schlüssel einer wiederverwendeten Adresse oder eines neu registrierten Geräts gelten damit nicht weiter."""
 for path in known_hosts_files():
  with KNOWN_HOSTS_LOCK:
   try:have=path.read_text().splitlines() if path.exists() else []
   except OSError:continue
   kept=[l for l in have if not l.strip() or l.lstrip().startswith("#") or host_name not in l.split(None,1)[0].split(",")]
   want=[f"{host_name} {k}" for k in keys]
   if kept+want==have:continue
   try:
    temporary=path.with_name(path.name+".new")
    temporary.write_text("".join(l+"\n" for l in kept+want))
    try:os.chmod(temporary,path.stat().st_mode&0o777)
    except OSError:pass
    os.replace(temporary,path)
   except OSError:LOG.warning("known_hosts %s nicht beschreibbar",path)
def ensure_known_hosts(host_name,keys):
 """Hostschlüssel, die das Gerät bei der Registrierung gemeldet hat, für Wartung und Dateiübertragung eintragen (ersetzt frühere Einträge dieses Hosts)."""
 if keys:update_known_hosts(host_name,keys)
def adopt_address(c,device_id,peer):
 """Erster Kontakt eines frisch registrierten Geräts: Die vom mTLS-Kanal beobachtete Adresse wird zur Geräteadresse (nie eine vom Gerät behauptete)."""
 row=c.execute("SELECT host FROM devices WHERE id=?",(device_id,)).fetchone()
 if not row:return
 if row["host"].startswith("pending-"):
  try:c.execute("UPDATE devices SET host=? WHERE id=?",(peer,device_id))
  except sqlite3.IntegrityError:LOG.warning("Adresse %s gehört bereits zu einem anderen Gerät",peer);return
 elif row["host"]!=peer:return
 keys=[r[0] for r in c.execute("SELECT key FROM device_hostkeys WHERE device_id=?",(device_id,))]
 if keys:ensure_known_hosts(peer,keys)
agent_server.ADDRESS_HOOK=adopt_address
agent_server.EXTRAS_HOOK=enrollment_extras
def onboarding_ctx():
 """Alles, was die Prüfungen der Geräteeinrichtung vom Server brauchen. Gelesen wird nur; nichts wird verändert."""
 with con() as c:pkg=agent_update.latest_approved(c,VERSION)
 return {"version":VERSION,"agent_cfg":agent_server.config(),"tls_cert":os.getenv("SCHULLINUX_TLS_CERT","/etc/schullinux/tls.crt"),
  "https_port":int(os.getenv("SCHULLINUX_HTTPS_PORT","8443")),"client_dir":client_dir(),"package":client_package_info(),"trust_dirs":agent_update.TRUST_DIRS,
  "agent_pki":DATA/"agent-pki","transfer_key":public_key_of(TRANSFER_CFG),"maintenance_key":public_key_of(MAINT_CFG),"networks":[n if isinstance(n,str) else str(n) for n in internet_networks()],
  "agent_package":pkg["version"] if pkg else ""}
def onboarding_features(ctx):
 """Funktionskatalog mit tatsächlicher Verfügbarkeit: angeboten wird nur, was der Server zu diesem Zeitpunkt unterstützt."""
 have={"transfer_key":bool(ctx["transfer_key"]),"maintenance_key":bool(ctx["maintenance_key"]),"networks":bool(ctx["networks"])}
 out=[]
 for f in onboarding.FEATURE_CATALOG:
  need=f.get("needs");ok=have[need] if need else True
  if f["id"]=="auto_update" and not ctx["agent_package"]:ok=False;why="Noch kein freigegebenes Agent-Paket"
  else:why={"transfer_key":"Kein Transferschlüssel auf dem Server","maintenance_key":"Kein Wartungsschlüssel auf dem Server","networks":"Kein Schulnetz hinterlegt"}.get(need,"") if not ok else ""
  out.append({**f,"available":ok,"unavailable_reason":why})
 return out
NAME_PATTERN=re.compile(r"\{nummer\}")
def onboarding_names(d):
 """Namen aus Einzelname oder Schema; höchstens 100 je Aufruf."""
 if d.get("pattern") is not None:
  pattern=str(d["pattern"]);start,count,digits=int(d.get("start",1)),int(d.get("count",1)),int(d.get("digits",2))
  if len(NAME_PATTERN.findall(pattern))!=1:raise ValueError("Das Namensschema muss {nummer} genau einmal enthalten")
  if not (1<=count<=100) or not (0<=start<=100000) or not (1<=digits<=6):raise ValueError("Anzahl (1–100), Startnummer oder Stellen ungültig")
  names=[name(NAME_PATTERN.sub(str(start+i).zfill(digits),pattern)) for i in range(count)]
 else:names=[name(d.get("name",""))]
 if len({n.casefold() for n in names})!=len(names):raise ValueError("Das Namensschema erzeugt doppelte Namen")
 return names
def onboarding_room(c,d):
 """Vorhandenen Raum wählen oder einen neuen anlegen (nur mit Namen)."""
 if d.get("new_room"):
  room_name=name(d["new_room"]);row=c.execute("SELECT id FROM rooms WHERE name=?",(room_name,)).fetchone()
  return row["id"] if row else c.execute("INSERT INTO rooms(name,created_at) VALUES(?,?)",(room_name,now())).lastrowid
 room=d.get("room_id") or None
 if room is not None and not c.execute("SELECT 1 FROM rooms WHERE id=?",(int(room),)).fetchone():raise ValueError("Raum nicht gefunden")
 return int(room) if room is not None else None
def onboarding_clean_features(d,ctx):
 """Gewählte Funktionen; nicht verfügbare werden nie aktiviert, Abhängigkeiten (Fernsteuerung braucht Bildschirmübertragung) werden erzwungen."""
 chosen=agent_server.clean_features(d.get("features") if isinstance(d.get("features"),dict) else None)
 for f in onboarding_features(ctx):
  if not f["available"]:chosen[f["id"]]=False
 if not chosen["screen"]:chosen["control"]=False
 return chosen
def onboarding_api(env,start,path,method):
 """Geräteeinrichtung ab 0.14.0: ausschließlich Administratoren, alle Änderungen mit CSRF-Schutz und Protokolleintrag (ohne Codes)."""
 if method=="GET":u=protect_read(env,True)
 else:u=protect(env,True)
 query=parse_qs(env.get("QUERY_STRING",""))
 if path=="/api/onboarding/preflight" and method=="GET":return respond(start,"200 OK",onboarding.preflight(onboarding_ctx()))
 if path=="/api/onboarding/features" and method=="GET":return respond(start,"200 OK",{"features":onboarding_features(onboarding_ctx()),"always":list(onboarding.ALWAYS_ON)})
 if path=="/api/onboarding/school-config" and method=="GET":
  document=onboarding.build_school_config(onboarding_ctx());audit(u,"schulkonfiguration_export",[],{"config_id":document["config"]["config_id"]});return respond(start,"200 OK",document)
 if path=="/api/onboarding/info" and method=="GET":
  ctx=onboarding_ctx();origin=env.get("HTTP_HOST") or ""
  return respond(start,"200 OK",{**onboarding.public_info(ctx),"rooms":[dict(r) for r in db_rows("SELECT id,name FROM rooms ORDER BY name")],"origin_host":origin,"tls_sha256":tls_fingerprint()})
 if path=="/api/onboarding/overview" and method=="GET":
  room=(query.get("room_id") or [""])[0]
  with con() as c:items=onboarding.overview(c,int(room) if room.isdigit() else None)
  return respond(start,"200 OK",{"devices":items,"rooms":onboarding.summary(items)})
 if path=="/api/onboarding/device" and method=="GET":
  ident=(query.get("id") or [""])[0]
  if not ident.isdigit():raise ValueError("Gerät ungültig")
  device_id=int(ident)
  with con() as c:
   dev=c.execute("SELECT d.id,d.name,d.host,d.room_id,r.name AS room FROM devices d LEFT JOIN rooms r ON r.id=d.room_id WHERE d.id=?",(device_id,)).fetchone()
   if not dev:return respond(start,"404 Not Found",{"error":"Gerät nicht gefunden"})
   agent=c.execute("SELECT version,last_seen_at,features,hostname FROM agents WHERE device_id=?",(device_id,)).fetchone()
   features=json.loads(agent["features"]) if agent else json.loads((c.execute("SELECT features FROM onboarding_devices WHERE device_id=?",(device_id,)).fetchone() or {"features":"{}"})["features"])
   pkg=agent_update.latest_approved(c,VERSION)
   result={"device":{"id":dev["id"],"name":dev["name"],"room":dev["room"] or "","room_id":dev["room_id"],"address":"" if dev["host"].startswith("pending-") else dev["host"],
    "agent_version":agent["version"] if agent else "","last_seen_at":agent["last_seen_at"] if agent else None,"hostname":agent["hostname"] if agent else None},
    "state":onboarding.device_state(c,device_id,dev["host"]),"steps":onboarding.steps_of(c,device_id),"checks":onboarding.checks_of(c,device_id,features),"features":features,
    "diagnosis":onboarding.diagnosis(c,device_id,pkg["version"] if pkg else None),"latest_agent":pkg["version"] if pkg else ""}
  return respond(start,"200 OK",result)
 if path=="/api/onboarding/diagnosis" and method=="GET":
  with con() as c:
   pkg=agent_update.latest_approved(c,VERSION);latest=pkg["version"] if pkg else None;out=[]
   for r in c.execute("SELECT d.id,d.name,d.host,r.name AS room FROM devices d LEFT JOIN rooms r ON r.id=d.room_id WHERE d.enabled=1 AND EXISTS(SELECT 1 FROM agents a WHERE a.device_id=d.id) ORDER BY r.name,d.name").fetchall():
    diag=onboarding.diagnosis(c,r["id"],latest)
    if diag["problems"]:out.append({"device_id":r["id"],"name":r["name"],"room":r["room"] or "","address":r["host"],"problems":diag["problems"]})
  return respond(start,"200 OK",{"devices":out,"latest_agent":latest or ""})
 d=body(env) if method=="POST" else {}
 if not isinstance(d,dict):raise ValueError("Anfrage ungültig")
 if path=="/api/onboarding/prepare" and method=="POST":
  settings=agent_server.config()
  if not settings:raise ValueError("Die Agent-Registrierung ist nicht eingerichtet (siehe deployment/README.md)")
  ctx=onboarding_ctx();names=onboarding_names(d);features=onboarding_clean_features(d,ctx);dry=d.get("dry_run") is True
  with con() as c:
   c.execute("BEGIN IMMEDIATE")
   taken={r["name"].casefold():r["id"] for r in c.execute("SELECT id,name FROM devices")}
   clash=[n for n in names if n.casefold() in taken]
   if dry:
    room=(c.execute("SELECT name FROM rooms WHERE id=?",(d.get("room_id"),)).fetchone() if d.get("room_id") else None)
    return respond(start,"200 OK",{"names":names,"conflicts":clash,"features":features,"room":room["name"] if room else (d.get("new_room") or "")})
   if clash:raise ValueError("Gerätename bereits vergeben: "+", ".join(clash[:5])+(" …" if len(clash)>5 else ""))
   room=onboarding_room(c,d);batch=uuid.uuid4().hex;created=[]
   for n in names:
    cur=c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES(?,?,?,?)",(n,"pending-"+secrets.token_hex(6),room,now()))
    c.execute("INSERT INTO onboarding_devices(device_id,batch_id,created_by,created_at,features) VALUES(?,?,?,?,?)",(cur.lastrowid,batch,u["username"],now(),json.dumps(features)))
    created.append({"device_id":cur.lastrowid,"name":n})
  audit(u,"geraet_vorbereitet",[x["device_id"] for x in created],{"devices":len(created),"errors":0});return respond(start,"201 Created",{"devices":created,"batch":batch,"features":features})
 if path=="/api/onboarding/code" and method=="POST":
  settings=agent_server.config()
  if not settings:raise ValueError("Die Agent-Registrierung ist nicht eingerichtet (siehe deployment/README.md)")
  ids=d.get("device_ids") if isinstance(d.get("device_ids"),list) else [d.get("device_id")]
  if not 1<=len(ids)<=100:raise ValueError("Bitte 1 bis 100 Geräte angeben")
  ids=device_ids(ids);issued=[]
  with con() as c:
   c.execute("BEGIN IMMEDIATE")
   for ident in ids:
    dev=c.execute("SELECT id,name,enabled FROM devices WHERE id=?",(ident,)).fetchone()
    if not dev or not dev["enabled"]:raise ValueError("Gerät nicht gefunden oder deaktiviert")
    if c.execute("SELECT 1 FROM agents WHERE device_id=? AND status='active'",(ident,)).fetchone():raise ValueError(f"„{dev['name']}“ ist bereits registriert. Zuerst die Registrierung widerrufen (Neu registrieren).")
    prepared=c.execute("SELECT features FROM onboarding_devices WHERE device_id=?",(ident,)).fetchone()
    features=onboarding_clean_features({"features":json.loads(prepared["features"])} if prepared else d,onboarding_ctx())
    code,expires=agent_server.create_token(c,ident,u["username"],features)
    if not prepared:c.execute("INSERT OR IGNORE INTO onboarding_devices(device_id,batch_id,created_by,created_at,features) VALUES(?,?,?,?,?)",(ident,"",u["username"],now(),json.dumps(features)))
    onboarding.reset_progress(c,ident)
    issued.append({"device_id":ident,"name":dev["name"],"code":code,"expires_at":expires})
  audit(u,"agent_token",[x["device_id"] for x in issued],{"devices":len(issued),"errors":0})
  server=settings["server_names"][0];return respond(start,"201 Created",{"codes":issued,"server":server,"tls_sha256":tls_fingerprint(),"ttl_seconds":agent_server.TOKEN_TTL})
 if path=="/api/onboarding/revoke-code" and method=="POST":
  ids=device_ids([d.get("device_id")]);discard=d.get("discard") is True
  with con() as c:
   n=c.execute("DELETE FROM enrollment_tokens WHERE device_id=? AND used_at IS NULL",(ids[0],)).rowcount
   if discard and not c.execute("SELECT 1 FROM agents WHERE device_id=?",(ids[0],)).fetchone():
    if c.execute("DELETE FROM devices WHERE id=? AND host LIKE 'pending-%'",(ids[0],)).rowcount==1:forget_device(c,ids[0])
  audit(u,"agent_code_widerrufen",ids,{"devices":n,"errors":0,"discarded":discard});return respond(start,"200 OK",{"revoked":n,"discarded":discard})
 if path=="/api/onboarding/features" and method=="POST":
  ids=device_ids([d.get("device_id")]);features=onboarding_clean_features(d,onboarding_ctx())
  with con() as c:
   c.execute("UPDATE onboarding_devices SET features=? WHERE device_id=?",(json.dumps(features),ids[0]))
   c.execute("UPDATE agents SET features=? WHERE device_id=?",(json.dumps(features),ids[0]))
   c.execute("UPDATE enrollment_tokens SET features=? WHERE device_id=? AND used_at IS NULL",(json.dumps(features),ids[0]))
  audit(u,"geraet_funktionen",ids,{"features":features});return respond(start,"200 OK",{"features":features})
 return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
def db_rows(sql,args=()):
 with con() as c:return c.execute(sql,args).fetchall()
SCHOOL_CACHE={"key":None,"at":0.0,"document":None}
def school_config_cached():
 """Die signierte Schulkonfiguration wird je Eingangsstand (Zertifikate, Schlüssel, Namen, Version) höchstens alle fünf Minuten neu erzeugt: Der öffentliche Abruf startet sonst bei jeder Anfrage mehrere openssl-Prozesse."""
 ctx=onboarding_ctx()
 def stamp(path):
  try:return Path(path).stat().st_mtime_ns
  except OSError:return None
 key=(stamp(ctx["tls_cert"]),stamp(Path(ctx["agent_pki"])/"ca.crt"),json.dumps(ctx["agent_cfg"] or {},sort_keys=True),ctx["https_port"],ctx["version"],tuple(sorted(str(p) for p in onboarding.trust_keys(ctx["trust_dirs"]))))
 if SCHOOL_CACHE["key"]==key and SCHOOL_CACHE["document"] is not None and time.monotonic()-SCHOOL_CACHE["at"]<300:return SCHOOL_CACHE["document"]
 document=onboarding.build_school_config(ctx);SCHOOL_CACHE.update(key=key,at=time.monotonic(),document=document);return document
def setup_public(env,start,path):
 """Öffentliche Einrichtungsseite: nur Version, Paket, Prüfhinweise und die öffentliche Schulkonfiguration. Keine Gerätedaten, Codes oder Benutzer."""
 if path in ("/setup","/setup/"):
  raw=(Path(__file__).parent/"static/setup.html").read_bytes()
  start("200 OK",[("Content-Type","text/html; charset=utf-8"),("Content-Length",str(len(raw))),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff"),("Referrer-Policy","no-referrer"),
   ("Content-Security-Policy","default-src 'none'; img-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")]);return [raw]
 if path=="/setup/info.json":return respond(start,"200 OK",onboarding.public_info(onboarding_ctx()))
 if path=="/setup/school-config.json":
  try:document=school_config_cached()
  except ValueError as e:return respond(start,"503 Service Unavailable",{"error":str(e)})
  raw=json.dumps(document,indent=1,ensure_ascii=True).encode()
  start("200 OK",[("Content-Type","application/json"),("Content-Length",str(len(raw))),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff"),("Content-Disposition",'attachment; filename="schulkonfiguration.json"')]);return [raw]
 return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
def setup_package(env,start):
 """Setup-Paket für genau den Computer, zu dem der Code gehört. Ohne gültigen Code gibt es nichts; der Code wird erst bei der Einrichtung verbraucht."""
 d=body(env)
 try:code=agent_server.peek_code(con,d.get("code") if isinstance(d,dict) else None,enroll_address(env))
 except agent_server.EnrollLocked as e:return respond(start,"429 Too Many Requests",{"error":f"Zu viele Fehlversuche. Bitte {e.wait} Sekunden warten."},[("Retry-After",str(e.wait))])
 package=onboarding_ctx().get("package")
 if not package:return respond(start,"503 Service Unavailable",{"error":"Auf dem Server liegt kein Installationspaket"})
 try:raw=onboarding.personal_package((client_dir()/package["file"]).read_bytes(),school_config_cached(),code,int(time.time()))
 except (OSError,ValueError) as e:return respond(start,"503 Service Unavailable",{"error":str(e)})
 start("200 OK",[("Content-Type","application/vnd.debian.binary-package"),("Content-Length",str(len(raw))),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff"),("Content-Disposition",'attachment; filename="schullinux-setup.deb"')]);return [raw]
def update_api(env,start,path,method):
 """Verwaltung der zentralen Agent-Updates; ausschließlich Administratoren (docs/AGENT_UPDATE.md)."""
 def names():
  with con() as c:return {r["id"]:r["name"] for r in c.execute("SELECT id,name FROM devices")}
 if path=="/api/agent-updates" and method=="GET":
  protect_read(env,True)
  with con() as c:
   rooms={r["id"]:r["name"] for r in c.execute("SELECT id,name FROM rooms")};data=agent_update.overview(c,VERSION,{},rooms)
  return respond(start,"200 OK",data)
 if path=="/api/agent-updates/history" and method=="GET":
  protect_read(env,True)
  with con() as c:return respond(start,"200 OK",{"history":agent_update.history(c,{r["id"]:r["name"] for r in c.execute("SELECT id,name FROM devices")})})
 if method!="POST":return None
 u=protect(env,True);d=body(env)
 if not isinstance(d,dict):raise ValueError("Anfrage ungültig")
 if path=="/api/agent-updates/rescan":
  with con() as c:result=agent_update.scan(c,VERSION,u["username"])
  audit(u,"agent_paket_pruefen",[],{"devices":len(result["found"]),"errors":len(result["problems"])});return respond(start,"200 OK",result)
 if path=="/api/agent-updates/approve":
  version=d.get("version")
  if not isinstance(version,str) or not agent_update.VERSION.fullmatch(version):raise ValueError("Version ungültig")
  with con() as c:changed=agent_update.approve(c,version,u["username"])
  audit(u,"agent_paket_freigeben",[],{"version":version,"devices":0});return respond(start,"200 OK",{"ok":True,"changed":changed})
 if path=="/api/agent-updates/start":
  with con() as c:
   ids=resolve_update_targets(c,d)
   latest=agent_update.latest_approved(c,VERSION);version=d.get("version") or (latest["version"] if latest else "")
   if not isinstance(version,str) or not agent_update.VERSION.fullmatch(version):raise ValueError("Keine freigegebene Version vorhanden")
   not_before=d.get("not_before")
   if not_before is not None and (type(not_before) is not int):raise ValueError("Zeitpunkt ungültig")
   c.execute("BEGIN IMMEDIATE")
   run,created,skipped=agent_update.create_run(c,u["username"],version,"update",ids,not_before=not_before,pilot=d.get("pilot") is True,max_parallel=d.get("max_parallel") or agent_update.DEFAULT_PARALLEL)
  agent_update.wake()
  audit(u,"agent_update_start",created,{"version":version,"devices":len(created),"errors":len(skipped)});return respond(start,"200 OK",{"run":run,"created":created,"skipped":skipped,"version":version})
 if path=="/api/agent-updates/restore":
  with con() as c:
   ids=device_ids(d.get("device_ids"));c.execute("BEGIN IMMEDIATE")
   run,created,skipped=agent_update.create_run(c,u["username"],"","restore",ids,max_parallel=agent_update.DEFAULT_PARALLEL)
  agent_update.wake();audit(u,"agent_wiederherstellen",created,{"devices":len(created),"errors":len(skipped)});return respond(start,"200 OK",{"run":run,"created":created,"skipped":skipped})
 if path=="/api/agent-updates/retry":
  ids=device_ids(d.get("device_ids"))
  with con() as c:
   c.execute("BEGIN IMMEDIATE");results=agent_update.retry(c,u["username"],ids)
  agent_update.wake();created=[x for r in results for x in r[1]]
  audit(u,"agent_update_wiederholen",created,{"devices":len(created),"errors":0});return respond(start,"200 OK",{"created":created})
 if path=="/api/agent-updates/cancel":
  job,run=d.get("job_id"),d.get("run_id")
  if not (isinstance(job,str) and re.fullmatch(r"[0-9a-f]{32}",job)) and not (isinstance(run,str) and re.fullmatch(r"[0-9a-f]{32}",run)):raise ValueError("Auftrag oder Verteilung angeben")
  with con() as c:n=agent_update.cancel(c,job if isinstance(job,str) else None,run if isinstance(run,str) and not isinstance(job,str) else None)
  audit(u,"agent_update_verwerfen",[],{"devices":n,"errors":0});return respond(start,"200 OK",{"cancelled":n})
 if path in ("/api/agent-updates/release","/api/agent-updates/resume"):
  run=d.get("run_id")
  if not isinstance(run,str) or not re.fullmatch(r"[0-9a-f]{32}",run):raise ValueError("Verteilung ungültig")
  with con() as c:n=agent_update.release_run(c,run)
  if not n:raise ValueError("Die Verteilung wartet auf keine Freigabe")
  agent_update.wake();audit(u,"agent_update_freigabe",[],{"devices":0,"errors":0});return respond(start,"200 OK",{"ok":True})
 return None
def resolve_update_targets(c,d):
 """Geräte aus device_ids, room_id oder all_outdated."""
 if d.get("all_outdated") is True:
  latest=agent_update.latest_approved(c,VERSION)
  if not latest:raise ValueError("Keine freigegebene Version vorhanden")
  ids=[r["device_id"] for r in c.execute("SELECT a.device_id,a.version FROM agents a JOIN devices dv ON dv.id=a.device_id WHERE dv.enabled=1 AND a.status='active'") if agent_update.vtuple(r["version"])<agent_update.vtuple(latest["version"])]
  if not ids:raise ValueError("Es gibt keine veralteten Geräte")
  return ids
 if d.get("room_id") is not None:
  if type(d["room_id"]) is not int:raise ValueError("Raum ungültig")
  ids=[r["id"] for r in c.execute("SELECT id FROM devices WHERE room_id=? AND enabled=1",(d["room_id"],))]
  if not ids:raise ValueError("Der Raum enthält keine aktiven Geräte")
  return ids
 return device_ids(d.get("device_ids"))
def system_services():
 """Zusätzlich zu schullinux und nginx: der Veyon-Dienst nur dort, wo die Betriebsart ihn noch braucht."""
 with con() as c:mode=agent_server.control_mode(c)
 return () if mode=="agent-only" else ("veyon",)
def system_extra():
 """0.17.0: Übertragungsplätze, Speicher und Zertifikate für die Systemübersicht."""
 with con() as c:
  q=c.execute("SELECT COALESCE(SUM(state='queued'),0),COALESCE(SUM(state IN ('running','cancelling')),0) FROM transfer_jobs WHERE state IN ('queued','running','cancelling')").fetchone()
  settings=storage.get_all(c);reserved=storage.reserved_total(c);library_bytes=library.committed(c)[0];certs={"ok":0,"bald":0,"abgelaufen":0,"ausstehend":0,"nicht_unterstuetzt":0}
  for a in agent_server.list_agents(c):
   key=str((a.get("certificate") or {}).get("state","")).replace(" ","_").replace("ü","ue")
   if key in certs:certs[key]+=1
 try:usage=shutil.disk_usage(DATA);free=usage.free
 except OSError:free=0
 return {"transfers":{"queued":q[0],"running":q[1],"slots_used":transfers.active(),"slots_total":settings["lanes"]},"storage":{"free_bytes":free,"reserved_bytes":reserved,"library_bytes":library_bytes},"zertifikate":certs}
def storage_overview():
 now_ts=int(time.time())
 with con() as c:
  settings=storage.get_all(c);items=retention_items(c,now_ts)
  usage={"uploads":0,"collections":0,"exams":0,"library":library.committed(c)[0],"partial":c.execute("SELECT COALESCE(SUM(received),0) FROM upload_sessions WHERE state IN ('open','verifying')").fetchone()[0]}
  protected=[]
  for it in items:
   if it["kind"]=="leftover":usage["partial"]+=0;continue
   usage[it["category"]]+=it["size"]
   if it["category"]=="exams" and not (it.get("confirmed") and it.get("secured")):protected.append({"id":it["id"],"exam":it["exam_id"],"size":it["size"],"status":it.get("status"),"confirmed":it.get("confirmed"),"secured":it.get("secured"),"reason":"nicht bestätigt" if not it.get("confirmed") else "unvollständig gesichert"})
  reserved=storage.reserved_total(c)
  view={k:{"value":settings[k],"default":storage.SETTINGS[k][0],"min":storage.SETTINGS[k][1],"max":storage.SETTINGS[k][2]} for k in storage.SETTINGS}
 try:fs=shutil.disk_usage(DATA);free,total=fs.free,fs.total
 except OSError:free=total=0
 return {"settings":view,"usage":{**usage,"free_bytes":free,"total_bytes":total,"reserved_bytes":reserved},"expiring":retention_expiring({"role":"administrator","username":""},now_ts),"protected_exams":protected}
def csv_cell(value):
 text="" if value is None else str(value)
 return "'"+text if text[:1] in ("=","+","-","@","\t","\r") else text
def lib_item(d):
 current=next((v for v in d["versions"] if v["version"]==d["current_version"]),None)
 return {"id":d["id"],"title":d["title"],"description":d["description"],"category":d["category"],"owner":d["owner_name"],"owner_id":d["owner_id"],"current_version":d["current_version"],
  "size":current["size"] if current else 0,"sha256":current["sha256"] if current else "","versions":d["versions"],"created_at":d["created_at"],"updated_at":d["updated_at"]}
def row_owner(c,uid):
 return c.execute("SELECT owner_id FROM upload_sessions WHERE id=?",(uid,)).fetchone()[0]
def api(env,start):
 path=env["PATH_INFO"]; method=env["REQUEST_METHOD"]
 if path=="/api/health":return respond(start,"200 OK",{"status":"ok","version":VERSION})
 if path=="/api/system" and method=="GET":
  protect_read(env,True)
  return respond(start,"200 OK",{**sysmon.snapshot(con,agent_server,DATA,DB,VERSION,extra_services=system_services()),**system_extra()})
 if path=="/api/login" and method=="POST":
  d=body(env); login_name=d.get("username","")
  if not isinstance(login_name,str) or not isinstance(d.get("password",""),str):raise ValueError("Anmeldedaten ungültig")
  key="login:"+login_name[:100]
  with ACCOUNT_LOCK,con() as c:
   # Sperrprüfung und Zählung im selben Block: parallele Anfragen können die Sperre nicht unterlaufen.
   wait=LOGIN_THROTTLE.retry_after(key)
   if wait:return respond(start,"429 Too Many Requests",{"error":f"Zu viele fehlgeschlagene Anmeldungen. Bitte in {wait} Sekunden erneut versuchen."},[("Retry-After",str(wait))])
   u=c.execute("SELECT * FROM users WHERE username=?",(login_name,)).fetchone()
   # Unbekannte Namen kosten dieselbe Rechenzeit wie ein falsches Passwort (keine Benutzer-Enumeration über die Antwortzeit).
   if not password_ok(d.get("password",""),u["password"] if u else DUMMY_HASH) or not u:
    LOGIN_THROTTLE.failure(key,known=bool(u));return respond(start,"401 Unauthorized",{"error":"Anmeldung fehlgeschlagen"})
   LOGIN_THROTTLE.success(key)
   token,csrf=secrets.token_urlsafe(32),secrets.token_urlsafe(24); c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(token,u["id"],csrf,int(time.time())+TTL))
  return respond(start,"200 OK",{"user":{"username":u["username"],"role":u["role"]},"csrf":csrf},[("Set-Cookie",session_cookie(token))])
 if path=="/api/logout" and method=="POST":
  protect(env)
  jar=cookies.SimpleCookie(env.get("HTTP_COOKIE","")); token=jar.get("slmc_session")
  if token:
   u=current(env)
   with ACCOUNT_LOCK,con() as c:agent_server.live_end(c,"username=?",(u["username"],));c.execute("DELETE FROM sessions WHERE token=?",(token.value,))
   agent_server.notify()
  return respond(start,"200 OK",{"ok":True},[("Set-Cookie",session_cookie("",0))])
 if path=="/api/me":
  u=current(env);return respond(start,"200 OK",{"user":{"id":u["id"],"username":u["username"],"role":u["role"]} if u else None})
 if path=="/api/me/password" and method=="POST":
  protect(env);d=body(env);new,old=d.get("new_password",""),d.get("current_password","")
  if not isinstance(old,str) or not isinstance(new,str) or len(old)>256 or len(new)>256:raise ValueError("Passwortangaben ungültig")
  with ACCOUNT_LOCK:
   u=protect(env)
   key="passwort:"+str(u["id"]);wait=LOGIN_THROTTLE.retry_after(key)
   if wait:return respond(start,"429 Too Many Requests",{"error":f"Zu viele Fehlversuche. Bitte in {wait} Sekunden erneut versuchen."},[("Retry-After",str(wait))])
   if not password_ok(old,u["password"]):LOGIN_THROTTLE.failure(key,known=True);return respond(start,"403 Forbidden",{"error":"Das aktuelle Passwort ist falsch"})
   LOGIN_THROTTLE.success(key)
   if len(new)<12:raise ValueError("Neues Passwort ungültig (mindestens 12 Zeichen)")
   if new==old:raise ValueError("Das neue Passwort muss sich vom aktuellen unterscheiden")
   token,csrf=secrets.token_urlsafe(32),secrets.token_urlsafe(24)
   with con() as c:
    c.execute("UPDATE users SET password=? WHERE id=?",(password_hash(new),u["id"]));c.execute("DELETE FROM sessions WHERE user_id=?",(u["id"],));c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(token,u["id"],csrf,int(time.time())+TTL));agent_server.live_end(c,"username=?",(u["username"],))
  agent_server.notify()
  audit(u,"eigenes_passwort",[u["id"]],{"sessions_renewed":True});return respond(start,"200 OK",{"ok":True,"csrf":csrf},[("Set-Cookie",session_cookie(token))])
 if path.startswith("/api/onboarding/"):return onboarding_api(env,start,path,method)
 if path.startswith("/api/agent-updates"):
  r=update_api(env,start,path,method)
  if r is not None:return r
 if path=="/api/agents/enroll" and method=="POST":
  # Ohne Sitzung: der Einmal-Code ist die Berechtigung.
  settings=agent_server.config()
  if not settings:raise PermissionError("Die Agent-Registrierung ist nicht eingerichtet")
  d=body(env)
  if not isinstance(d,dict):raise ValueError("Anfrage ungültig")
  try:device_id,certificate,ca=agent_server.enroll(con,DATA,settings["server_names"],d.get("token") if d.get("token") is not None else d.get("code"),d.get("csr"),d.get("hostname"),d.get("ssh_host_keys"),address=enroll_address(env))
  except agent_server.EnrollLocked as e:return respond(start,"429 Too Many Requests",{"error":str(e)+f"; bitte {e.wait} Sekunden warten"},[("Retry-After",str(e.wait))])
  except PermissionError:
   count=agent_server.enroll_audit_due()
   if count:audit({"username":"agent"},"agent_registrierung_fehlgeschlagen",[],{"devices":0,"errors":count})  # count: Versuche seit dem letzten Eintrag
   raise
  with con() as c:onboarding.note_enrolled(c,device_id)
  audit({"username":"agent"},"agent_registriert",[device_id],{})
  server=settings["server_names"][0];server=f"[{server}]" if ":" in server else server
  return respond(start,"201 Created",{"device_id":device_id,"certificate":certificate,"ca_certificate":ca,"agent_url":f"https://{server}:{settings['port']}",**enrollment_extras(device_id)})
 if path=="/api/server-info" and method=="GET":
  protect_read(env,True);settings=agent_server.config() or {}
  return respond(start,"200 OK",{"version":VERSION,"agent_enabled":bool(settings),"server_names":settings.get("server_names",[]),"agent_port":settings.get("port",8444),"tls_sha256":tls_fingerprint(),
   "client_package":client_package_info()})
 if path=="/api/enrollments" and method=="GET":
  protect_read(env,True);now_=int(time.time())
  with con() as c:rows=[dict(x) for x in c.execute("SELECT e.device_id,e.created_by,e.created_at,e.expires_at,e.used_at,d.name FROM enrollment_tokens e JOIN devices d ON d.id=e.device_id WHERE e.used_at IS NULL AND e.expires_at>? ORDER BY e.expires_at",(now_,))]
  return respond(start,"200 OK",{"enrollments":rows})
 if path=="/api/agents" and method=="GET":
  u=protect_read(env)
  with con() as c:agents=agent_server.list_agents(c,u["role"]=="administrator")
  return respond(start,"200 OK",{"enabled":bool(agent_server.config()),"agents":agents})
 if path=="/api/jobs" and method=="GET":
  u=protect_read(env);batch=(parse_qs(env.get("QUERY_STRING","")).get("batch") or [""])[0]
  if batch and not re.fullmatch(r"[0-9a-f]{32}",batch):raise ValueError("Ungültige Stapel-ID")
  with con() as c:return respond(start,"200 OK",agent_server.list_jobs(c,u["username"],u["role"]=="administrator",batch or None))
 if path=="/api/control-mode" and method=="GET":
  protect_read(env)
  with con() as c:mode=agent_server.control_mode(c)
  return respond(start,"200 OK",{"mode":mode,"modes":list(agent_server.CONTROL_MODES),"agent_enabled":bool(agent_server.config())})
 if path=="/api/app-catalog" and method=="GET":
  u=protect_read(env);return respond(start,"200 OK",{"apps":app_catalog(u["role"]=="administrator")})
 if path=="/api/device-selection" and method=="GET":
  u=protect_read(env)
  return respond(start,"200 OK",{"device_ids":stored_selection(u["id"])})
 if path=="/api/audit" and method=="GET":
  protect_read(env,True);q=parse_qs(env.get("QUERY_STRING",""))
  try:limit=max(1,min(500,int((q.get("limit") or ["200"])[0])))
  except ValueError:raise ValueError("Ungültiges Limit")
  needle=(q.get("action") or [""])[0][:60];sql="SELECT id,at,username,action,targets,result FROM audit"+(" WHERE action LIKE ? ESCAPE '\\'" if needle else "")+" ORDER BY id DESC LIMIT ?"
  args=([ "%"+needle.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"] if needle else [])+[limit]
  with con() as c:rows=[dict(x) for x in c.execute(sql,args)]
  for x in rows:
   try:t=json.loads(x["targets"]);x["target_count"]=len(t) if isinstance(t,list) else 0
   except ValueError:x["target_count"]=0
   try:r=json.loads(x["result"]);x["summary"]={"devices":len(r),"errors":sum(1 for i in r if isinstance(i,dict) and i.get("ok") is False)} if isinstance(r,list) else {"devices":int(r["devices"]),"errors":int(r.get("errors",0))} if isinstance(r,dict) and isinstance(r.get("devices"),int) else None
   except ValueError:x["summary"]=None
   del x["targets"],x["result"]
  return respond(start,"200 OK",{"entries":rows})
 if path=="/api/inventory" and method=="GET":
  u=current(env)
  if not u:raise PermissionError("Anmeldung erforderlich")
  with con() as c:
   devs=[dict(x) for x in c.execute("SELECT d.id,d.name,d.host,d.mac,d.room_id,d.enabled,d.created_at,r.name room FROM devices d LEFT JOIN rooms r ON r.id=d.room_id ORDER BY r.name,d.name")]
   if u["role"]!="administrator":
    for x in devs:x.pop("mac",None)
   return respond(start,"200 OK",{"rooms":[dict(x) for x in c.execute("SELECT * FROM rooms ORDER BY name")],"devices":devs})
 if path=="/api/users" and method=="GET":
  protect_read(env,True)
  with con() as c:return respond(start,"200 OK",{"users":[dict(x) for x in c.execute("SELECT id,username,role,created_at FROM users ORDER BY username")]})
 if path=="/api/screenshots" and method=="POST":
  user=protect(env); ids=device_ids(body(env).get("device_ids",[]))
  if not ids or len(ids)>50:raise ValueError("1 bis 50 Geräte auswählen")
  devices=selected_devices(ids)
  if not devices:raise ValueError("Keine aktiven Geräte ausgewählt")
  archive=tempfile.TemporaryFile()
  errors=[]
  images,mode_,able_=agent_images(user,devices,1280,"png")
  def capture(d):
   found=images.get(d["id"])
   if isinstance(found,str):raise RuntimeError(found)
   if found is None and mode_=="agent-only":raise RuntimeError("Der Agent dieses Geräts ist nicht verbunden")
   raw,kind=found if found else screen_image(d["host"])
   if len(raw)>20*1024*1024:raise RuntimeError("Ungültiges Bildschirmformat")
   # Serverzeit mit UTC-Versatz, im Dateinamen ohne Doppelpunkte.
   return raw,kind,datetime.now().astimezone()
  try:
   captured={}
   with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as z:
    with POOL_PROBE as pool:
     for offset in range(0,len(devices),8):
      futures={pool.submit(capture,d):d for d in devices[offset:offset+8]}
      for future in as_completed(futures):
       d=futures[future]
       try:
        raw,kind,at=future.result()
        filename=f"{d['id']}-"+re.sub(r"[^a-zA-Z0-9_-]","_",d["name"])[:80]+f"-{at:%Y-%m-%dT%H-%M-%S%z}.{kind}"
        z.writestr(filename,raw);captured[filename]=at.isoformat(timespec="seconds")
       except Exception as e:
        LOG.warning("Screenshot von %s fehlgeschlagen: %s",d["host"],e);errors.append({"id":d["id"],"name":d["name"],"error":str(e)[:200] if isinstance(e,RuntimeError) else "Bildschirm nicht verfügbar"})
    z.writestr("Ergebnis.json",json.dumps({"captured":captured,"errors":errors},ensure_ascii=False))
   audit(user,"screenshots",ids,{"errors":errors})
   size=archive.tell();archive.seek(0)
   start("200 OK",[("Content-Type","application/zip"),("Content-Length",str(size)),("Content-Disposition",'attachment; filename="SchulLinux-Screenshots.zip"'),("Cache-Control","no-store")])
   return FileWrapper(archive,65536)
  except BaseException:
   archive.close();raise
 if path=="/api/devices/status" and method=="GET":
  if not current(env):raise PermissionError("Anmeldung erforderlich")
  # Online heißt: Der Agent hat sich gemeldet (0.13.0). Nur außerhalb von agent-only prüft der Server zusätzlich den Veyon-Port.
  with con() as c:
   devices=[dict(x) for x in c.execute("SELECT id,host FROM devices WHERE enabled=1")];mode=agent_server.control_mode(c)
   agents={a["device_id"]:a for a in agent_server.list_agents(c)}
  results={d["id"]:{"online":True,"via":"agent"} for d in devices if agents.get(d["id"],{}).get("state")=="verbunden"}
  rest=[d for d in devices if d["id"] not in results]
  if mode=="agent-only":
   for d in rest:results[d["id"]]={"online":False,"via":None,"agent":agents[d["id"]]["state"] if d["id"] in agents else "nicht registriert"}
   return respond(start,"200 OK",{"devices":results})
  port=int(config().get("service_port",11100))
  def check(d):
   try:
    with socket.create_connection((d["host"],port),timeout=1.5):return d["id"],{"online":True,"via":"veyon"}
   except OSError as e:return d["id"],{"online":False,"via":None,"error":e.__class__.__name__}
  with POOL_PROBE as pool:
   for future in as_completed([pool.submit(check,d) for d in rest]):
    key,value=future.result();results[key]=value
  return respond(start,"200 OK",{"devices":results})
 if path=="/api/files/upload" and method=="POST":
  user,stored,filename=save_upload(env)
  return respond(start,"201 Created",{"file_id":stored.name,"filename":filename,"bytes":stored.stat().st_size})
 if path=="/api/files/distribute" and method=="POST":
  d=body(env);user=protect(env);file_id=str(d.get("file_id",""));ids=device_ids(d.get("device_ids",[]))
  if not uploads.valid_file_id(file_id):raise ValueError("Datei ungültig")
  local=(DATA/"uploads"/file_id).resolve();root=(DATA/"uploads").resolve()
  if root not in local.parents or not local.is_file():raise ValueError("Upload nicht gefunden")
  devices=selected_devices(ids)
  if not devices:raise ValueError("Keine aktiven Empfänger ausgewählt")
  items=[{"device_id":x["id"],"device_name":x["name"],"file_name":safe_filename(local.name.split("-",1)[1]),"source_kind":"upload","source_ref":file_id,"size":local.stat().st_size} for x in devices]
  with con() as c:job=tw().submit(c,user,"distribute",items)
  return respond(start,"202 Accepted",{"id":job,"state":"queued","status":f"/api/transfers/{job}","results":[]})
 if path=="/api/files/collect" and method=="POST":
  d=body(env);user=protect(env);ids=device_ids(d.get("device_ids",[]));devices=selected_devices(ids)
  if not devices:raise ValueError("Keine aktiven Geräte ausgewählt")
  items=[{"device_id":x["id"],"device_name":x["name"],"source_kind":"device"} for x in devices]
  with con() as c:job=tw().submit(c,user,"collect",items)
  return respond(start,"202 Accepted",{"id":job,"state":"queued","status":f"/api/transfers/{job}","results":[]})
 if path=="/api/transfers" and method=="GET":
  u=protect_read(env)
  with con() as c:return respond(start,"200 OK",{"transfers":transfers.list_jobs(c,u["id"],u["role"]=="administrator")})
 m=re.fullmatch(r"/api/transfers/([0-9a-f]{32})(?:/(cancel|retry))?",path)
 if m:
  job_id,action=m.groups()
  if action is None and method=="GET":
   u=protect_read(env)
   with con() as c:return respond(start,"200 OK",tw() and transfers.get(c,job_id,u["id"],u["role"]=="administrator"))
  if action=="cancel" and method=="POST":
   u=protect(env)
   with con() as c:state=tw().cancel(c,job_id,u["id"],u["role"]=="administrator")
   return respond(start,"200 OK",{"id":job_id,"state":state})
  if action=="retry" and method=="POST":
   d=body(env);u=protect(env)
   with con() as c:new=tw().retry(c,job_id,u,u["role"]=="administrator",d.get("items"))
   return respond(start,"202 Accepted",{"id":new,"retry_of":job_id,"state":"queued","status":f"/api/transfers/{new}"})
 if path=="/api/uploads" and method=="POST":
  d=body(env);u=protect(env)
  purpose=d.get("purpose","transfer")
  if purpose not in ("transfer","library"):raise ValueError("Zweck ungültig")
  with con() as c:out=tw() and uploads.create(c,u["id"],u["username"],purpose,d.get("filename",""),d.get("size"),d.get("sha256",""),library_used=library.committed if purpose=="library" else None)
  return respond(start,"200 OK" if out["resumed"] else "201 Created",out)
 m=re.fullmatch(r"/api/uploads/([0-9a-f]{32})",path)
 if m:
  uid=m.group(1)
  if method in ("GET","HEAD"):
   u=protect_read(env);tw()
   with con() as c:out=uploads.status(c,u["id"],uid,u["role"]=="administrator")
   return respond(start,"200 OK",out,[("X-Upload-Offset",str(out["received"]))])
  if method=="DELETE":
   u=protect(env);tw()
   with con() as c:uploads.abort(c,u["id"],uid,u["role"]=="administrator")
   return respond(start,"200 OK",{"id":uid,"state":"aborted"})
  if method=="PUT":
   u=protect(env);tw()
   chunk=UploadBody(env["wsgi.input"],int(env.get("CONTENT_LENGTH") or 0))
   try:
    rng=re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",env.get("HTTP_CONTENT_RANGE",""))
    if not rng:raise ValueError("Content-Range ungültig (bytes a-b/gesamt)")
    a,b,total=map(int,rng.groups());length=int(env.get("CONTENT_LENGTH") or 0)
    if b<a or length!=b-a+1:raise ValueError("Content-Length passt nicht zu Content-Range")
    with con() as c:
     row=uploads.status(c,u["id"],uid,u["role"]=="administrator")
     if total!=row["size"]:raise ValueError("Gesamtgröße passt nicht zur Sitzung")
     with upload_writer(UPLOAD_CHUNK_WAIT),transfer_lane("upload",wait=UPLOAD_CHUNK_WAIT):received=uploads.put_chunk(c,row_owner(c,uid),uid,a,chunk,length)
     out={"id":uid,"received":received,"size":row["size"],"state":"open"}
     if received==row["size"] and row["purpose"]=="transfer":
      uploads.finalize(c,row_owner(c,uid),uid);file_id=f"{uuid.uuid4().hex}-{row['filename']}";directory=DATA/"uploads";directory.mkdir(mode=0o700,parents=True,exist_ok=True)
      uploads.consume(c,uid,directory/file_id);out.update(state="consumed",file_id=file_id,filename=row["filename"],bytes=row["size"])
     elif received==row["size"]:uploads.finalize(c,row_owner(c,uid),uid);out["state"]="complete"  # Bibliothek: Prüfsumme prüfen; create_item/add_version übernehmen die Datei
   finally:chunk.drain()
   return respond(start,"200 OK",out)
 m=re.fullmatch(r"/api/files/collections/([0-9a-f]{32})\.zip",path)
 if m and method=="GET":
  user=current(env)
  if not user:raise PermissionError("Anmeldung erforderlich")
  with con() as c: entry=c.execute("SELECT username FROM transfers WHERE id=? AND kind='collect'",(m.group(1),)).fetchone()
  if not entry or (user["role"]!="administrator" and entry["username"]!=user["username"]): return respond(start,"404 Not Found",{"error":"Archiv nicht gefunden"})
  archive=(DATA/"collections"/f"{m.group(1)}.zip").resolve(); root=(DATA/"collections").resolve()
  if root not in archive.parents or not archive.is_file():return respond(start,"404 Not Found",{"error":"Archiv nicht gefunden"})
  with con() as c:lost=c.execute("SELECT 1 FROM archive_meta WHERE id=? AND status='beschaedigt'",(m.group(1),)).fetchone()
  if lost or not archive.stat().st_size:return respond(start,"409 Conflict",{"error":exams_close.ARCHIVE_LOST})
  return download_tracked(start,archive,"schullinux-abgaben.zip",env,m.group(1))
 if path=="/api/retention" and method=="GET":
  u=protect_read(env)
  with con() as c:return respond(start,"200 OK",{**retention_status(c),"editable":u["role"]=="administrator"})
 if path=="/api/retention/expiring" and method=="GET":
  u=protect_read(env);items=retention_expiring(u)
  if (parse_qs(env.get("QUERY_STRING","")).get("format") or [""])[0]=="csv":
   import csv,io
   cols=("id","category","kind","size","expires_at","expired","exam","exam_title","archive_status","downloaded","confirmed","blocked_until_downloaded");buf=io.StringIO();w=csv.writer(buf);w.writerow(cols)
   for it in items:w.writerow([csv_cell(it.get(k)) for k in cols])
   raw=buf.getvalue().encode("utf-8")
   start("200 OK",[("Content-Type","text/csv; charset=utf-8"),("Content-Disposition",'attachment; filename="ablaufliste.csv"'),("Content-Length",str(len(raw))),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff")]);return [raw]
  return respond(start,"200 OK",{"now":int(time.time()),"days":RETENTION_WARN_DAYS,"items":items})
 d=body(env) if method in ("POST","PUT","DELETE","PATCH") else {}
 if path=="/api/library/usage" and method=="GET":
  u=protect_read(env);lu=lib_user(u)
  with con() as c:use=library.usage(c,lu)
  owners=use.get("owners") or [{"owner_id":u["id"],"owner_name":u["username"],"bytes":use["used_own"],"items":0}]
  return respond(start,"200 OK",{"total_bytes":use["used_total"],"quota_total":use["limit_total"],"used_own":use["used_own"],"quota_owner":use["limit_owner"],"by_owner":[{"owner":x["owner_name"],"owner_id":x["owner_id"],"bytes":x["bytes"],"quota":use["limit_owner"]} for x in owners]})
 if path=="/api/library" and method=="GET":
  u=protect_read(env);lu=lib_user(u);q=parse_qs(env.get("QUERY_STRING",""))
  def qv(k,default=""):return (q.get(k) or [default])[0]
  with con() as c:
   out=library.list_items(c,lu,qv("q"),qv("category"),int(qv("owner_id")) if qv("owner_id") else None,int(qv("limit","50")),int(qv("offset","0")))
   out["items"]=[lib_item(library.get_item(c,lu,i["id"])) for i in out["items"]]
  return respond(start,"200 OK",out)
 if path=="/api/library" and method=="POST":
  u=protect(env);tw()
  with con() as c:item=library.create_item(c,lib_user(u),d.get("title"),d.get("description",""),d.get("category",""),str(d.get("upload_id","")))
  return respond(start,"201 Created",lib_item(item))
 m=re.fullmatch(r"/api/library/([0-9a-f]{32})(?:/(download|verify|distribute|versions)(?:/(\d{1,6}))?)?",path)
 if m:
  item_id,sub,number=m.groups();tw()
  if sub is None and method=="GET":
   u=protect_read(env)
   with con() as c:return respond(start,"200 OK",lib_item(library.get_item(c,lib_user(u),item_id)))
  if sub is None and method=="PATCH":
   u=protect(env);lu=lib_user(u)
   with con() as c:library.update_item(c,lu,item_id,d.get("title"),d.get("description"),d.get("category"));item=library.get_item(c,lu,item_id)
   return respond(start,"200 OK",lib_item(item))
  if sub is None and method=="DELETE":
   u=protect(env)
   with con() as c:out=library.delete_item(c,lib_user(u),item_id)
   return respond(start,"200 OK",{"id":item_id,**out})
  if sub=="versions" and number is None and method=="POST":
   u=protect(env);lu=lib_user(u)
   with con() as c:library.add_version(c,lu,item_id,str(d.get("upload_id","")));item=library.get_item(c,lu,item_id)
   return respond(start,"201 Created",lib_item(item))
  if sub=="versions" and number is not None and method=="DELETE":
   u=protect(env)
   with con() as c:out=library.delete_version(c,lib_user(u),item_id,int(number))
   return respond(start,"200 OK",{"id":item_id,"version":int(number),**out})
  if sub=="download" and method=="GET":
   u=protect_read(env);version=(parse_qs(env.get("QUERY_STRING","")).get("version") or [""])[0]
   with con() as c:path_,filename,size,digest=library.open_for_download(c,lib_user(u),item_id,int(version) if version else None)
   return download(start,Path(path_),filename,env,"application/octet-stream")
  if sub=="verify" and method=="POST":
   u=protect(env)
   with con() as c:return respond(start,"200 OK",library.verify(c,lib_user(u),item_id,d.get("version")))
  if sub=="distribute" and method=="POST":
   u=protect(env);lu=lib_user(u);ids=device_ids(d.get("device_ids",[]));devices=selected_devices(ids)
   if not devices:raise ValueError("Keine aktiven Empfänger ausgewählt")
   with con() as c:
    src=library.source_for_distribution(c,lu,item_id,d.get("version"))
    items=[{"device_id":x["id"],"device_name":x["name"],"file_name":src["file_name"],"source_kind":"library","source_ref":src["source_ref"],"size":src["size"],"sha256":src["sha256"]} for x in devices]
    job=tw().submit(c,u,"distribute",items)
   return respond(start,"202 Accepted",{"id":job,"transfer_id":job,"state":"queued","status":f"/api/transfers/{job}","results":[]})
 if path=="/api/storage" and method=="GET":
  protect_read(env,True);return respond(start,"200 OK",storage_overview())
 if path=="/api/storage/settings" and method=="PUT":
  u=protect(env,True)
  if not isinstance(d,dict) or not d:raise ValueError("Einstellungen fehlen")
  clean={k:storage.clean_setting(k,v) for k,v in d.items()}
  with con() as c:
   merged={**storage.get_all(c),**clean}
   if merged["library_per_owner"]>merged["library_total"]:raise ValueError("Der Platz je Person darf den Gesamtplatz nicht überschreiten")
   if merged["lanes_exam_reserved"]>=merged["lanes"]:raise ValueError("Es muss mindestens ein Platz für normale Aufträge bleiben")
   for k,v in clean.items():storage.set_setting(c,k,v,u["username"])
  audit(u,"speicher_einstellungen",[],clean);return respond(start,"200 OK",{"settings":storage_overview()["settings"]})
 if path=="/api/storage/deletions" and method=="GET":
  protect_read(env,True);limit=max(1,min(int((parse_qs(env.get("QUERY_STRING","")).get("limit") or ["100"])[0]),500))
  with con() as c:rows=c.execute("SELECT * FROM deletion_log ORDER BY id DESC LIMIT ?",(limit,)).fetchall()
  return respond(start,"200 OK",{"items":[dict(r) for r in rows]})
 if path=="/api/storage/cleanup" and method=="POST":
  u=protect(env,True);dry=d.get("dry_run",True)
  if not isinstance(dry,bool):raise ValueError("dry_run muss true oder false sein")
  return respond(start,"200 OK",retention_run(dry_run=dry,actor=u["username"]))
 if path=="/api/device-selection" and method=="PUT":
  u=protect(env);ids=d.get("device_ids")
  if not isinstance(ids,list) or len(ids)>500 or not all(type(x) is int and 0<x<2**63 for x in ids):raise ValueError("Auswahl ungültig")
  with con() as c:
   known={r[0] for r in c.execute("SELECT id FROM devices")};ids=[x for x in dict.fromkeys(ids) if x in known]
   c.execute("INSERT OR REPLACE INTO device_selection VALUES(?,?,?)",(u["id"],json.dumps(ids),int(time.time())))
  return respond(start,"200 OK",{"device_ids":ids})
 if path=="/api/retention" and method=="PUT":
  u=protect(env,True)
  with con() as c:values=retention_save(c,d,u["username"])
  audit(u,"aufbewahrung_fristen",[],values);return respond(start,"200 OK",values)
 if path=="/api/control-mode" and method=="PUT":
  u=protect(env,True);mode=d.get("mode")
  if mode not in agent_server.CONTROL_MODES:raise ValueError("Betriebsart ungültig")
  with con() as c:agent_server.set_setting(c,"control_mode",mode,u["username"])
  audit(u,"betriebsart",[],{"mode":mode});return respond(start,"200 OK",{"mode":mode,"modes":list(agent_server.CONTROL_MODES),"agent_enabled":bool(agent_server.config())})
 if path=="/api/app-catalog" and method=="PUT":
  u=protect(env,True);apps=d.get("apps")
  if not isinstance(apps,list) or not 0<len(apps)<=100:raise ValueError("Programmliste ungültig")
  clean=[]
  for x in apps:
   if not isinstance(x,dict) or not isinstance(x.get("id"),str) or not agent_server.APP_ID.fullmatch(x["id"]) or type(x.get("enabled")) is not bool:raise ValueError("Programmeintrag ungültig")
   label=x.get("name",x["id"])
   if not isinstance(label,str) or not re.fullmatch(r"[\w äöüÄÖÜß.()+/-]{1,60}",label.strip()):raise ValueError("Programmname ungültig")
   clean.append((x["id"],label.strip(),int(x["enabled"])))
  with con() as c:
   if c.execute("SELECT COUNT(*) FROM app_catalog WHERE id NOT IN (%s)"%",".join("?"*len(clean)),[x[0] for x in clean]).fetchone()[0]+len({x[0] for x in clean})>100:raise ValueError("Höchstens 100 Programme")
   c.executemany("INSERT INTO app_catalog(id,name,enabled) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,enabled=excluded.enabled",clean)
  audit(u,"programmkatalog",[],{"apps":[{"id":x[0],"enabled":bool(x[2])} for x in clean]});return respond(start,"200 OK",{"apps":app_catalog(True)})
 m=re.fullmatch(r"/api/jobs/([0-9a-f]{32})/cancel",path)
 if m and method=="POST":
  u=protect(env)
  with con() as c:
   outcome=agent_server.cancel_job(c,m.group(1),u["username"],u["role"]=="administrator")
   row=c.execute("SELECT device_id FROM agent_jobs WHERE id=?",(m.group(1),)).fetchone()
  if outcome is None:return respond(start,"404 Not Found",{"error":"Auftrag nicht gefunden"})
  if not outcome:raise ValueError("Nur wartende Aufträge können verworfen werden")
  audit(u,"auftrag_abbrechen",[row["device_id"]],{"job":m.group(1)});return respond(start,"200 OK",{"ok":True,"status":"cancelled"})
 if path=="/api/enrollments" and method=="POST":
  u=protect(env,True);settings=agent_server.config()
  if not settings:raise ValueError("Die Agent-Registrierung ist nicht eingerichtet (siehe deployment/README.md)")
  device_name=name(d.get("name",""));room=d.get("room_id") or None;addr=d.get("host") or None
  if addr:addr=host(addr)
  features=agent_server.clean_features(d.get("features"))
  with con() as c:
   c.execute("BEGIN IMMEDIATE")
   if room is not None and not c.execute("SELECT 1 FROM rooms WHERE id=?",(room,)).fetchone():raise ValueError("Raum nicht gefunden")
   try:cur=c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES(?,?,?,?)",(device_name,addr or "pending-"+secrets.token_hex(6),room,now()))
   except sqlite3.IntegrityError:raise ValueError("Diese Adresse gehört bereits zu einem Gerät")
   code,expires=agent_server.create_token(c,cur.lastrowid,u["username"],features)
  audit(u,"agent_token",[cur.lastrowid],{"devices":1,"errors":0})
  return respond(start,"201 Created",{"device_id":cur.lastrowid,"code":code,"token":code,"expires_at":expires,"server":settings["server_names"][0],"tls_sha256":tls_fingerprint(),"features":features})
 if path=="/api/enrollments/revoke" and method=="POST":
  u=protect(env,True);ids=device_ids([d.get("device_id")])
  with con() as c:
   n=c.execute("DELETE FROM enrollment_tokens WHERE device_id=? AND used_at IS NULL",(ids[0],)).rowcount
   # Ein nie registriertes Gerät ohne Adresse bleibt nicht als Karteileiche zurück.
   c.execute("DELETE FROM devices WHERE id=? AND host LIKE 'pending-%' AND NOT EXISTS (SELECT 1 FROM agents WHERE device_id=?)",(ids[0],ids[0]))
  audit(u,"agent_code_widerrufen",ids,{"devices":n,"errors":0});return respond(start,"200 OK",{"revoked":n})
 if path in ("/api/agents/tokens","/api/agents/revoke") and method=="POST":
  u=protect(env,True);ids=device_ids([d.get("device_id")])
  if path.endswith("revoke"):
   with con() as c:n=agent_server.revoke(c,ids[0])
   agent_server.notify([ids[0]])  # nach dem Commit: die offene Meldung dieses Geräts erfährt den Widerruf sofort
   audit(u,"agent_sperren",ids,{"revoked":n})
   return respond(start,"200 OK",{"ok":True,"revoked":n})
  if not agent_server.config():raise ValueError("Die Agent-Registrierung ist nicht eingerichtet (siehe deployment/README.md)")
  if not selected_devices(ids):raise ValueError("Gerät nicht gefunden oder deaktiviert")
  with con() as c:token,expires=agent_server.create_token(c,ids[0],u["username"])
  audit(u,"agent_token",ids,{})
  return respond(start,"201 Created",{"token":token,"code":token,"expires_at":expires,"tls_sha256":tls_fingerprint()})
 if path=="/api/rooms" and method=="POST":
  protect(env,True)
  with con() as c:c.execute("INSERT INTO rooms(name,created_at) VALUES(?,?)",(name(d.get("name","")),now()))
  return respond(start,"201 Created",{"ok":True})
 if path=="/api/devices" and method=="POST":
  protect(env,True)
  with con() as c:c.execute("INSERT INTO devices(name,host,room_id,mac,created_at) VALUES(?,?,?,?,?)",(name(d.get("name","")),host(d.get("host","")),d.get("room_id") or None,mac_address(d.get("mac")),now()))
  return respond(start,"201 Created",{"ok":True})
 if path=="/api/users" and method=="POST":
  protect(env,True)
  if d.get("role") not in ("lehrkraft","administrator") or len(d.get("password",""))<12:raise ValueError("Rolle oder Passwort ungültig (mindestens 12 Zeichen)")
  with con() as c:c.execute("INSERT INTO users(username,password,role,created_at) VALUES(?,?,?,?)",(name(d.get("username","")),password_hash(d["password"]),d["role"],now()))
  return respond(start,"201 Created",{"ok":True})
 m=re.fullmatch(r"/api/(rooms|devices|users)/(\d+)",path)
 if m and method in ("PUT","DELETE"):
  u=protect(env,True);kind,rid=m.group(1),int(m.group(2));detail={};revoked=None;woke=False
  with ACCOUNT_LOCK,con() as c:
   protect(env,True)  # Rechte können sich geändert haben, während die Anfrage gewartet hat.
   if kind=="rooms":
    n=c.execute("UPDATE rooms SET name=? WHERE id=?",(name(d.get("name","")),rid)).rowcount if method=="PUT" else c.execute("DELETE FROM rooms WHERE id=?",(rid,)).rowcount
   elif kind=="devices":
    if method=="PUT":
     room=d.get("room_id") or None
     if room is not None and not c.execute("SELECT 1 FROM rooms WHERE id=?",(int(room),)).fetchone():raise ValueError("Raum nicht gefunden")
     if "mac" in d:mac=mac_address(d["mac"])
     else:
      old=c.execute("SELECT mac FROM devices WHERE id=?",(rid,)).fetchone();mac=old[0] if old else None
     n=c.execute("UPDATE devices SET name=?,host=?,room_id=?,enabled=?,mac=? WHERE id=?",(name(d.get("name","")),host(d.get("host","")),room,1 if d.get("enabled",True) else 0,mac,rid)).rowcount
     # Deaktiviert: Ansichten sofort beenden und protokollieren.
     if not d.get("enabled",True):agent_server.live_end(c,"device_id=?",(rid,));agent_server.cancel_device_jobs(c,rid,"device-disabled");woke=True
    else:
     gone=c.execute("SELECT host FROM devices WHERE id=?",(rid,)).fetchone()
     n=c.execute("DELETE FROM devices WHERE id=?",(rid,)).rowcount
     forget_device(c,rid)
     if gone and n and not gone["host"].startswith("pending-"):update_known_hosts(gone["host"],[])
   else:
    target=c.execute("SELECT * FROM users WHERE id=?",(rid,)).fetchone();n=1 if target else 0
    if target:
     admins=c.execute("SELECT COUNT(*) FROM users WHERE role='administrator'").fetchone()[0]
     if method=="DELETE":
      if rid==u["id"]:raise ValueError("Das eigene Konto kann nicht gelöscht werden")
      if target["role"]=="administrator" and admins<2:raise ValueError("Der letzte Administrator kann nicht gelöscht werden")
      c.execute("DELETE FROM sessions WHERE user_id=?",(rid,));c.execute("DELETE FROM device_selection WHERE user_id=?",(rid,));c.execute("DELETE FROM users WHERE id=?",(rid,));agent_server.cancel_user_jobs(c,target["username"]);revoked=target["username"]
     else:
      role=d.get("role",target["role"])
      if role not in ("lehrkraft","administrator"):raise ValueError("Rolle ungültig")
      if role!="administrator" and target["role"]=="administrator" and admins<2:raise ValueError("Der letzte Administrator behält seine Rolle")
      if rid==u["id"] and role!=target["role"]:raise ValueError("Die eigene Rolle kann nicht geändert werden")
      c.execute("UPDATE users SET role=? WHERE id=?",(role,rid));detail["role"]=role
      if d.get("password"):
       if len(d["password"])<12:raise ValueError("Passwort ungültig (mindestens 12 Zeichen)")
       c.execute("UPDATE users SET password=? WHERE id=?",(password_hash(d["password"]),rid));detail["sessions_revoked"]=rid!=u["id"]
       if rid!=u["id"]:c.execute("DELETE FROM sessions WHERE user_id=?",(rid,));revoked=target["username"]
       detail["password_changed"]=True
   if revoked is not None:agent_server.live_end(c,"username=?",(revoked,))
  if woke:agent_server.notify()  # erst nach dem Commit: die geweckte Meldung muss den neuen Stand lesen
  if revoked is not None:agent_server.notify()
  if not n:return respond(start,"404 Not Found",{"error":"Eintrag nicht gefunden"})
  audit(u,f"verwaltung_{kind}_{method.lower()}",[rid],detail);return respond(start,"200 OK",{"ok":True})
 if path=="/api/presentation" and method=="POST":
  u=protect(env);act=d.get("action");ids=device_ids(d.get("device_ids",[]));port=int(config().get("demo_server_port",11400))
  with con() as c:
   if agent_server.control_mode(c)=="agent-only":raise ValueError("Die Präsentation setzt Veyon voraus und ist in der Betriebsart agent-only noch nicht verfügbar (docs/VEYON_MIGRATION.md)")
  if act not in ("start","stop"):raise ValueError("Aktion ungültig")
  devices=selected_devices(ids)
  if not devices:raise ValueError("Keine aktiven Geräte ausgewählt")
  if act=="stop":
   results=run_parallel(devices,lambda x:[(DEMO["server"],False,{}),(DEMO["fullscreen"],False,{}),(DEMO["window"],False,{})])
   audit(u,"praesentation_beenden",ids,results);return respond(start,"200 OK",{"results":results})
  mode=d.get("mode")
  if mode not in ("fullscreen","window"):raise ValueError("Darstellung ungültig")
  try:source=int(d.get("source_id"))
  except (TypeError,ValueError):raise ValueError("Quellgerät ungültig")
  source_device=next((x for x in devices if x["id"]==source),None)
  if not source_device:raise ValueError("Das Quellgerät muss ausgewählt und aktiv sein")
  targets=[x for x in devices if x["id"]!=source]
  if not targets:raise ValueError("Mindestens ein Empfängergerät erforderlich")
  first=run_parallel([source_device],lambda x:[(DEMO["server"],True,{"demoServerPort":port,"vncServerPortOffset":0})])
  if not first[0]["ok"]:
   audit(u,"praesentation_start",ids,first);return respond(start,"502 Bad Gateway",{"error":"Das Quellgerät konnte die Übertragung nicht starten: "+first[0]["error"],"results":first})
  args={"demoServerHost":source_device["host"],"demoServerPort":port}
  results=first+run_parallel(targets,lambda x:[(DEMO[mode],True,args)])
  audit(u,"praesentation_start",ids,results);return respond(start,"200 OK",{"results":results})

 if path=="/api/exams" and method=="GET":
  u=protect_read(env)
  with con() as c:
   rows=c.execute("SELECT * FROM exams ORDER BY (status='running') DESC,started_at DESC LIMIT 30").fetchall()
  rows=exam_resolve_messages([r for r in rows if u["role"]=="administrator" or r["username"]==u["username"]])
  return respond(start,"200 OK",{"now":int(time.time()),"exams":[exam_row(r,True) for r in rows]})
 if path=="/api/exams" and method=="POST":
  u=protect(env);title=str(d.get("title","")).strip()
  if not re.fullmatch(r"[\w äöüÄÖÜß.()/:,-]{1,80}",title):raise ValueError("Titel ungültig")
  try:minutes=int(d.get("duration_minutes"))
  except (TypeError,ValueError):raise ValueError("Dauer ungültig")
  if not 5<=minutes<=480:raise ValueError("Die Dauer muss zwischen 5 und 480 Minuten liegen")
  ids=device_ids(d.get("device_ids",[]));devices=selected_devices(ids)
  if len(devices)!=len(ids):raise ValueError("Mindestens ein ausgewähltes Gerät ist nicht aktiv")
  auto_end=d.get("auto_end")
  if auto_end is not None:
   if not isinstance(auto_end,dict) or not all(isinstance(auto_end.get(k,False),bool) for k in ("collect","lock")):raise ValueError("Automatisches Ende ungültig")
   auto_end={k:auto_end.get(k,False) for k in ("collect","lock")}
  file_ids=d.get("file_ids",[])
  if not isinstance(file_ids,list) or len(file_ids)>10:raise ValueError("Dateiauswahl ungültig")
  files=[];root=(DATA/"uploads").resolve()
  for fid in file_ids:
   if not uploads.valid_file_id(fid):raise ValueError("Datei ungültig")
   local=(DATA/"uploads"/fid).resolve()
   if root not in local.parents or not local.is_file():raise ValueError("Upload nicht gefunden")
   files.append(local)
  with EXAM_LOCK:
   with con() as c:
    busy=set(EXAM_STARTING)
    for r in c.execute("SELECT devices FROM exams WHERE status='running'"):busy|=set(json.loads(r["devices"]))
   if busy&set(ids):raise ValueError("Mindestens ein Gerät ist bereits in einer laufenden Prüfung")
   exam=uuid.uuid4().hex
   with con() as c:exams_close.mark_start(c,exam,title,ids)  # vor dem Wegsichern (C17-033)
   EXAM_STARTING.update(ids)
  try:
   submission_results=exam_begin_devices(u["username"],ids)  # vor Verteilung und Nachricht (C17-026)
   file_results=distribute_files(devices,files) if files else []
   text=f"Die Prüfung „{title}“ beginnt. Dauer: {minutes} Minuten."
   message_results=device_action(u,devices,"nachricht",{"text":text})
   started=int(time.time());results={"start":{"files":[f.name.split("-",1)[1] for f in files],"file_results":file_results,"message_results":message_results}}
   if submission_results is not None:results["start"]["submission_results"]=submission_results
   if auto_end:results["start"]["auto_end"]=auto_end
   with con() as c:c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES(?,?,?,?,?,?,?,?)",(exam,title,u["username"],"running",started,started+minutes*60,json.dumps(ids),json.dumps(results)))
  finally:
   with EXAM_LOCK:EXAM_STARTING.difference_update(ids)
  audit(u,"pruefung_start",ids,{"exam":exam,"title":title,"minutes":minutes,"files":len(files),"file_errors":sum(1 for x in file_results if not x["ok"]),"submissions_not_cleared":sum(1 for x in submission_results or [] if not x["ok"]),"message_errors":sum(1 for x in message_results if x["ok"] is False)})
  with con() as c:row=c.execute("SELECT * FROM exams WHERE id=?",(exam,)).fetchone()
  return respond(start,"201 Created",{"now":int(time.time()),"exam":exam_row(row,True)})
 m=re.fullmatch(r"/api/exams/([0-9a-f]{32})/end",path)
 if m and method=="POST":
  u=protect(env)
  with con() as c:row=c.execute("SELECT * FROM exams WHERE id=?",(m.group(1),)).fetchone()
  if not row or (u["role"]!="administrator" and row["username"]!=u["username"]):return respond(start,"404 Not Found",{"error":"Prüfung nicht gefunden"})
  claim_exam(row["id"])
  try:
   row=finish_exam(u,d,row)
   return respond(start,"200 OK",{"now":int(time.time()),"exam":exam_row(row,True)})
  finally:release_exam(row["id"])
 m=re.fullmatch(r"/api/exams/([0-9a-f]{32})/(closure|closure/recollect|archive-confirm)",path)
 if m and (method=="GET" if m.group(2)=="closure" else method=="POST"):
  u=protect_read(env) if method=="GET" else protect(env);tw()
  with con() as c:row=c.execute("SELECT * FROM exams WHERE id=?",(m.group(1),)).fetchone()
  if not row or (u["role"]!="administrator" and row["username"]!=u["username"]):return respond(start,"404 Not Found",{"error":"Prüfung nicht gefunden","code":"not_found"})
  if m.group(2)=="closure":
   with con() as c:v=exams_close.view_c(c,row["id"])
   if v is None:return respond(start,"404 Not Found",{"error":"Für diese Prüfung gibt es keinen Abschluss","code":"not_found"})
   return respond(start,"200 OK",v)
  if m.group(2)=="archive-confirm":
   with con() as c:out=exams_close.confirm(c,dict(u),row["id"])
   audit(u,"archiv_bestaetigt",[],{"exam":row["id"]});return respond(start,"200 OK",out)
  ids=d.get("device_ids")
  if ids is not None and (not isinstance(ids,list) or len(ids)>500 or not all(type(x) is int for x in ids)):raise ValueError("Geräteauswahl ungültig")
  job,attempt=exams_close.recollect(dict(u),row["id"],ids,u["role"]=="administrator")
  audit(u,"pruefung_erneut_einsammeln",ids or [],{"exam":row["id"],"attempt":attempt})
  return respond(start,"202 Accepted",{"transfer_id":job,"attempt":attempt,"status":f"/api/transfers/{job}"})
 if path=="/api/live-sessions" and method=="POST":
  u=protect(env);ids=device_ids([d.get("device_id")]);offer=d.get("offer");mode=d.get("mode","ansehen")
  if mode not in agent_server.LIVE_MODES:raise ValueError("Unbekannter Ansichtsmodus")
  if not valid_offer(offer,mode):raise ValueError("Verbindungsangebot ungültig")
  if not selected_devices(ids):raise ValueError("Gerät nicht gefunden oder deaktiviert")
  if mode!="vorschau":return start_live(env,start,u,ids[0],offer,mode)
  with preview_slot(u["username"]):return start_live(env,start,u,ids[0],offer,mode)
 match=re.fullmatch(r"/api/live-sessions/([0-9a-f]{32})",path)
 if match and method in ("POST","DELETE"):
  u=protect(env)
  with con() as c:
   if method=="DELETE":agent_server.live_end(c,"id=? AND username=?",(match[1],u["username"]));found=True
   else:found=agent_server.live_renew(c,match[1],u["username"])
  if method=="DELETE":agent_server.notify()
  return respond(start,"200 OK",{"ok":True}) if found else respond(start,"404 Not Found",{"error":"Live-Ansicht ist beendet"})
 if path=="/api/internet" and method=="GET":
  u=protect_read(env)
  with con() as c:able=bool(agent_server.config()) and bool(agent_server.reachable(c,"internet-lock"))
  return respond(start,"200 OK",{"domains":internet_whitelist(),"networks":internet_networks(),"editable":u["role"]=="administrator","ready":able or channel_state(MAINT_CFG)["ready"]})
 if path=="/api/internet/whitelist" and method=="POST":
  u=protect(env);domains=clean_domains(d.get("domains"))
  save_setting("internet-whitelist.json",domains)
  audit(u,"internet_whitelist",[],{"domains":domains})
  return respond(start,"200 OK",{"domains":domains})
 if path=="/api/internet/networks" and method=="POST":
  u=protect(env,True);networks=clean_networks(d.get("networks"))
  save_setting("internet-networks.json",networks)
  with con() as c:agent_server.refresh_locks(c,internet_payload())
  audit(u,"internet_netze",[],{"networks":networks})
  return respond(start,"200 OK",{"networks":networks})
 if path=="/api/internet-lock/status" and method=="GET":
  protect_read(env)
  with con() as c:return respond(start,"200 OK",{"states":agent_server.lock_states(c)})
 if method=="POST" and path in ("/api/internet-lock","/api/internet-unlock","/api/internet"):
  u=protect(env)
  act={"/api/internet-lock":"sperren","/api/internet-unlock":"freigeben"}.get(path) or d.get("action")
  action={"sperren":"internet-on","freigeben":"internet-off","status":"internet-status"}.get(act)
  if not action:raise ValueError("Aktion ungültig")
  ids=device_ids(d.get("device_ids",[]));devices=selected_devices(ids)
  if not devices:raise ValueError("Kein aktives Gerät ausgewählt")
  results=internet_set(devices,action,u["username"])
  if action!="internet-status":audit(u,"internet_"+act,ids,{"errors":sum(1 for x in results if not x["ok"])})
  return respond(start,"200 OK",{"results":results})
 if path=="/api/maintenance" and method=="GET":
  protect_read(env,True)
  st=channel_state(MAINT_CFG)
  return respond(start,"200 OK",{"now":int(time.time()),"configured":st["configured"],"ready":st["ready"],"devices":maint_state()})
 if path=="/api/connections" and method=="GET":
  protect_read(env)
  return respond(start,"200 OK",{"maintenance":channel_state(MAINT_CFG),"transfer":channel_state(TRANSFER_CFG)})
 if path=="/api/maintenance" and method=="POST":
  u=protect(env,True);act=d.get("action");ids=device_ids(d.get("device_ids",[]))
  if act not in MAINT_ACTIONS:raise ValueError("Aktion ungültig")
  if act in ("upgrade","reboot") and d.get("confirm") is not True:raise ValueError("Bestätigung erforderlich")
  maintenance_config();devices=selected_devices(ids)
  if not devices:raise ValueError("Keine aktiven Geräte ausgewählt")
  jobs=[];skipped=[]
  with MAINT_LOCK,con() as c:
   for x in devices:
    busy=c.execute("SELECT action FROM maintenance_runs WHERE device_id=? AND status='running'",(x["id"],)).fetchone()
    if busy:skipped.append({"id":x["id"],"error":"Neustart läuft, der Client ist noch nicht wieder erreichbar" if busy["action"]=="reboot" else "Auf diesem Gerät läuft bereits eine Wartung"});continue
    run_id=uuid.uuid4().hex;c.execute("INSERT INTO maintenance_runs(id,device_id,action,username,started_at,status) VALUES(?,?,?,?,?,'running')",(run_id,x["id"],act,u["username"],int(time.time())));jobs.append((run_id,x["host"],act))
  audit(u,"wartung_"+act,ids,{"started":len(jobs),"skipped":len(skipped)})
  if jobs:spawn(lambda:maint_batch(jobs))
  return respond(start,"202 Accepted",{"started":[j[0] for j in jobs],"skipped":skipped})

 if path=="/api/wake" and method=="POST":
  u=protect(env);ids=device_ids(d.get("device_ids"))
  with con() as c:devices=[dict(x) for x in c.execute("SELECT id,name,mac FROM devices WHERE enabled=1 AND id IN (%s)"%",".join("?"*len(ids)),ids)]
  result=[]
  for x in devices:
   if not x["mac"]:result.append({"id":x["id"],"ok":False,"error":"Keine MAC-Adresse hinterlegt"});continue
   try:wake_on_lan(x["mac"]);result.append({"id":x["id"],"ok":True})
   except RuntimeError as e:result.append({"id":x["id"],"ok":False,"error":str(e)})
  audit(u,"einschalten",ids,result);return respond(start,"200 OK",{"results":result})
 if path=="/api/devices/users" and method=="POST":
  # Seit 0.13.0 aus der Meldung des Agenten; kein Gerät wird dafür angesprochen.
  u=protect(env);ids=device_ids(d.get("device_ids"))
  if len(ids)>50:raise ValueError("Höchstens 50 Geräte je Abfrage")
  with con() as c:
   devices=[dict(x) for x in c.execute("SELECT id FROM devices WHERE enabled=1 AND id IN (%s)"%",".join("?"*len(ids)),ids)];agents={a["device_id"]:a for a in agent_server.list_agents(c)}
  results=[{"id":x["id"],**agent_server.user_state(agents.get(x["id"]))} for x in devices]
  audit(u,"benutzer_abfrage",ids,{"devices":len(results),"errors":sum(1 for x in results if not x["ok"])})
  return respond(start,"200 OK",{"results":results})
 if path=="/api/action" and method=="POST":
  status,payload=run_action(protect(env),d);return respond(start,status,payload)
 m=re.fullmatch(r"/api/devices/(\d+)/screen",path)
 if m and method=="GET":
  protect(env)
  with con() as c:x=c.execute("SELECT * FROM devices WHERE id=? AND enabled=1",(m.group(1),)).fetchone()
  if not x:return respond(start,"404 Not Found",{"error":"Gerät nicht gefunden"})
  preview=(parse_qs(env.get("QUERY_STRING","")).get("size") or [""])[0]=="preview"
  user=current(env);images,mode_,_=agent_images(user,[dict(x)],480 if preview else 1280,"jpeg" if preview else "png",timeout=12)
  found=images.get(x["id"])
  if isinstance(found,str):return respond(start,"502 Bad Gateway",{"error":found})
  try:
   if found:raw,fmt=found
   elif mode_=="agent-only":return respond(start,"502 Bad Gateway",{"error":"Der Agent dieses Geräts ist nicht verbunden"})
   else:raw,fmt=screen_image(x["host"],preview)
  except RuntimeError as e:return respond(start,"502 Bad Gateway",{"error":str(e)})
  start("200 OK",[("Content-Type","image/png" if fmt=="png" else "image/jpeg"),("Content-Length",str(len(raw))),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff"),("Content-Security-Policy","sandbox")]);return [raw]
 return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
CLIENT_FILE=re.compile(r"schullinux-client_[0-9]+\.[0-9]+\.[0-9]+_all\.deb(\.sig|\.sha256)?")
def client_dir():return agent_update.PACKAGES/"client"
def client_package_info():
 """Das signierte Client-Installationspaket (.deb), sofern auf dem Server abgelegt."""
 try:files=sorted((x for x in client_dir().iterdir() if CLIENT_FILE.fullmatch(x.name) and x.is_file()),key=lambda x:([int(n) for n in re.findall(r"\d+",x.name.split("_")[1])] if "_" in x.name else [],x.name))
 except OSError:return None
 debs=[x for x in files if x.name.endswith(".deb")]
 if not debs:return None
 deb=debs[-1];return {"file":deb.name,"url":"/client/"+deb.name,"size":deb.stat().st_size,"sha256":hashlib.sha256(deb.read_bytes()).hexdigest(),"signature":"/client/"+deb.name+".sig" if (deb.parent/(deb.name+".sig")).is_file() else None}
def client_download(path,start):
 name=path.removeprefix("/client/")
 if not CLIENT_FILE.fullmatch(name):return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
 target=client_dir()/name
 if target.is_symlink() or not target.is_file():return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
 raw=target.read_bytes()
 start("200 OK",[("Content-Type","application/octet-stream"),("Content-Length",str(len(raw))),("X-Content-Type-Options","nosniff"),("Content-Disposition",f'attachment; filename="{name}"'),("Cache-Control","no-store")]);return [raw]
STATIC_TYPES={".css":"text/css; charset=utf-8",".js":"application/javascript; charset=utf-8",".html":"text/html; charset=utf-8",".svg":"image/svg+xml",".png":"image/png",".jpg":"image/jpeg",".jpeg":"image/jpeg"}
def static_file(path,start):
 root=(Path(__file__).parent/"static").resolve(); target=(root/path.removeprefix("/static/")).resolve()
 if root not in target.parents or not target.is_file(): return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
 raw=target.read_bytes(); typ=STATIC_TYPES.get(target.suffix.lower(),"application/octet-stream")
 start("200 OK",[("Content-Type",typ),("Content-Length",str(len(raw))),("X-Content-Type-Options","nosniff"),("Cache-Control","no-store")]); return [raw]
def application(env,start):
 try:
  if env["PATH_INFO"].startswith("/api/"):return api(env,start)
  if env["PATH_INFO"]=="/favicon.ico":start("204 No Content",[("Cache-Control","max-age=86400")]);return [b""]  # kein Symbol: ohne Antwort meldet jeder Browser einen Konsolenfehler (C17-018)
  if env["PATH_INFO"].startswith("/static/"): return static_file(env["PATH_INFO"],start)
  if env["PATH_INFO"].startswith("/client/") and env["REQUEST_METHOD"] in ("GET","HEAD"):return client_download(env["PATH_INFO"],start)
  if env["PATH_INFO"]=="/setup/package" and env["REQUEST_METHOD"]=="POST":return setup_package(env,start)
  if (env["PATH_INFO"]=="/setup" or env["PATH_INFO"].startswith("/setup/")) and env["REQUEST_METHOD"] in ("GET","HEAD"):return setup_public(env,start,env["PATH_INFO"])
  if env["PATH_INFO"] in ("/","/index.html"):
   raw=(Path(__file__).parent/"static/index.html").read_bytes();start("200 OK",[("Content-Type","text/html; charset=utf-8"),("Content-Length",str(len(raw))),("Content-Security-Policy","default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; base-uri 'none'; frame-ancestors 'none'")]);return [raw]
  return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
 except PermissionError as e:return respond(start,"403 Forbidden",{"error":str(e)})
 except library.NotFound as e:return respond(start,"404 Not Found",{"error":str(e),"code":"not_found"})
 except exams_close.ClosureBusy as e:return respond(start,"409 Conflict",{"error":str(e),"code":"busy"})
 except exams_close.ClosureFailed as e:return respond(start,"502 Bad Gateway",{"error":str(e),"code":"closure_failed"})
 except Busy as e:return respond(start,"429 Too Many Requests",{"error":e.message,"code":e.code},[("Retry-After","5")])
 except uploads.OffsetMismatch as e:return respond(start,"409 Conflict",{"error":e.message,"code":e.code,"received":e.received})
 except storage.StorageError as e:return respond(start,f"{e.status} {http.client.responses.get(e.status,'Fehler')}",{"error":e.message,"code":e.code})
 except NoSpace as e:return respond(start,"507 Insufficient Storage",{"error":str(e)})
 except sqlite3.IntegrityError:return respond(start,"400 Bad Request",{"error":"Eintrag existiert bereits oder verweist auf ungültige Daten"})
 except (ValueError,sqlite3.IntegrityError,json.JSONDecodeError) as e:return respond(start,"400 Bad Request",{"error":str(e)})
 except Exception:
  LOG.exception("Unerwarteter Anwendungsfehler für %s",env.get("PATH_INFO"));return respond(start,"500 Internal Server Error",{"error":"Interner Fehler; Details wurden protokolliert"})
MAX_REQUESTS=32
class AppServer(ThreadingMixIn,WSGIServer):
 """Ein Thread je Anfrage, höchstens MAX_REQUESTS gleichzeitig; weitere warten in der Verbindungsschlange."""
 daemon_threads=True; request_queue_size=128
 def __init__(self,*args,**kwargs):
  self.slots=threading.BoundedSemaphore(MAX_REQUESTS); super().__init__(*args,**kwargs)
 def process_request(self,request,client_address):
  self.slots.acquire()
  try: super().process_request(request,client_address)
  except BaseException: self.slots.release(); raise
 def process_request_thread(self,request,client_address):
  try:
   with sysmon.activity("anfragen"): super().process_request_thread(request,client_address)
  finally: self.slots.release()
class RequestHandler(WSGIRequestHandler):
 timeout=60  # Ein hängender Client darf keinen Thread dauerhaft belegen.
def make_app_server(bind,port): return make_server(bind,port,application,server_class=AppServer,handler_class=RequestHandler)
if __name__=="__main__":
 init_db();tw();transfers.start();agent_server.start(DATA,con);threading.Thread(target=watch_exams,daemon=True).start();make_app_server("127.0.0.1",8000).serve_forever()
