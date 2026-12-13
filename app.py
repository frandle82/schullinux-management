#!/usr/bin/env python3
"""SchulLinux Management Center – sichere WSGI-Anwendung für Veyon 4.11.7."""
import base64, hashlib, hmac, json, logging, mimetypes, os, re, secrets, sqlite3, ssl, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from http import cookies
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

VERSION="0.3.0"; DATA=Path(os.getenv("SCHULLINUX_DATA_DIR","/var/lib/schullinux")); DB=Path(os.getenv("SCHULLINUX_DB",str(DATA/"db.sqlite"))); CFG=Path(os.getenv("SCHULLINUX_CONFIG","/etc/schullinux/veyon.json")); TTL=28800
logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
LOG=logging.getLogger("schullinux")
FEATURES={"sperren":("ccb535a2-1d24-4cc1-a709-8b47d2b2ac79",True,{}),"entsperren":("ccb535a2-1d24-4cc1-a709-8b47d2b2ac79",False,{}),"herunterfahren":("6f5a27a0-0e2f-496e-afcc-7aae62eede10",True,{}),"neustarten":("4f7d98f0-395a-4fff-b968-e49b8d0f748c",True,{}),"nachricht":("e75ae9c8-ac17-4d00-8f0d-019348346208",True,None),"programm":("da9ca56a-b2ad-4fff-8f8a-929b2927b442",True,None),"webseite":("8a11a75d-b3db-48b6-b9cb-f8422ddd5b0c",True,None)}
def now(): return datetime.now(timezone.utc).isoformat()
def con():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; c.execute("PRAGMA foreign_keys=ON"); return c
def init_db():
 DATA.mkdir(parents=True,exist_ok=True)
 with con() as c:
  migrate(c)
  pw=os.getenv("SCHULLINUX_INITIAL_PASSWORD")
  if pw and not c.execute("SELECT 1 FROM users").fetchone(): c.execute("INSERT INTO users(username,password,role,created_at) VALUES(?,?,?,?)",("admin",password_hash(pw),"administrator",now()))
def columns(c,table): return {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
def migrate(c):
 """Nicht-destruktive Migration der 0.1-Tabellen; IDs und Nutzdaten bleiben erhalten."""
 c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
 c.executescript("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password TEXT NOT NULL,role TEXT NOT NULL DEFAULT 'lehrkraft',created_at TEXT NOT NULL DEFAULT ''); CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,created_at TEXT NOT NULL DEFAULT ''); CREATE TABLE IF NOT EXISTS devices(id INTEGER PRIMARY KEY,name TEXT NOT NULL,host TEXT UNIQUE NOT NULL,room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,enabled INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL DEFAULT ''); CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,at TEXT NOT NULL,username TEXT NOT NULL,action TEXT NOT NULL,targets TEXT NOT NULL,result TEXT NOT NULL);")
 dcols=columns(c,"devices")
 if "host" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN host TEXT")
 if "ip" in dcols: c.execute("UPDATE devices SET host=ip WHERE host IS NULL OR host=''" )
 if "room_id" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN room_id INTEGER")
 if "enabled" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
 if "created_at" not in dcols: c.execute("ALTER TABLE devices ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
 if "room" in dcols:
  for row in c.execute("SELECT DISTINCT room FROM devices WHERE room IS NOT NULL AND trim(room)<>''"):
   c.execute("INSERT OR IGNORE INTO rooms(name,created_at) VALUES(?,?)",(row[0],now()))
  c.execute("UPDATE devices SET room_id=(SELECT id FROM rooms WHERE rooms.name=devices.room) WHERE room_id IS NULL AND room IS NOT NULL")
 ucols=columns(c,"users")
 legacy_without_id="id" not in ucols
 # Die reale 0.1-Datenbank verwendete name/hash statt username/password und keine numerische ID.
 if "id" not in ucols:
  c.execute("ALTER TABLE users ADD COLUMN id INTEGER")
  c.execute("UPDATE users SET id=rowid WHERE id IS NULL")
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
 except FileNotFoundError: return default
class Veyon:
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
  except HTTPError as e: raise RuntimeError(f"Veyon HTTP {e.code}: {e.read(400).decode(errors='replace')}")
  except URLError as e: raise RuntimeError(f"Veyon nicht erreichbar: {e.reason}")
 def login(self):
  p=Path(self.cfg.get("key_file",f"/etc/veyon/keys/private/{self.cfg.get('key_name','default')}/key"))
  if not p.is_file(): raise RuntimeError("Veyon-Schlüsseldatei fehlt")
  r=self.request("POST",f"authentication/{self.host}",{"method":"0c69b301-81b4-42d6-8fae-128cdd113314","credentials":{"keyname":self.cfg.get("key_name","default"),"keydata":p.read_text()}}); self.uid=r.get("connection-uid")
  if not self.uid: raise RuntimeError("Veyon-Authentifizierung fehlgeschlagen")
  time.sleep(2)
 def close(self):
  if self.uid:
   time.sleep(5)
   try: self.request("DELETE",f"authentication/{self.host}")
   except RuntimeError: pass
 def action(self,name,payload):
  uid,active,args=FEATURES[name]
  if name=="nachricht": args={"text":payload.get("text","")}
  if name=="programm": args={"applications":[payload["application"]]}
  if name=="webseite": args={"websiteUrls":[payload["url"]]}
  return self.request("PUT",f"feature/{uid}",{"active":active,"arguments":args})
def image_type(raw):
 return "png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else "jpeg" if raw.startswith(b"\xff\xd8\xff") else None
def veyon(host,name=None,payload=None,screen=False):
 v=Veyon(host)
 try:
  v.login(); return v.request("GET","framebuffer",binary=True) if screen else v.action(name,payload)
 finally: v.close()
def respond(start,status,value,headers=()):
 raw=json.dumps(value,ensure_ascii=False).encode(); start(status,[("Content-Type","application/json; charset=utf-8"),("Content-Length",str(len(raw))),("Cache-Control","no-store")]+list(headers)); return [raw]
def session_cookie(token,max_age=None):
 secure="" if os.getenv("SCHULLINUX_TEST_INSECURE_COOKIE")=="1" else "; Secure"
 age="" if max_age is None else "; Max-Age=0"
 return f"slmc_session={token}{age}; HttpOnly{secure}; SameSite=Strict; Path=/"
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
def name(x):
 x=str(x).strip()
 if not re.fullmatch(r"[\w äöüÄÖÜß.()/-]{1,80}",x):raise ValueError("Ungültiger Name")
 return x
def host(x):
 x=str(x).strip().lower()
 if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}",x):raise ValueError("Ungültiger Hostname")
 return x
def audit(u,act,ids,result):
 with con() as c:c.execute("INSERT INTO audit(at,username,action,targets,result) VALUES(?,?,?,?,?)",(now(),u["username"],act,json.dumps(ids),json.dumps(result)))
def api(env,start):
 path=env["PATH_INFO"]; method=env["REQUEST_METHOD"]
 if path=="/api/health":return respond(start,"200 OK",{"status":"ok","version":VERSION})
 if path=="/api/login" and method=="POST":
  d=body(env)
  with con() as c:
   u=c.execute("SELECT * FROM users WHERE username=?",(d.get("username",""),)).fetchone()
   if not u or not password_ok(d.get("password",""),u["password"]):return respond(start,"401 Unauthorized",{"error":"Anmeldung fehlgeschlagen"})
   token,csrf=secrets.token_urlsafe(32),secrets.token_urlsafe(24); c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(token,u["id"],csrf,int(time.time())+TTL))
  return respond(start,"200 OK",{"user":{"username":u["username"],"role":u["role"]},"csrf":csrf},[("Set-Cookie",session_cookie(token))])
 if path=="/api/logout" and method=="POST":
  protect(env)
  jar=cookies.SimpleCookie(env.get("HTTP_COOKIE","")); token=jar.get("slmc_session")
  if token:
   with con() as c:c.execute("DELETE FROM sessions WHERE token=?",(token.value,))
  return respond(start,"200 OK",{"ok":True},[("Set-Cookie",session_cookie("",0))])
 if path=="/api/me":
  u=current(env);return respond(start,"200 OK",{"user":dict(u) if u else None})
 if path=="/api/inventory" and method=="GET":
  if not current(env):raise PermissionError("Anmeldung erforderlich")
  with con() as c:return respond(start,"200 OK",{"rooms":[dict(x) for x in c.execute("SELECT * FROM rooms ORDER BY name")],"devices":[dict(x) for x in c.execute("SELECT d.*,r.name room FROM devices d LEFT JOIN rooms r ON r.id=d.room_id ORDER BY room,name")]})
 if path=="/api/devices/status" and method=="GET":
  if not current(env):raise PermissionError("Anmeldung erforderlich")
  with con() as c: devices=[dict(x) for x in c.execute("SELECT id,host FROM devices WHERE enabled=1")]
  def check(d):
   try:
    v=Veyon(d["host"]); data=v.request("GET",f"hoststate/{d['host']}"); return d["id"],{"online":bool(data)}
   except RuntimeError as e:return d["id"],{"online":False,"error":str(e)}
  results={}
  with ThreadPoolExecutor(max_workers=8) as pool:
   for future in as_completed([pool.submit(check,d) for d in devices]):
    key,value=future.result();results[key]=value
  return respond(start,"200 OK",{"devices":results})
 d=body(env) if method=="POST" else {}
 if path=="/api/rooms" and method=="POST":
  protect(env,True)
  with con() as c:c.execute("INSERT INTO rooms(name,created_at) VALUES(?,?)",(name(d.get("name","")),now()))
  return respond(start,"201 Created",{"ok":True})
 if path=="/api/devices" and method=="POST":
  protect(env,True)
  with con() as c:c.execute("INSERT INTO devices(name,host,room_id,created_at) VALUES(?,?,?,?)",(name(d.get("name","")),host(d.get("host","")),d.get("room_id") or None,now()))
  return respond(start,"201 Created",{"ok":True})
 if path=="/api/users" and method=="POST":
  protect(env,True)
  if d.get("role") not in ("lehrkraft","administrator") or len(d.get("password",""))<12:raise ValueError("Rolle oder Passwort ungültig (mindestens 12 Zeichen)")
  with con() as c:c.execute("INSERT INTO users(username,password,role,created_at) VALUES(?,?,?,?)",(name(d.get("username","")),password_hash(d["password"]),d["role"],now()))
  return respond(start,"201 Created",{"ok":True})
 if path=="/api/action" and method=="POST":
  u=protect(env); act=d.get("action"); ids=d.get("device_ids",[])
  if act not in FEATURES or not isinstance(ids,list) or not ids:raise ValueError("Aktion oder Geräteauswahl ungültig")
  if act in ("herunterfahren","neustarten") and u["role"]!="administrator":raise PermissionError("Diese Aktion ist Administratoren vorbehalten")
  if act=="webseite" and not re.match(r"^https?://",d.get("url","")):raise ValueError("Nur HTTP(S)-URLs sind erlaubt")
  if act=="programm" and not re.match(r"^[\w .:/\\-]{1,250}$",d.get("application","")):raise ValueError("Ungültiger Programmaufruf")
  with con() as c: devices=[dict(x) for x in c.execute("SELECT * FROM devices WHERE id IN (%s) AND enabled=1"%",".join("?"*len(ids)),ids)]
  result=[]
  for x in devices:
   try:veyon(x["host"],act,d);result.append({"id":x["id"],"ok":True})
   except RuntimeError as e:result.append({"id":x["id"],"ok":False,"error":str(e)})
  audit(u,act,ids,result);return respond(start,"200 OK",{"results":result})
 m=re.fullmatch(r"/api/devices/(\d+)/screen",path)
 if m and method=="GET":
  if not current(env):raise PermissionError("Anmeldung erforderlich")
  with con() as c:x=c.execute("SELECT * FROM devices WHERE id=? AND enabled=1",(m.group(1),)).fetchone()
  if not x:return respond(start,"404 Not Found",{"error":"Gerät nicht gefunden"})
  try:raw=veyon(x["host"],screen=True)
  except RuntimeError as e:return respond(start,"502 Bad Gateway",{"error":str(e)})
  fmt=image_type(raw)
  if not fmt:return respond(start,"502 Bad Gateway",{"error":"Veyon lieferte kein unterstütztes Bildformat"})
  start("200 OK",[("Content-Type","image/png" if fmt=="png" else "image/jpeg"),("Content-Length",str(len(raw))),("Cache-Control","no-store")]);return [raw]
 return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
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
  if env["PATH_INFO"] in ("/","/index.html"):
   raw=(Path(__file__).parent/"static/index.html").read_bytes();start("200 OK",[("Content-Type","text/html; charset=utf-8"),("Content-Length",str(len(raw))),("Content-Security-Policy","default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; base-uri 'none'; frame-ancestors 'none'")]);return [raw]
  return respond(start,"404 Not Found",{"error":"Nicht gefunden"})
 except PermissionError as e:return respond(start,"403 Forbidden",{"error":str(e)})
 except (ValueError,sqlite3.IntegrityError,json.JSONDecodeError) as e:return respond(start,"400 Bad Request",{"error":str(e)})
 except Exception:
  LOG.exception("Unerwarteter Anwendungsfehler für %s",env.get("PATH_INFO"));return respond(start,"500 Internal Server Error",{"error":"Interner Fehler; Details wurden protokolliert"})
if __name__=="__main__":
 from wsgiref.simple_server import make_server
 init_db();make_server("127.0.0.1",8000,application).serve_forever()
