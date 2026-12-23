#!/usr/bin/env python3
"""Abschnittsweise Uploads (0.17.0): uploads.py gegen eine echte SQLite-Datei und ein Temp-Verzeichnis."""
import hashlib, io, os, sqlite3, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import storage, uploads

ALICE, BOB, ADMIN = 1, 2, 3
ROOMY = lambda path, need=0: (10 ** 12, 10 ** 12)  # reichlich freier Platz
FS = ROOMY


def sha(data):
    return hashlib.sha256(data).hexdigest()


class UploadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        uploads.configure(self.dir)
        self.c = sqlite3.connect(self.dir / "db.sqlite", timeout=5)
        self.c.row_factory = sqlite3.Row
        self.addCleanup(self.c.close)
        self.c.execute("CREATE TABLE users(id INTEGER PRIMARY KEY)")
        storage.migrate(self.c)
        self.c.commit()

    def make(self, data=b"x" * 100, owner=ALICE, name="a.txt", purpose="transfer"):
        return uploads.create(self.c, owner, "alice", purpose, name, len(data), sha(data), fs=FS)

    def test_chunks_in_order_then_finalize_and_consume(self):
        data = os.urandom(1000)
        up = self.make(data)
        self.assertFalse(up["resumed"])
        self.assertEqual(uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(data[:400]), 400), 400)
        self.assertEqual(uploads.put_chunk(self.c, ALICE, up["id"], 400, io.BytesIO(data[400:]), 600), 1000)
        path = uploads.finalize(self.c, ALICE, up["id"])
        self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
        target = self.dir / "uploads" / "ziel.bin"
        uploads.consume(self.c, up["id"], target)
        self.assertEqual(target.read_bytes(), data)
        uploads.consume(self.c, up["id"], target)  # idempotent
        row = self.c.execute("SELECT state,reserved_bytes FROM upload_sessions WHERE id=?", (up["id"],)).fetchone()
        self.assertEqual((row["state"], row["reserved_bytes"]), ("consumed", 0))

    def test_wrong_offset_is_rejected_and_nothing_overwritten(self):
        up = self.make(b"a" * 100)
        uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b"a" * 50), 50)
        for bad in (0, 10, 60):
            with self.assertRaises(uploads.OffsetMismatch) as ctx:
                uploads.put_chunk(self.c, ALICE, up["id"], bad, io.BytesIO(b"b" * 10), 10)
            self.assertEqual(ctx.exception.received, 50)
        self.assertEqual(uploads.status(self.c, ALICE, up["id"])["received"], 50)
        self.assertEqual((self.dir / "uploads/.sessions" / f"{up['id']}.part").read_bytes(), b"a" * 50)

    def test_chunk_limit_and_size_limit(self):
        up = self.make(b"a" * 10)
        with self.assertRaises(uploads.UploadError):
            uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b"a" * 11), 11)  # über die angekündigte Größe
        with self.assertRaises(storage.TooLarge):
            uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b""), storage.get(self.c, "chunk") + 1)
        with self.assertRaises(storage.TooLarge):
            uploads.create(self.c, ALICE, "a", "transfer", "big.bin", storage.get(self.c, "file_max") + 1, sha(b"x"), fs=FS)

    def test_resume_after_interrupted_chunk_truncates_partial_write(self):
        data = b"z" * 100
        up = self.make(data)

        class Dies:
            def __init__(self):
                self.sent = False

            def read(self, n):
                if self.sent:
                    raise ConnectionResetError("abgebrochen")
                self.sent = True
                return b"z" * 30
        with self.assertRaises(uploads.UploadError):
            uploads.put_chunk(self.c, ALICE, up["id"], 0, Dies(), 60)
        st = uploads.status(self.c, ALICE, up["id"])
        self.assertEqual(st["received"], 0)  # nie ein halber Abschnitt als bestätigt
        self.assertEqual(uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(data), 100), 100)
        # Absturz zwischen fsync und Zeilenupdate: Datei länger als Zeile -> Statusabgleich schneidet ab
        up2 = self.make(b"q" * 40, name="b.txt")
        part = self.dir / "uploads/.sessions" / f"{up2['id']}.part"
        part.write_bytes(b"q" * 25)
        self.assertEqual(uploads.status(self.c, ALICE, up2["id"])["received"], 0)
        self.assertEqual(part.stat().st_size, 0)

    def test_browser_restart_resumes_by_identity(self):
        data = os.urandom(300)
        up = self.make(data)
        uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(data[:100]), 100)
        again = self.make(data)  # neue Browsersitzung, dieselbe Datei
        self.assertTrue(again["resumed"])
        self.assertEqual((again["id"], uploads.status(self.c, ALICE, again["id"])["received"]), (up["id"], 100))
        other = self.make(os.urandom(300))  # gleiche Größe, anderer Hash: neue Sitzung
        self.assertNotEqual(other["id"], up["id"])

    def test_hash_mismatch_never_succeeds(self):
        up = uploads.create(self.c, ALICE, "a", "transfer", "a.txt", 10, sha(b"richtig!!!"), fs=FS)
        uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b"falsch!!!!"), 10)
        with self.assertRaises(uploads.UploadError) as ctx:
            uploads.finalize(self.c, ALICE, up["id"])
        self.assertEqual(ctx.exception.status, 422)
        row = self.c.execute("SELECT state,reserved_bytes FROM upload_sessions WHERE id=?", (up["id"],)).fetchone()
        self.assertEqual((row["state"], row["reserved_bytes"]), ("failed", 0))
        with self.assertRaises(uploads.BadState):
            uploads.consume(self.c, up["id"], self.dir / "x")

    def test_a_second_chunk_while_one_is_running_asks_to_retry(self):
        """C17-015: 409 wäre für den Browser endgültig und würde den Upload verwerfen."""
        up = self.make(b"a" * 10)
        uploads._BUSY.add(up["id"])
        self.addCleanup(uploads._BUSY.discard, up["id"])
        with self.assertRaises(uploads.ChunkBusy) as ctx:
            uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b"a" * 10), 10)
        self.assertEqual((ctx.exception.status, ctx.exception.code), (429, "upload_busy"))

    def test_a_silent_or_broken_client_is_an_incomplete_chunk(self):
        """Lese-Timeout und Verbindungsabbruch sind keine Serverfehler; der bestätigte Stand bleibt."""
        up = self.make(b"a" * 10)
        for error in (TimeoutError("timed out"), ConnectionResetError()):
            class Stream:
                sent = False

                def read(self, n, error=error):
                    if Stream.sent:
                        raise error
                    Stream.sent = True
                    return b"aaaa"
            with self.assertRaises(uploads.UploadError) as ctx:
                uploads.put_chunk(self.c, ALICE, up["id"], 0, Stream(), 10)
            self.assertEqual(ctx.exception.status, 400)
            self.assertEqual(uploads.status(self.c, ALICE, up["id"])["received"], 0)
        uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b"a" * 10), 10)  # Sperre ist frei

    def test_incomplete_cannot_finalize(self):
        up = self.make(b"a" * 10)
        with self.assertRaises(uploads.BadState):
            uploads.finalize(self.c, ALICE, up["id"])

    def test_authorization_owner_or_admin(self):
        up = self.make()
        with self.assertRaises(PermissionError):
            uploads.status(self.c, BOB, up["id"])
        with self.assertRaises(PermissionError):
            uploads.put_chunk(self.c, BOB, up["id"], 0, io.BytesIO(b"x"), 1)
        with self.assertRaises(PermissionError):
            uploads.abort(self.c, BOB, up["id"])
        self.assertEqual(uploads.status(self.c, ADMIN, up["id"], is_admin=True)["id"], up["id"])
        uploads.abort(self.c, ADMIN, up["id"], is_admin=True)
        self.assertFalse((self.dir / "uploads/.sessions" / f"{up['id']}.part").exists())
        with self.assertRaises(uploads.NotFound):
            uploads.status(self.c, ALICE, "f" * 32)

    def test_open_upload_limit_is_per_user(self):
        for i in range(storage.get(self.c, "uploads_open_max")):
            self.make(os.urandom(20), name=f"{i}.txt")
        with self.assertRaises(storage.TooManyUploads) as ctx:
            self.make(os.urandom(20), name="viel.txt")
        self.assertEqual(ctx.exception.status, 429)
        self.make(os.urandom(20), owner=BOB)  # anderes Konto unbeeinflusst

    def test_no_space_returns_507_and_leaves_no_row(self):
        with self.assertRaises(storage.NoSpace) as ctx:
            uploads.create(self.c, ALICE, "a", "transfer", "a.txt", 100, sha(b"x"), fs=lambda p: (1000, 10 ** 12))
        self.assertEqual(ctx.exception.status, 507)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM upload_sessions").fetchone()[0], 0)

    def test_reservation_shrinks_with_each_chunk(self):
        up = self.make(b"a" * 100)
        reserved = lambda: self.c.execute("SELECT reserved_bytes FROM upload_sessions WHERE id=?", (up["id"],)).fetchone()[0]
        self.assertEqual(reserved(), 100)
        uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b"a" * 40), 40)
        self.assertEqual(reserved(), 60)

    def test_cleanup_expires_idle_keeps_active_and_verifying(self):
        old, active, verifying = self.make(b"1" * 10, name="o"), self.make(b"2" * 10, name="a"), self.make(b"3" * 10, name="v")
        self.c.execute("UPDATE upload_sessions SET state='verifying' WHERE id=?", (verifying["id"],))
        now = storage.now_s()
        self.c.execute("UPDATE upload_sessions SET expires_at=? WHERE id IN (?,?)", (now - 1, old["id"], verifying["id"]))
        self.c.commit()
        self.assertEqual(uploads.cleanup(self.c, now=now), 1)
        states = {r["id"]: r["state"] for r in self.c.execute("SELECT id,state FROM upload_sessions")}
        self.assertEqual((states[old["id"]], states[active["id"]], states[verifying["id"]]), ("expired", "open", "verifying"))
        self.assertFalse((self.dir / "uploads/.sessions" / f"{old['id']}.part").exists())
        self.assertTrue((self.dir / "uploads/.sessions" / f"{active['id']}.part").exists())
        self.assertTrue((self.dir / "uploads/.sessions" / f"{verifying['id']}.part").exists())
        log = self.c.execute("SELECT category,reason FROM deletion_log").fetchall()
        self.assertEqual([(r[0], r[1]) for r in log], [("upload_sessions", "expired")])

    def test_cleanup_removes_part_of_session_expired_by_reconcile(self):
        up = self.make(b"1" * 10)
        now = storage.now_s()
        self.c.execute("UPDATE upload_sessions SET expires_at=? WHERE id=?", (now - 1, up["id"]))
        storage.reconcile(self.c, "boot", now=now)
        self.c.commit()
        self.assertEqual(uploads.cleanup(self.c, now=now), 1)
        self.assertFalse((self.dir / "uploads/.sessions" / f"{up['id']}.part").exists())
        log = self.c.execute("SELECT category,reason FROM deletion_log").fetchall()
        self.assertEqual([(r[0], r[1]) for r in log], [("upload_sessions", "expired")])

    def test_cleanup_orphans_only_after_24h(self):
        directory = self.dir / "uploads/.sessions"
        directory.mkdir(parents=True)
        fresh, stale = directory / ("a" * 32 + ".part"), directory / ("b" * 32 + ".part")
        fresh.write_bytes(b"1")
        stale.write_bytes(b"2")
        os.utime(stale, (1000, 1000))
        self.assertEqual(uploads.cleanup(self.c, now=storage.now_s()), 1)
        self.assertTrue(fresh.exists())
        self.assertFalse(stale.exists())

    def test_symlink_target_is_refused(self):
        up = self.make(b"a" * 10)
        part = self.dir / "uploads/.sessions" / f"{up['id']}.part"
        part.unlink()
        secret = self.dir / "geheim"
        secret.write_bytes(b"geheim")
        part.symlink_to(secret)
        with self.assertRaises(OSError):
            uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b"a" * 10), 10)
        self.assertEqual(secret.read_bytes(), b"geheim")

    def test_chunk_is_streamed_not_buffered(self):
        size = 3 * 1024 * 1024
        up = uploads.create(self.c, ALICE, "a", "transfer", "gross.bin", size, sha(b"0" * size), fs=FS)
        reads = []

        class Stream:
            left = size

            def read(self, n):
                reads.append(n)
                take = min(n, self.left)
                self.left -= take
                return b"0" * take
        uploads.put_chunk(self.c, ALICE, up["id"], 0, Stream(), size)
        self.assertLessEqual(max(reads), uploads.READ_BLOCK)  # nie der ganze Abschnitt auf einmal

    def test_filename_sanitised(self):
        self.assertEqual(uploads.clean_name("../../etc/passwd"), "passwd")
        self.assertEqual(uploads.clean_name("Üb ung (Teil A).txt"), "Üb ung (Teil A).txt")  # C17-027
        self.assertEqual(uploads.clean_name("a*b?.txt"), "a_b_.txt")
        long = uploads.clean_name("ä" * 200 + ".pdf")
        self.assertTrue(long.endswith(".pdf") and uploads.valid_name(long) and len(long.encode()) <= 220)
        self.assertTrue(uploads.valid_file_id("0" * 32 + "-Übung.txt"))
        for bad in ("0" * 32 + "-a/b", "0" * 32 + "-*", "0" * 32 + "-..", "x-a"):
            self.assertFalse(uploads.valid_file_id(bad), bad)
        with self.assertRaises(uploads.UploadError):
            uploads.clean_name("..")

    def test_consume_never_overwrites(self):
        up = self.make(b"a" * 10)
        uploads.put_chunk(self.c, ALICE, up["id"], 0, io.BytesIO(b"a" * 10), 10)
        uploads.finalize(self.c, ALICE, up["id"])
        target = self.dir / "vorhanden"
        target.write_bytes(b"alt")
        with self.assertRaises(FileExistsError):
            uploads.consume(self.c, up["id"], target)
        self.assertEqual(target.read_bytes(), b"alt")


if __name__ == "__main__":
    unittest.main()
