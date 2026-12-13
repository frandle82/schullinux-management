#!/usr/bin/env python3
"""Verwaltungswerkzeuge: initiale Datenbank und Administrator anlegen."""
import argparse, getpass, os
os.environ.setdefault("SCHULLINUX_DATA_DIR", "/var/lib/schullinux")
from app import con, init_db, now, password_hash
p=argparse.ArgumentParser(); s=p.add_subparsers(dest="cmd",required=True); a=s.add_parser("create-admin"); a.add_argument("username")
args=p.parse_args(); init_db()
if args.cmd=="create-admin":
 pw=getpass.getpass("Passwort (mind. 12 Zeichen): ")
 if len(pw)<12: p.error("Passwort muss mindestens 12 Zeichen haben")
 with con() as c:c.execute("INSERT INTO users(username,password,role,created_at) VALUES(?,?,?,?)",(args.username,password_hash(pw),"administrator",now()))
