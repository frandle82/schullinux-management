#!/usr/bin/env python3
"""Materialbibliothek 0.17.0 (library.py): Migration, Berechtigungen, Quoten, Versionen, Suche, Integrität, Containment, Löschen."""
import hashlib, os, sqlite3, tempfile, unittest
from pathlib import Path

import library, storage

MIB = storage.MIB
A = {"id": 1, "username": "anna", "role": "lehrkraft"}
B = {"id": 2, "username": "bert", "role": "lehrkraft"}
ADMIN = {"id": 9, "username": "admin", "role": "administrator"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.c = sqlite3.connect(str(self.dir / "db.sqlite"))
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA foreign_keys=ON")
        self.c.execute("CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT,role TEXT)")
        for u in (A, B, ADMIN):
            self.c.execute("INSERT INTO users VALUES(?,?,?)", (u['id'], u['username'], u['role']))
        storage.migrate(self.c)
        library.migrate(self.c)
        self.c.commit()
        (self.dir / "data").mkdir()
        (self.dir / "stage").mkdir()
        self.counter = 0
        library.configure(data_dir=self.dir / "data", consume=self.consume, status=self.status, in_use=lambda i, v: False)

    def upload(self, owner, name="Aufgabe.pdf", data=b"hallo welt", purpose="library", state="complete", sha=None, size=None):
        self.counter += 1
        uid = f"up{self.counter}"
        (self.dir / "stage" / uid).write_bytes(data)
        self.c.execute("INSERT INTO upload_sessions(id,owner_id,owner_name,purpose,filename,size,sha256,state,created_at,updated_at,expires_at) VALUES(?,?,?,?,?,?,?,?,1,1,?)",
                       (uid, owner["id"], owner["username"], purpose, name, size if size is not None else len(data),
                        sha if sha is not None else hashlib.sha256(data).hexdigest(), state, 10 ** 12))
        self.c.commit()
        return uid

    def consume(self, c, upload_id, target):
        os.rename(self.dir / "stage" / upload_id, target)
        c.execute("UPDATE upload_sessions SET state='consumed' WHERE id=?", (upload_id,))

    def status(self, c, owner_id, upload_id, is_admin):
        r = c.execute("SELECT * FROM upload_sessions WHERE id=?", (upload_id,)).fetchone()
        if r is None or (not is_admin and r["owner_id"] != owner_id):
            raise LookupError("nein")
        return dict(r)

    def make(self, user=A, title="Arbeitsblatt", **kw):
        return library.create_item(self.c, user, title, kw.pop("description", ""), kw.pop("category", ""), self.upload(user, **kw))


class Migration(Base):
    def test_idempotent_and_legacy_table(self):
        library.migrate(self.c)
        library.migrate(self.c)
        self.assertEqual(1, self.c.execute("SELECT COUNT(*) FROM schema_migrations WHERE version='0.17.0-library'").fetchone()[0])
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE library_items(id TEXT PRIMARY KEY,owner_id INTEGER,owner_name TEXT,title TEXT NOT NULL,description TEXT,current_version INTEGER,created_at INTEGER,updated_at INTEGER,deleted_at INTEGER,delete_after INTEGER)")
        storage.migrate(c)
        library.migrate(c)
        library.migrate(c)
        self.assertIn("category", {r[1] for r in c.execute("PRAGMA table_info(library_items)")})


class Permissions(Base):
    def test_other_teacher_sees_nothing(self):
        item = self.make(A)
        i = item["id"]
        self.assertEqual(0, library.list_items(self.c, B)["total"])
        for call in (lambda: library.get_item(self.c, B, i), lambda: library.open_for_download(self.c, B, i, 1),
                     lambda: library.verify(self.c, B, i), lambda: library.delete_item(self.c, B, i),
                     lambda: library.delete_version(self.c, B, i, 1), lambda: library.source_for_distribution(self.c, B, i, 1),
                     lambda: library.add_version(self.c, B, i, self.upload(B)), lambda: library.update_item(self.c, B, i, title="x")):
            with self.assertRaises(library.NotFound):
                call()
        with self.assertRaises(library.NotFound) as foreign:
            library.get_item(self.c, B, i)
        with self.assertRaises(library.NotFound) as missing:
            library.get_item(self.c, B, "gibtsnicht")
        self.assertEqual(str(foreign.exception), str(missing.exception))
        with self.assertRaises(PermissionError):
            library.list_items(self.c, B, owner_id=1)
        self.assertEqual(1, self.c.execute("SELECT COUNT(*) FROM library_versions WHERE deleted_at IS NULL").fetchone()[0])

    def test_admin_all_and_owner_filter(self):
        self.make(A)
        self.make(B, title="Anderes")
        self.assertEqual(2, library.list_items(self.c, ADMIN)["total"])
        self.assertEqual(1, library.list_items(self.c, ADMIN, owner_id=2)["total"])
        item = library.list_items(self.c, ADMIN, owner_id=1)["items"][0]
        self.assertEqual("ok", library.verify(self.c, ADMIN, item["id"])["status"])
        self.assertEqual("library", library.source_for_distribution(self.c, ADMIN, item["id"])["source_kind"])
        library.delete_item(self.c, ADMIN, item["id"])
        self.assertEqual("admin", self.c.execute("SELECT reason FROM deletion_log").fetchone()[0])

    def test_foreign_upload_not_usable(self):
        up = self.upload(B)
        with self.assertRaises(library.NotFound):
            library.create_item(self.c, A, "x", "", "", up)

    def test_anonymous(self):
        with self.assertRaises(PermissionError):
            library.list_items(self.c, {})

    def test_wrong_purpose_or_state(self):
        for kw in ({"purpose": "transfer"}, {"state": "open"}):
            with self.assertRaises(library.Conflict):
                library.create_item(self.c, A, "x", "", "", self.upload(A, **kw))


class Quota(Base):
    def test_per_owner_507(self):
        storage.set_setting(self.c, "library_per_owner", 64 * MIB)
        self.c.commit()
        self.make(A, data=b"x" * (40 * MIB))
        up = self.upload(A, data=b"y" * (30 * MIB))
        item = library.list_items(self.c, A)["items"][0]
        with self.assertRaises(storage.QuotaExceeded) as e:
            library.add_version(self.c, A, item["id"], up)
        self.assertEqual((507, "quota"), (e.exception.status, e.exception.code))
        self.assertEqual("complete", self.c.execute("SELECT state FROM upload_sessions WHERE id=?", (up,)).fetchone()[0])  # Upload bleibt erhalten
        self.make(B, data=b"z" * (40 * MIB))  # anderes Konto unberührt

    def test_total_507(self):
        storage.set_setting(self.c, "library_total", 1024 * MIB)
        self.c.commit()
        settings = storage.get_all(self.c)
        self.assertEqual(1024 * MIB, settings["library_total"])
        self.c.execute("INSERT INTO upload_sessions(id,owner_id,owner_name,purpose,filename,size,state,created_at,updated_at,expires_at) VALUES('big',2,'b','library','f',?, 'open',1,1,?)",
                       (1024 * MIB, 10 ** 12))
        self.c.commit()
        with self.assertRaises(storage.QuotaExceeded):
            self.make(A)
        self.assertEqual(0, library.list_items(self.c, A)["total"])

    def test_usage(self):
        self.make(A, data=b"1234")
        self.make(B, data=b"123456")
        self.assertEqual(4, library.usage(self.c, A)["used_own"])
        self.assertEqual(10, library.usage(self.c, A)["used_total"])
        self.assertNotIn("owners", library.usage(self.c, A))
        self.assertEqual({4, 6}, {o["bytes"] for o in library.usage(self.c, ADMIN)["owners"]})


class Versions(Base):
    def test_versioning_and_old_download(self):
        item = self.make(A, data=b"v1")
        item = library.add_version(self.c, A, item["id"], self.upload(A, name="neu.pdf", data=b"version zwei"))
        self.assertEqual(2, item["current_version"])
        self.assertEqual([2, 1], [v["version"] for v in item["versions"]])
        self.assertNotIn("path", item["versions"][0])
        p1, n1, s1, h1 = library.open_for_download(self.c, A, item["id"], 1)
        p2 = library.open_for_download(self.c, A, item["id"])
        self.assertEqual(b"v1", p1.read_bytes())
        self.assertEqual(b"version zwei", p2[0].read_bytes())
        self.assertEqual((2, hashlib.sha256(b"v1").hexdigest()), (s1, h1))
        self.assertEqual("1-Aufgabe.pdf", p1.name)
        self.assertEqual(14, library.usage(self.c, A)["used_own"])

    def test_integrity_check_on_take(self):
        up = self.upload(A, data=b"abc", sha="0" * 64)
        with self.assertRaises(library.IntegrityError):
            library.create_item(self.c, A, "x", "", "", up)
        self.assertEqual([], list((self.dir / "data" / "library").glob("*/*")))
        self.assertEqual(0, self.c.execute("SELECT COUNT(*) FROM library_items").fetchone()[0])

    def test_validation(self):
        with self.assertRaises(library.Invalid):
            library.create_item(self.c, A, "  ", "", "", self.upload(A))
        with self.assertRaises(library.Invalid):
            library.create_item(self.c, A, "t" * 500, "", "", self.upload(A))

    def test_no_auto_delete(self):
        item = self.make(A)
        self.assertIsNone(self.c.execute("SELECT delete_after FROM library_items WHERE id=?", (item["id"],)).fetchone()[0])
        self.assertIsNone(self.c.execute("SELECT deleted_at FROM library_items WHERE id=?", (item["id"],)).fetchone()[0])


class Search(Base):
    def test_text_category_paging(self):
        self.make(A, title="Bruch 100%", description="Prozent", category="Mathe", name="a_b.pdf")
        self.make(A, title="Bruchrechnen", description="Brüche", category="Mathe", name="ab.pdf")
        self.make(A, title="Gedicht", description="Faust", category="Deutsch", name="faust.txt")
        search = lambda **kw: {i["title"] for i in library.list_items(self.c, A, **kw)["items"]}
        self.assertEqual({"Bruch 100%"}, search(q="100%"))       # % ist kein Platzhalter
        self.assertEqual(set(), search(q="%"[:0] + "1%0"))
        self.assertEqual({"Bruch 100%"}, search(q="a_b"))        # _ ist kein Platzhalter (ab.pdf passt nicht), Dateiname
        self.assertEqual({"Bruch 100%", "Bruchrechnen"}, search(q="bruch"))
        self.assertEqual({"Gedicht"}, search(category="Deutsch"))
        self.assertEqual({"Gedicht"}, search(q="faust", category="Deutsch"))
        self.assertEqual(set(), search(q="' OR 1=1 --"))
        self.assertEqual(set(), search(q="\\"))
        page = library.list_items(self.c, A, limit=2, offset=0)
        self.assertEqual((3, 2), (page["total"], len(page["items"])))
        self.assertEqual(1, len(library.list_items(self.c, A, limit=2, offset=2)["items"]))
        self.assertEqual([("Deutsch", 1), ("Mathe", 2)], [(x["category"], x["count"]) for x in library.categories(self.c, A)])

    def test_unicode_equivalents(self):
        nfd = "Mu\u0308ller.pdf"
        item = self.make(A, title="Ü", name=nfd)
        self.assertEqual("Müller.pdf", item["versions"][0]["filename"])  # NFC gespeichert
        self.assertEqual(1, library.list_items(self.c, A, q=nfd)["total"])
        self.assertEqual(1, library.list_items(self.c, A, q="Müller")["total"])
        item = library.add_version(self.c, A, item["id"], self.upload(A, name="Müller.pdf", data=b"zwei"))
        self.assertEqual(2, len(item["versions"]))
        self.assertEqual(2, len({v["version"] for v in item["versions"]}))
        files = sorted(p.name for p in (self.dir / "data" / "library" / item["id"]).iterdir())
        self.assertEqual(["1-Müller.pdf", "2-Müller.pdf"], files)

    def test_safe_name(self):
        for raw, want in (("../../etc/passwd", "passwd"), ("a\\b\\c.txt", "c.txt"), ("a\x00b\n.txt", "a_b_.txt"), ("..", "datei"), ("", "datei"), ("  .hidden ", "hidden")):
            self.assertEqual(want, library.safe_name(raw), raw)
        long = library.safe_name("x" * 300 + ".pdf")
        self.assertEqual((120, True), (len(long), long.endswith(".pdf")))


class Integrity(Base):
    def test_verify_detects_tampering_and_missing(self):
        item = self.make(A, data=b"original")
        path = library.open_for_download(self.c, A, item["id"])[0]
        self.assertEqual("ok", library.verify(self.c, A, item["id"])["status"])
        path.write_bytes(b"manipuli")  # gleiche Größe, anderer Inhalt
        self.assertEqual("mismatch", library.verify(self.c, A, item["id"])["status"])
        path.write_bytes(b"kurz")
        self.assertEqual("mismatch", library.verify(self.c, A, item["id"])["status"])
        with self.assertRaises(library.IntegrityError):
            library.open_for_download(self.c, A, item["id"])
        path.unlink()
        self.assertEqual("fehlt", library.verify(self.c, A, item["id"])["status"])
        with self.assertRaises(library.NotFound):
            library.open_for_download(self.c, A, item["id"])

    def test_symlink_and_traversal_rejected(self):
        item = self.make(A, data=b"original")
        path = library.open_for_download(self.c, A, item["id"])[0]
        secret = self.dir / "secret.txt"
        secret.write_bytes(b"original")
        path.unlink()
        path.symlink_to(secret)
        with self.assertRaises(library.UnsafePath):
            library.open_for_download(self.c, A, item["id"])
        self.assertEqual("mismatch", library.verify(self.c, A, item["id"])["status"])
        with self.assertRaises(library.UnsafePath):
            library.source_for_distribution(self.c, A, item["id"])
        path.unlink()
        # Verzeichnis-Symlink
        d = path.parent
        d.rmdir()
        other = self.dir / "other"
        other.mkdir()
        (other / path.name).write_bytes(b"original")
        d.symlink_to(other)
        with self.assertRaises(library.UnsafePath):
            library.open_for_download(self.c, A, item["id"])
        d.unlink()
        for bad in ("../x", "/etc/passwd", "a/../../x", ""):
            with self.assertRaises(library.UnsafePath):
                library._resolve(bad)
        self.assertTrue(secret.exists())

    def test_delete_never_follows_symlink(self):
        item = self.make(A, data=b"original")
        path = library.open_for_download(self.c, A, item["id"])[0]
        secret = self.dir / "secret.txt"
        secret.write_bytes(b"geheim")
        path.unlink()
        path.symlink_to(secret)
        library.delete_item(self.c, A, item["id"])
        self.assertTrue(secret.exists())

    def test_distribution_source(self):
        item = self.make(A, data=b"abc")
        src = library.source_for_distribution(self.c, A, item["id"], 1)
        self.assertEqual(("library", f"{item['id']}:1", "Aufgabe.pdf", 3), (src["source_kind"], src["source_ref"], src["file_name"], src["size"]))
        self.assertEqual(hashlib.sha256(b"abc").hexdigest(), src["sha256"])
        self.assertTrue(Path(src["path"]).is_file())


class Deleting(Base):
    def test_in_use_blocks(self):
        item = self.make(A)
        busy = lambda i, v: True
        with self.assertRaises(library.InUse) as e:
            library.delete_item(self.c, A, item["id"], in_use=busy)
        self.assertEqual(409, e.exception.status)
        with self.assertRaises(library.InUse):
            library.delete_version(self.c, A, item["id"], 1, in_use=busy)
        self.assertEqual("ok", library.verify(self.c, A, item["id"])["status"])
        self.assertEqual(0, self.c.execute("SELECT COUNT(*) FROM deletion_log").fetchone()[0])
        library.configure(in_use=lambda i, v: (i, v) == (item["id"], 1))
        with self.assertRaises(library.InUse):
            library.delete_item(self.c, A, item["id"])

    def test_soft_delete_version_and_item(self):
        item = self.make(A, data=b"v1")
        item = library.add_version(self.c, A, item["id"], self.upload(A, data=b"v2xx"))
        path2 = library.open_for_download(self.c, A, item["id"])[0]
        library.delete_version(self.c, A, item["id"], 2)
        self.assertFalse(path2.exists())
        item = library.get_item(self.c, A, item["id"])
        self.assertEqual((1, [1]), (item["current_version"], [v["version"] for v in item["versions"]]))
        self.assertEqual(2, self.c.execute("SELECT COUNT(*) FROM library_versions WHERE item_id=?", (item["id"],)).fetchone()[0])  # Zeile bleibt (weich)
        self.assertEqual(2, library.usage(self.c, A)["used_own"])
        with self.assertRaises(library.NotFound):
            library.open_for_download(self.c, A, item["id"], 2)
        library.delete_item(self.c, A, item["id"])
        self.assertEqual(0, library.list_items(self.c, A)["total"])
        self.assertEqual(0, library.usage(self.c, A)["used_own"])
        self.assertIsNotNone(self.c.execute("SELECT deleted_at FROM library_items WHERE id=?", (item["id"],)).fetchone()[0])
        self.assertFalse((self.dir / "data" / "library" / item["id"]).exists())
        log = self.c.execute("SELECT category,reason,count,bytes,object_id FROM deletion_log ORDER BY id").fetchall()
        self.assertEqual([("library", "user"), ("library", "user")], [(r[0], r[1]) for r in log])
        self.assertNotIn("Aufgabe", "".join(r[4] for r in log))  # keine Dateinamen

    def test_new_version_number_not_reused(self):
        item = self.make(A)
        library.add_version(self.c, A, item["id"], self.upload(A, data=b"zwei"))
        library.delete_version(self.c, A, item["id"], 2)
        item = library.add_version(self.c, A, item["id"], self.upload(A, data=b"drei"))
        self.assertEqual(3, item["current_version"])


if __name__ == "__main__":
    unittest.main()
