#!/usr/bin/env python3
"""SchulLinux Management Center – sichere WSGI-Anwendung für Veyon 4.11.7."""
import http.client, ipaddress, threading, tempfile, base64, hashlib, hmac, json, logging, mimetypes, os, re, secrets, shlex, shutil, socket, sqlite3, ssl, subprocess, time, unicodedata, uuid, zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import datetime, timezone
from http import cookies
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server
from wsgiref.util import FileWrapper
import agent_server, agent_update, onboarding, sysmon

VERSION="0.15.0"; DATA=Path(os.getenv("SCHULLINUX_DATA_DIR","/var/lib/schullinux")); DB=Path(os.getenv("SCHULLINUX_DB",str(DATA/"db.sqlite"))); CFG=Path(os.getenv("SCHULLINUX_CONFIG","/etc/schullinux/veyon.json")); TRANSFER_CFG=Path(os.getenv("SCHULLINUX_TRANSFER_CONFIG","/etc/schullinux/transfer.json")); MAINT_CFG=Path(os.getenv("SCHULLINUX_MAINTENANCE_CONFIG","/etc/schullinux/maintenance.json")); MAINT_ACTIONS=("status","check","upgrade","reboot"); MAINT_TIMEOUT={"status":30,"check":700,"upgrade":3700,"reboot":30}; TTL=28800; MAX_UPLOAD=100*1024*1024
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
EXAM_STARTING,EXAM_ENDING=set(),set()
# Automatischer Abschluss: erst nach der Nachfrist, weil die Clients nur einmal pro Minute synchronisieren.
# Länger Überfälliges (z. B. nach Serverausfall) bleibt liegen, damit keine Geräte späterer Stunden gesperrt werden.
EXAM_AUTO_GRACE,EXAM_AUTO_LATEST,EXAM_AUTO_FAILED=75,15*60,set()
def now(): return datetime.now(timezone.utc).isoformat()
SYNCHRONOUS=os.getenv("SCHULLINUX_SQLITE_SYNCHRONOUS","FULL").upper() if os.getenv("SCHULLINUX_SQLITE_SYNCHRONOUS","FULL").upper() in ("FULL","NORMAL") else "FULL"
class Connection(sqlite3.Connection):
 """Der with-Block beendet auch die Verbindung; sonst sammeln sich mit vielen Agenten offene Dateien bis zum Systemlimit."""
 def __exit__(self,*error):
  try: return super().__exit__(*error)
  finally: self.close()
class SharedPool:
 """Ein dauerhaft begrenzter Thread-Pool statt eines neuen je Anfrage: weniger Thread-Aufbau, feste Obergrenze für gleichzeitige
 Netz-, SSH- und Dateivorgänge (Speicher auf 4-GB-Servern). Als Kontext verwendbar wie der bisherige Aufruf, wartet aber nicht auf fremde Aufgaben."""
 def __init__(self,workers,prefix):self.workers=workers;self.executor=ThreadPoolExecutor(max_workers=workers,thread_name_prefix=prefix)
 def __enter__(self):return self.executor
 def __exit__(self,*error):return False
POOL_ACT,POOL_PROBE,POOL_FILES=SharedPool(16,"sl-aktion"),SharedPool(8,"sl-pruefung"),SharedPool(8,"sl-dateien")
# Getrennt, damit Sperren und Nachrichten (POOL_ACT) nie hinter Statusabfragen oder Bildarchiven (POOL_PROBE) und diese nie hinter Übertragungen (POOL_FILES) warten.
class Busy(Exception):
 """Alle Übertragungsplätze belegt (Antwort 429); Unterrichtsaktionen haben eigene Plätze und warten nie darauf."""
TRANSFER_LANES=4
EXAM_LANE_WAIT=120  # Prüfungsende wartet auf einen freien Übertragungsplatz, statt das Einsammeln zu verlieren (die Prüfung ist dann längst beendet)
TRANSFER_SLOTS=threading.BoundedSemaphore(TRANSFER_LANES)
LANE_WAIT=threading.local()  # seconds: wie lange dieser Thread auf einen Übertragungsplatz warten darf (Prüfungsende)
@contextmanager
def transfer_lane(kind,wait=None):
 """Uploads, ZIP-Erstellung und Verteilung teilen sich höchstens TRANSFER_LANES gleichzeitige Plätze, damit große Übertragungen
 nicht alle MAX_REQUESTS Anfrageplätze belegen und Sperren, Nachrichten oder Livebild blockieren (docs/PERFORMANCE_OPTIMIZATION.md)."""
 wait=getattr(LANE_WAIT,"seconds",0) if wait is None else wait
 if not TRANSFER_SLOTS.acquire(timeout=wait) if wait else not TRANSFER_SLOTS.acquire(blocking=False):raise Busy(f"Es laufen bereits {TRANSFER_LANES} Dateiübertragungen. Bitte in einigen Sekunden erneut versuchen.")
 try:
  with sysmon.activity(kind):yield
 finally:TRANSFER_SLOTS.release()
def con():
 c=sqlite3.connect(DB,timeout=15,factory=Connection); c.row_factory=sqlite3.Row; c.execute("PRAGMA foreign_keys=ON")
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
def init_db():
 DATA.mkdir(parents=True,exist_ok=True)
 enable_wal()
 with con() as c:
  migrate(c)
  agent_server.recover(c)
  c.execute("UPDATE maintenance_runs SET status='interrupted',finished_at=? WHERE status='running'",(int(time.time()),))
  pw=os.getenv("SCHULLINUX_INITIAL_PASSWORD")
  if pw and not c.execute("SELECT 1 FROM users").fetchone(): c.execute("INSERT INTO users(username,password,role,created_at) VALUES(?,?,?,?)",("admin",password_hash(pw),"administrator",now()))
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
 agent_server.migrate(c)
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
 if not value or value in (".","..") or not re.fullmatch(r"[A-Za-z0-9._ -]{1,120}",value):raise ValueError("Unsicherer Dateiname")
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
def sftp(host,commands):
 cfg=transfer_config(); key=Path(cfg["identity_file"]); known=Path(cfg["known_hosts"])
 if not key.is_file() or not known.is_file():raise RuntimeError("SFTP-Schlüssel oder known_hosts fehlt")
 args=["sftp","-q","-b","-","-i",str(key),"-oBatchMode=yes","-oStrictHostKeyChecking=yes",f"-oUserKnownHostsFile={known}",f"-oConnectTimeout={int(cfg.get('connect_timeout',10))}",f"{cfg.get('user','slmc-transfer')}@{host}"]
 # UTF-8-Locale: sonst gibt sftp Umlaute in "ls" als Oktalfolgen aus.
 try:run=subprocess.run(args,input=("\n".join(commands)+"\n").encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=int(cfg.get("timeout",60)),env={**os.environ,"LC_ALL":"C.UTF-8"})
 except subprocess.TimeoutExpired:raise SftpLost("Zeitüberschreitung") # sonst wartet jede weitere Datei erneut
 if run.returncode:raise (SftpLost if run.returncode==255 else RuntimeError)(run.stderr.decode(errors="replace")[-400:])
 return run.stdout.decode(errors="replace")
def transfer_to_device(host,local,remote="unterricht"):
 # Erst unter einem Punktnamen schreiben (der Abgleich am Client ignoriert ihn), dann umbenennen: ein abgebrochener Vorgang
 # hinterlässt nie eine abgeschnittene Datei unter dem endgültigen Namen. "-rm" ignoriert Fehler (Ziel existiert noch nicht).
 name=safe_filename(local.name);part=f"{remote}/.part-{uuid.uuid4().hex[:12]}"
 sftp(host,[f"put {shlex.quote(str(local))} {shlex.quote(part)}",f"-rm {shlex.quote(remote+'/'+name)}",f"rename {shlex.quote(part)} {shlex.quote(remote+'/'+name)}"])
def collection_files(host):
 """(abholbare Abgaben, Namen, die nicht abgeholt werden können) aus dem SFTP-Chroot."""
 output=sftp(host,["ls -1 abgabe"]); files=set(); skipped=[]
 for line in output.split("\n"):
  line=line.rstrip("\r")
  if not line or line.startswith("sftp> "):continue  # Echo des Stapelbefehls
  filename=line.rsplit("/",1)[-1]
  try:files.add(submission_name(filename))
  except ValueError:
   LOG.warning("Ignoriere unsicheren SFTP-Dateinamen von %s: %r",host,line);skipped.append(printable(filename or line))
 if len(skipped)>MAX_SKIPPED:skipped[MAX_SKIPPED:]=[f"… und {len(skipped)-MAX_SKIPPED} weitere"]
 return sorted(files),skipped
def collect_from_device(device,target):
 """(geholte (Name, Pfad), übersprungene Namen, Fehler); ein Fehler verwirft nur die betroffene Datei."""
 files,skipped=collection_files(device["host"]); received=[]; failed=[]
 for number,filename in enumerate(files):
  local=target/f"{device['id']}-{number}"  # lokal ohne Schülernamen: 120 Zeichen können 255 Bytes übersteigen
  try:
   sftp(device["host"],[f"get {shlex.quote('abgabe/'+filename)} {shlex.quote(str(local))}"])
   os.chmod(local,0o600)  # sftp übernimmt die Rechte des Originals, auch ohne Leserecht
   received.append((filename,local))
  except Exception as e:
   LOG.warning("Abgabe %r von %s nicht abgeholt: %s",filename,device["host"],e)
   failed.append(f"{filename}: {str(e).strip()}")
   if isinstance(e,SftpLost):
    failed+=[f"{x}: nicht mehr abgerufen" for x in files[number+1:]];break
 return received,skipped,failed
def save_upload(env):
 user=protect(env); length=int(env.get("CONTENT_LENGTH") or 0)
 if length<1 or length>MAX_UPLOAD:raise ValueError("Dateigröße ungültig")
 filename=safe_filename(env.get("HTTP_X_FILENAME","")); directory=DATA/"uploads";directory.mkdir(mode=0o700,parents=True,exist_ok=True)
 target=directory/f"{uuid.uuid4().hex}-{filename}";remaining=length
 try:
  with transfer_lane("upload"),target.open("xb") as out:
   while remaining:
    chunk=env["wsgi.input"].read(min(65536,remaining))
    if not chunk:raise ValueError("Unvollständiger Upload")
    out.write(chunk);remaining-=len(chunk)
 except BaseException:
  target.unlink(missing_ok=True);raise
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
def collect_archive(user,devices):
 with transfer_lane("zip"):return _collect_archive(user,devices)
def _collect_archive(user,devices):
 job=uuid.uuid4().hex; work=DATA/"collections"/job;work.mkdir(mode=0o700,parents=True,exist_ok=False);results=[];received={}
 archive=DATA/"collections"/f"{job}.zip"; partial=DATA/"collections"/f"{job}.zip.part"
 try:
  with POOL_FILES as pool:
   futures={pool.submit(collect_from_device,x,work):x for x in devices}
   for future in as_completed(futures):
    device=futures[future];entry={"id":device["id"],"name":device["name"],"ok":False,"files":[],"skipped":[]};results.append(entry)
    try:
     files,entry["skipped"],failed=future.result();received[device["id"]]=files
     entry["ok"]=not failed;entry["files"]=[x[0] for x in files]
     if failed:entry["error"]=f"{len(failed)} Datei(en) nicht abgeholt: "+"; ".join(failed)[:600]
    except Exception as e:
     LOG.warning("Abgabeabruf von %s fehlgeschlagen: %s",device["host"],e);entry["error"]=str(e)
  # Erst das vollständige Archiv bekommt den Namen; jeder Fehler beim Schreiben bricht den Auftrag ab.
  with zipfile.ZipFile(partial,"w",zipfile.ZIP_DEFLATED) as z:
   for result in results:
    for filename,source in received.get(result["id"],[]):z.write(source,f"{folder_name(result['name'])}-{result['id']}/{filename}")
  os.chmod(partial,0o600);partial.replace(archive)
 finally:
  partial.unlink(missing_ok=True);shutil.rmtree(work,ignore_errors=True)
 with con() as c:c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)",(job,now(),user["username"],"collect","abgaben.zip","completed",json.dumps(results)))
 return job,results
def distribute_files(devices,files):
 with transfer_lane("verteilen"):return _distribute_files(devices,files)
def _distribute_files(devices,files):
 results=[]
 def one(x):
  for f in files:transfer_to_device(x["host"],f)
 with POOL_FILES as pool:
  futures={pool.submit(one,x):x for x in devices}
  for future in as_completed(futures):
   x=futures[future]
   try:future.result();results.append({"id":x["id"],"ok":True})
   except Exception as e:results.append({"id":x["id"],"ok":False,"error":str(e)})
 return results
def exam_row(r,full=False):
 d={"id":r["id"],"title":r["title"],"username":r["username"],"status":r["status"],"started_at":r["started_at"],"ends_at":r["ends_at"],"ended_at":r["ended_at"],"device_ids":json.loads(r["devices"])}
 if full:d["results"]=json.loads(r["results"])
 return d
def maintenance_config():
 try:return json.loads(MAINT_CFG.read_text())
 except (FileNotFoundError,PermissionError):raise ValueError("Wartung ist nicht konfiguriert (siehe deployment/README.md)")
def non_empty_file(path):
 try:p=Path(str(path));return p.is_file() and p.stat().st_size>0
 except OSError:return False
def channel_state(cfg_path):
 """Gemeinsamer Verbindungsstatus eines SSH-Kanals: configured=Konfiguration lesbar, ready=Schlüssel und known_hosts vorhanden und nicht leer (leere known_hosts lässt jede Verbindung scheitern). Keine Pfade oder Schlüsselinhalte nach außen."""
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
def download(start,path,filename,env=None):
 """Archiv ausliefern. Ist SCHULLINUX_NGINX_ACCEL=1 gesetzt (Umgebung des Dienstes, nicht vom Client beeinflussbar) und der interne Ort
 /_protected/collections/ in Nginx eingerichtet (docs/PERFORMANCE_OPTIMIZATION.md, optional), liefert Nginx die Datei aus und der
 Anfrageplatz ist sofort wieder frei. Ohne diese Einrichtung (alle bestehenden Installationen) gilt der bisherige Weg;
 die Berechtigung prüft immer zuvor der Server."""
 headers=[("Content-Type","application/zip"),("Content-Disposition",f'attachment; filename="{filename}"'),("Cache-Control","no-store"),("X-Content-Type-Options","nosniff")]
 if os.getenv("SCHULLINUX_NGINX_ACCEL")=="1" and path.parent==(DATA/"collections").resolve() and re.fullmatch(r"[0-9a-f]{32}\.zip",path.name):
  start("200 OK",headers+[("X-Accel-Redirect","/_protected/collections/"+path.name)]);return [b""]
 start("200 OK",headers+[("Content-Length",str(path.stat().st_size))]); return FileWrapper(path.open("rb"),65536)
def finish_exam(u,d,row,auto=False):
 ids=json.loads(row["devices"]);devices=selected_devices(ids);end={};collect_error=None
 if devices:
  end["message_results"]=device_action(u,devices,"nachricht",{"text":f"Die Prüfung „{row['title']}“ ist beendet."})
  if d.get("collect"):
   LANE_WAIT.seconds=EXAM_LANE_WAIT
   try:job,collected=collect_archive(u,devices)
   except Exception as e:
    collect_error=e  # das Sperren gehört zur Prüfungssicherheit und darf nicht am Einsammeln scheitern; der Fehler wird danach gemeldet
    LOG.exception("Einsammeln beim Prüfungsende fehlgeschlagen")
   else:end["collection"]={"id":job,"download":f"/api/files/collections/{job}.zip","results":collected}
   finally:LANE_WAIT.seconds=0
  if d.get("lock"):end["lock_results"]=device_action(u,devices,"sperren",{"text":f"Die Prüfung „{row['title']}“ ist beendet."})
  if collect_error:  # Prüfung bleibt offen (Lehrkraft kann erneut einsammeln); Sperre und Nachricht sind bereits ausgeführt
   audit(u,"pruefung_ende_einsammeln_fehlgeschlagen",ids,{"exam":row["id"],"locked":bool(d.get("lock"))});raise collect_error
 if auto:end["auto"]=True
 results=json.loads(row["results"]);results["end"]=end
 with con() as c:c.execute("UPDATE exams SET status='ended',ended_at=?,results=? WHERE id=? AND status='running'",(int(time.time()),json.dumps(results),row["id"]))
 audit(u,"pruefung_ende",ids,{"exam":row["id"],"auto":auto,"collect":bool(d.get("collect")),"lock":bool(d.get("lock")),"collection_errors":sum(1 for x in end.get("collection",{}).get("results",[]) if not x["ok"] or x.get("skipped"))})
 with con() as c:return c.execute("SELECT * FROM exams WHERE id=?",(row["id"],)).fetchone()
def claim_exam(exam_id):
 """Reserviert das Beenden, damit Handabschluss und Automatik sich nicht überlappen."""
 with EXAM_LOCK:
  with con() as c:status=c.execute("SELECT status FROM exams WHERE id=?",(exam_id,)).fetchone()["status"]
  if status!="running":raise ValueError("Die Prüfung ist bereits beendet")
  if exam_id in EXAM_ENDING:raise ValueError("Die Prüfung wird bereits beendet")
  EXAM_ENDING.add(exam_id)
def release_exam(exam_id):
 with EXAM_LOCK:EXAM_ENDING.discard(exam_id)
def end_due_exams(now_ts=None):
 now_ts=int(time.time()) if now_ts is None else now_ts
 with con() as c:rows=c.execute("SELECT * FROM exams WHERE status='running' AND ends_at<=? AND ends_at>=?",(now_ts-EXAM_AUTO_GRACE,now_ts-EXAM_AUTO_LATEST)).fetchall()
 for row in rows:
  options=json.loads(row["results"]).get("start",{}).get("auto_end")
  if not options or row["id"] in EXAM_AUTO_FAILED:continue
  try:claim_exam(row["id"])
  except ValueError:continue
  try:finish_exam({"username":row["username"]},options,row,auto=True)
  except Exception:
   # Nicht wiederholen: sonst gingen Nachrichten und Sperren alle paar Sekunden erneut raus.
   EXAM_AUTO_FAILED.add(row["id"]);LOG.exception("Automatisches Prüfungsende %s fehlgeschlagen",row["id"])
  finally:release_exam(row["id"])
def watch_exams(interval=10):
 while True:
  try:end_due_exams()
  except Exception:LOG.exception("Prüfungsüberwachung fehlgeschlagen")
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
  agent_server.sweep(c);row=c.execute("SELECT * FROM agent_jobs WHERE id=?",(job_id,)).fetchone()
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
def api(env,start):
 path=env["PATH_INFO"]; method=env["REQUEST_METHOD"]
 if path=="/api/health":return respond(start,"200 OK",{"status":"ok","version":VERSION})
 if path=="/api/system" and method=="GET":
  protect_read(env,True)
  return respond(start,"200 OK",sysmon.snapshot(con,agent_server,DATA,DB,VERSION,extra_services=system_services()))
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
  if not re.fullmatch(r"[0-9a-f]{32}-[A-Za-z0-9._ -]{1,120}",file_id):raise ValueError("Datei ungültig")
  local=(DATA/"uploads"/file_id).resolve();root=(DATA/"uploads").resolve()
  if root not in local.parents or not local.is_file():raise ValueError("Upload nicht gefunden")
  devices=selected_devices(ids)
  if not devices:raise ValueError("Keine aktiven Empfänger ausgewählt")
  results=[]
  with transfer_lane("verteilen"),POOL_FILES as pool:
   futures={pool.submit(transfer_to_device,x["host"],local):x for x in devices}
   for future in as_completed(futures):
    device=futures[future]
    try:future.result();results.append({"id":device["id"],"ok":True})
    except Exception as e:results.append({"id":device["id"],"ok":False,"error":str(e)})
  job=uuid.uuid4().hex
  with con() as c:c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)",(job,now(),user["username"],"distribute",safe_filename(local.name.split("-",1)[1]),"completed",json.dumps(results)))
  audit(user,"dateiverteilung",ids,results);return respond(start,"200 OK",{"id":job,"results":results})
 if path=="/api/files/collect" and method=="POST":
  d=body(env);user=protect(env);ids=device_ids(d.get("device_ids",[]));devices=selected_devices(ids)
  if not devices:raise ValueError("Keine aktiven Geräte ausgewählt")
  job,results=collect_archive(user,devices)
  audit(user,"dateien_einsammeln",ids,results);return respond(start,"200 OK",{"id":job,"results":results,"download":f"/api/files/collections/{job}.zip"})
 m=re.fullmatch(r"/api/files/collections/([0-9a-f]{32})\.zip",path)
 if m and method=="GET":
  user=current(env)
  if not user:raise PermissionError("Anmeldung erforderlich")
  with con() as c: entry=c.execute("SELECT username FROM transfers WHERE id=? AND kind='collect'",(m.group(1),)).fetchone()
  if not entry or (user["role"]!="administrator" and entry["username"]!=user["username"]): return respond(start,"404 Not Found",{"error":"Archiv nicht gefunden"})
  archive=(DATA/"collections"/f"{m.group(1)}.zip").resolve(); root=(DATA/"collections").resolve()
  if root not in archive.parents or not archive.is_file():return respond(start,"404 Not Found",{"error":"Archiv nicht gefunden"})
  return download(start,archive,"schullinux-abgaben.zip",env)
 d=body(env) if method in ("POST","PUT","DELETE") else {}
 if path=="/api/device-selection" and method=="PUT":
  u=protect(env);ids=d.get("device_ids")
  if not isinstance(ids,list) or len(ids)>500 or not all(type(x) is int and 0<x<2**63 for x in ids):raise ValueError("Auswahl ungültig")
  with con() as c:
   known={r[0] for r in c.execute("SELECT id FROM devices")};ids=[x for x in dict.fromkeys(ids) if x in known]
   c.execute("INSERT OR REPLACE INTO device_selection VALUES(?,?,?)",(u["id"],json.dumps(ids),int(time.time())))
  return respond(start,"200 OK",{"device_ids":ids})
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
  return respond(start,"200 OK",{"now":int(time.time()),"exams":[exam_row(r,True) for r in rows if u["role"]=="administrator" or r["username"]==u["username"]]})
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
   if not isinstance(fid,str) or not re.fullmatch(r"[0-9a-f]{32}-[A-Za-z0-9._ -]{1,120}",fid):raise ValueError("Datei ungültig")
   local=(DATA/"uploads"/fid).resolve()
   if root not in local.parents or not local.is_file():raise ValueError("Upload nicht gefunden")
   files.append(local)
  with EXAM_LOCK:
   with con() as c:
    busy=set(EXAM_STARTING)
    for r in c.execute("SELECT devices FROM exams WHERE status='running'"):busy|=set(json.loads(r["devices"]))
   if busy&set(ids):raise ValueError("Mindestens ein Gerät ist bereits in einer laufenden Prüfung")
   EXAM_STARTING.update(ids)
  try:
   file_results=distribute_files(devices,files) if files else []
   text=f"Die Prüfung „{title}“ beginnt. Dauer: {minutes} Minuten."
   message_results=device_action(u,devices,"nachricht",{"text":text})
   exam=uuid.uuid4().hex;started=int(time.time());results={"start":{"files":[f.name.split("-",1)[1] for f in files],"file_results":file_results,"message_results":message_results}}
   if auto_end:results["start"]["auto_end"]=auto_end
   with con() as c:c.execute("INSERT INTO exams(id,title,username,status,started_at,ends_at,devices,results) VALUES(?,?,?,?,?,?,?,?)",(exam,title,u["username"],"running",started,started+minutes*60,json.dumps(ids),json.dumps(results)))
  finally:
   with EXAM_LOCK:EXAM_STARTING.difference_update(ids)
  audit(u,"pruefung_start",ids,{"exam":exam,"title":title,"minutes":minutes,"files":len(files),"file_errors":sum(1 for x in file_results if not x["ok"]),"message_errors":sum(1 for x in message_results if x["ok"] is False)})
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
  if env["PATH_INFO"].startswith("/static/"): return static_file(env["PATH_INFO"],start)
  if env["PATH_INFO"].startswith("/client/") and env["REQUEST_METHOD"] in ("GET","HEAD"):return client_download(env["PATH_INFO"],start)
  if (env["PATH_INFO"]=="/setup" or env["PATH_INFO"].startswith("/setup/")) and env["REQUEST_METHOD"] in ("GET","HEAD"):return setup_public(env,start,env["PATH_INFO"])
  if env["PATH_INFO"] in ("/","/index.html"):
   raw=(Path(__file__).parent/"static/index.html").read_bytes();start("200 OK",[("Content-Type","text/html; charset=utf-8"),("Content-Length",str(len(raw))),("Content-Security-Policy","default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; base-uri 'none'; frame-ancestors 'none'")]);return [raw]
  return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
 except PermissionError as e:return respond(start,"403 Forbidden",{"error":str(e)})
 except Busy as e:return respond(start,"429 Too Many Requests",{"error":str(e)},[("Retry-After","5")])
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
 init_db();agent_server.start(DATA,con);threading.Thread(target=watch_exams,daemon=True).start();make_app_server("127.0.0.1",8000).serve_forever()
