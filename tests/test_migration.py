#!/usr/bin/env python3
"""Datenbankmigration auf 0.13.0 aus den echten Ständen früherer Veröffentlichungen (Tags): Daten bleiben, Wiederholung ändert nichts."""
import json, os, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAGS = ("v0.7.0", "v0.11.0", "v0.12.0")
MODULES = ("app.py", "agent_server.py", "agent_update.py", "manage.py")


def tag_exists(tag):
    return subprocess.run(["git", "rev-parse", "--verify", "-q", f"refs/tags/{tag}"], cwd=ROOT, capture_output=True).returncode == 0


def checkout(tag, target):
    """Quelltext des Tags in ein eigenes Verzeichnis (git archive, ohne das Arbeitsverzeichnis anzufassen)."""
    archive = subprocess.run(["git", "archive", tag], cwd=ROOT, check=True, capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(target)], input=archive, check=True)


def migrate(code_dir, data):
    env = {**os.environ, "SCHULLINUX_DATA_DIR": str(data), "SCHULLINUX_DB": str(data / "db.sqlite"), "SCHULLINUX_INITIAL_PASSWORD": "SicheresTestpasswort!"}
    done = subprocess.run([sys.executable, "manage.py", "migrate"], cwd=code_dir, env=env, capture_output=True, text=True, timeout=120)
    return done


def dump(db):
    with sqlite3.connect(db) as c:
        tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        data = {t: [tuple(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY 1,2")] for t in tables}
    data["schema_migrations"] = [(r[0],) for r in data.get("schema_migrations", [])]  # Zeitstempel wird bei jedem Lauf erneuert
    return data


class MigrationTest(unittest.TestCase):
    def check(self, tag):
        if not tag_exists(tag):
            self.skipTest(f"Tag {tag} nicht vorhanden")
        with tempfile.TemporaryDirectory() as work:
            old, data = Path(work, "old"), Path(work, "data")
            old.mkdir(); data.mkdir()
            checkout(tag, old)
            first = migrate(old, data)
            self.assertEqual(first.returncode, 0, first.stderr[-500:])
            db = data / "db.sqlite"
            with sqlite3.connect(db) as c:
                c.execute("INSERT INTO rooms(name) VALUES('Raum 1')")
                c.execute("INSERT INTO devices(name,host,room_id,enabled) VALUES('PC-7','pc7.lan',1,1)")
                c.execute("INSERT INTO devices(name,host,enabled) VALUES('PC-8','10.1.1.8',0)")
            before = dump(db)
            self.assertTrue(before["users"], "Der Altstand legt den Administrator selbst an")
            new = migrate(ROOT, data)
            self.assertEqual(new.returncode, 0, new.stderr[-500:])
            after = dump(db)
            for table, rows in before.items():  # nichts geht verloren: jede alte Zeile steht unverändert (Spalten dürfen hinzukommen)
                self.assertIn(table, after, table)
                for row in rows:
                    self.assertTrue(any(tuple(n[:len(row)]) == row for n in after[table]), f"{table}: {row} fehlt oder wurde geändert")
            for table in ("agent_packages", "agent_update_runs", "agent_update_jobs", "device_hostkeys"):
                self.assertIn(table, after)
            with sqlite3.connect(db) as c:
                self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(c.execute("SELECT name FROM devices WHERE id=1").fetchone()[0], "PC-7")
            again = migrate(ROOT, data)  # wiederholbar
            self.assertEqual(again.returncode, 0, again.stderr[-500:])
            self.assertEqual(dump(db), after)

    def test_from_0_7_0(self): self.check("v0.7.0")
    def test_from_0_11_0(self): self.check("v0.11.0")
    def test_from_0_12_0(self): self.check("v0.12.0")

    def test_from_the_0_1_schema(self):
        with tempfile.TemporaryDirectory() as work:
            data = Path(work)
            with sqlite3.connect(data / "db.sqlite") as c:
                c.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT UNIQUE,password TEXT,role TEXT DEFAULT 'lehrkraft',created_at TEXT);"
                                "CREATE TABLE devices(id INTEGER PRIMARY KEY,name TEXT,host TEXT UNIQUE,room TEXT);"
                                "INSERT INTO users(username,password,role) VALUES('lehrer','x','lehrkraft');INSERT INTO devices(name,host,room) VALUES('PC-1','pc1','R1');")
            done = migrate(ROOT, data)
            self.assertEqual(done.returncode, 0, done.stderr[-500:])
            with sqlite3.connect(data / "db.sqlite") as c:
                self.assertEqual(c.execute("SELECT username FROM users").fetchone()[0], "lehrer")
                self.assertEqual(c.execute("SELECT name,host FROM devices").fetchone(), ("PC-1", "pc1"))
                self.assertEqual(c.execute("SELECT name FROM rooms").fetchone()[0], "R1")

    def test_already_migrated_0_13_0_is_stable(self):
        with tempfile.TemporaryDirectory() as work:
            data = Path(work)
            self.assertEqual(migrate(ROOT, data).returncode, 0)
            first = dump(data / "db.sqlite")
            self.assertEqual(migrate(ROOT, data).returncode, 0)
            self.assertEqual(dump(data / "db.sqlite"), first)


if __name__ == "__main__":
    unittest.main()
