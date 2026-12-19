#!/usr/bin/env python3
"""Verwaltungswerkzeuge und WSGI-Startpunkt für bestehende Installationen."""
import argparse, getpass, json, os, sqlite3,threading
from pathlib import Path
os.environ.setdefault("SCHULLINUX_DATA_DIR", "/var/lib/schullinux")
import agent_server, agent_update
from app import DATA, VERSION, con, init_db, make_app_server, now, password_hash,watch_exams,retention_run,retention_save,retention_status

def compatibility_check():
    app_dir=Path(os.getenv("SCHULLINUX_APP_DIR","/opt/schullinux")); data_dir=Path(os.getenv("SCHULLINUX_DATA_DIR","/var/lib/schullinux"))
    required=(app_dir/"app.py", data_dir/"db.sqlite")
    missing=[str(x) for x in required if not x.exists()]
    if missing: raise RuntimeError("Bestehende Installation unvollständig: "+", ".join(missing))
    with sqlite3.connect(data_dir/"db.sqlite") as c:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise RuntimeError("SQLite-Integritätsprüfung fehlgeschlagen")
        tables={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users","devices"} <= tables: raise RuntimeError("0.1-Datenbank enthält Benutzer- oder Gerätetabelle nicht")

p=argparse.ArgumentParser(); s=p.add_subparsers(dest="cmd",required=True)
a=s.add_parser("create-admin"); a.add_argument("username")
s.add_parser("migrate"); s.add_parser("check-compatibility")
m=s.add_parser("set-control-mode",help="Betriebsart der Geräteansteuerung setzen"); m.add_argument("mode",choices=agent_server.CONTROL_MODES)
m.add_argument("--only-if-unset",action="store_true",help="nur setzen, wenn noch keine Betriebsart gespeichert ist (Neuinstallation)")
s.add_parser("retention-show",help="Aufbewahrungsfristen anzeigen")
r=s.add_parser("retention-set",help="Aufbewahrungsfristen (Tage) setzen"); r.add_argument("--uploads",type=int,dest="uploads_days"); r.add_argument("--collections",type=int,dest="collections_days"); r.add_argument("--exams",type=int,dest="exams_days")
r=s.add_parser("retention-run",help="Abgelaufene Uploads/Abgaben jetzt löschen"); r.add_argument("--dry-run",action="store_true",help="nur anzeigen, nichts löschen")
serve=s.add_parser("serve"); serve.add_argument("--bind",default="127.0.0.1"); serve.add_argument("--port",default=8000,type=int)
args=p.parse_args()
if args.cmd=="check-compatibility": compatibility_check(); print("Kompatibilität OK")
elif args.cmd=="migrate": init_db(recover=False); print("Migration 0.2.1 OK")
elif args.cmd=="set-control-mode":
 init_db(recover=False)
 with con() as c:
  if args.only_if_unset and agent_server.get_setting(c,"control_mode",None) is not None: print("Betriebsart bleibt unverändert")
  else: agent_server.set_setting(c,"control_mode",args.mode,"manage.py"); print("Betriebsart:",args.mode)
elif args.cmd=="retention-show":
 init_db(recover=False)
 with con() as c: print(json.dumps(retention_status(c),indent=1,ensure_ascii=False))
elif args.cmd=="retention-set":
 init_db(recover=False); values={k:v for k,v in vars(args).items() if k.endswith("_days") and v is not None}
 if not values: p.error("Mindestens --uploads, --collections oder --exams angeben")
 try:
  with con() as c: print(json.dumps(retention_save(c,values,"manage.py"),indent=1))
 except ValueError as e: p.error(str(e))
elif args.cmd=="retention-run":
 init_db(recover=False); print(json.dumps(retention_run(dry_run=args.dry_run,actor="manage.py"),indent=1,ensure_ascii=False))
elif args.cmd=="create-admin":
 init_db(recover=False); pw=getpass.getpass("Passwort (mind. 12 Zeichen): ")
 if len(pw)<12: p.error("Passwort muss mindestens 12 Zeichen haben")
 with con() as c:c.execute("INSERT INTO users(username,password,role,created_at) VALUES(?,?,?,?)",(args.username,password_hash(pw),"administrator",now()))
elif args.cmd=="serve":
 init_db()
 agent_server.start(DATA,con)
 with con() as c:agent_update.scan(c,VERSION)
 agent_update.watch(con,VERSION)
 threading.Thread(target=watch_exams,daemon=True).start()
 make_app_server(args.bind,args.port).serve_forever()
