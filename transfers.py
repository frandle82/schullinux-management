"""Dauerhafte Übertragungswarteschlange 0.17.0 (Architekturvertrag 8.3, 8.4, 8.7). Importiert nur storage und die Standardbibliothek.

Abhängigkeiten (Datenbankverbindung, Ausführer je Auftragsart) übergibt app.py per configure(...); dieses Modul importiert nie app.
- Platzplaner: lanes Plätze (Standard 4), normale Aufträge höchstens lanes-lanes_exam_reserved, Abschlüsse (P0) dürfen jeden freien Platz.
  Wartet ein Abschluss, startet kein neuer normaler Auftrag; laufende werden nie abgebrochen.
  C17-003: normale Aufträge (Verteilen, Einsammeln, ZIP) belegen zusammen höchstens lanes-lanes_exam_reserved-1 Plätze (Standard 2); der letzte normale Platz bleibt
  kurzen synchronen Aufrufen (Upload-Abschnitt, Ein-Anfrage-Upload), die sonst hinter minutenlangen Verteilungen verhungern.
- Jeder laufende Auftrag hat einen eigenen Ausführer-Thread (kein gemeinsamer Pool). Unterrichtsaktionen belegen nie einen Platz.
- Zustände siehe Vertrag 8.3; jeder Übergang ist eine kurze BEGIN-IMMEDIATE-Transaktion, nie Netz/SFTP/Hash darin.
- Zielgeräte je Auftrag unveränderlich: Spalten device_id/device_name/file_name/source_* werden nach dem Anlegen nie geändert."""
import fcntl, threading, time, uuid
from contextlib import contextmanager
from pathlib import Path

import storage

KINDS = ("distribute", "collect", "exam_collect", "zip", "archive")
DEFAULT_PRIORITY = {"exam_collect": 0, "collect": 1, "distribute": 2, "zip": 3, "archive": 3}
FINAL_ITEM = ("ok", "failed", "mismatch", "cancelled", "unknown")
QUEUE_TTL = 30 * 60
EXAM_LANE_WAIT = 120
QUEUE_MAX = 20
PER_USER_MAX = 5

CON = None            # Callable -> sqlite3.Connection (Row-Factory)
DATA = Path(".")
EXECUTORS = {}        # Art -> fn(job: dict, items: list[dict], ctl: Control)
ACTIVITY = None       # optional: Callable(kind) -> Kontextmanager (z. B. sysmon.activity)
BOOT_ID = uuid.uuid4().hex
_COND = threading.Condition()
_USED = {"normal": 0, "exam": 0}
_EXAM_WAITING = [0]
_JOBS_RUNNING = [0]  # laufende normale Aufträge dieses Prozesses (ohne Abschlüsse und synchrone Abschnitte), für die Grenze job_lanes
_LOCK_HANDLE = [None]
_THREADS = {}
_TICKER = [None]


class Busy(storage.StorageError):
    """Alle Übertragungsplätze belegt bzw. Warteschlange voll (429)."""
    status, code = 429, "busy"


class NotFound(storage.StorageError):
    status, code = 404, "not_found"


class BadState(storage.StorageError):
    status, code = 409, "state"


def configure(con=None, data=None, executors=None, boot_id=None, activity=None, queue_max=None, per_user_max=None):
    global CON, DATA, BOOT_ID, ACTIVITY, QUEUE_MAX, PER_USER_MAX
    if con is not None:
        CON = con
    if data is not None:
        DATA = Path(data)
    if executors:
        EXECUTORS.update(executors)
    if boot_id:
        BOOT_ID = boot_id
    if activity is not None:
        ACTIVITY = activity
    if queue_max is not None:
        QUEUE_MAX = queue_max
    if per_user_max is not None:
        PER_USER_MAX = per_user_max


def migrate(c):
    storage.migrate(c)


def _settings():
    c = CON()
    try:
        return storage.get_all(c)
    finally:
        c.close()


# ---- Platzplaner ----

def active():
    """Anzahl belegter Plätze dieses Prozesses (für die Aufbewahrung)."""
    with _COND:
        return _USED["normal"] + _USED["exam"]


_LOCK_BLOCKED = [False]
RETENTION_BUSY = "Aufbewahrung läuft, bitte in einigen Sekunden erneut versuchen."


def _lock_file(on):
    """on=True: geteilte Sperre sichern. False-Rückgabe = die Aufbewahrung hält die exklusive Sperre; neue Plätze werden dann verweigert."""
    try:
        if on and _LOCK_HANDLE[0] is None:
            DATA.mkdir(parents=True, exist_ok=True)
            handle = open(DATA / ".transfer.lock", "a")
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError:
                handle.close()
                _LOCK_BLOCKED[0] = True
                return False
            _LOCK_HANDLE[0] = handle
        elif not on and _LOCK_HANDLE[0] is not None:
            _LOCK_HANDLE[0].close()
            _LOCK_HANDLE[0] = None
    except OSError:
        if on:  # Sperre nicht herstellbar: geschlossen scheitern, nicht ohne Schutz übertragen
            _LOCK_BLOCKED[0] = True
            return False
    _LOCK_BLOCKED[0] = False
    return True


def job_lanes(lanes, reserved):
    """Höchstzahl gleichzeitig laufender normaler Aufträge; der letzte normale Platz bleibt kurzen synchronen Aufrufen (Minimum 1 Auftrag)."""
    return max(lanes - reserved - 1, 1)


def _try_take(exam, lanes, reserved):
    total = _USED["normal"] + _USED["exam"]
    if total >= lanes:
        return False
    if not exam and (_USED["normal"] >= max(lanes - reserved, 1) or _EXAM_WAITING[0] > 0):
        return False
    if not _lock_file(True):
        return False
    _USED["exam" if exam else "normal"] += 1
    return True


def acquire(exam=False, wait=0):
    """Platz belegen. exam=True für Prüfungsabschluss. wait=0: nicht warten (Busy), sonst höchstens wait Sekunden."""
    s = _settings()
    deadline = time.monotonic() + (wait or 0)
    with _COND:
        if exam and wait:
            _EXAM_WAITING[0] += 1
        try:
            while not _try_take(exam, s["lanes"], s["lanes_exam_reserved"]):
                left = deadline - time.monotonic()
                if not wait or left <= 0:
                    if _LOCK_BLOCKED[0]:
                        raise Busy(RETENTION_BUSY)
                    raise Busy(f"Es laufen bereits {s['lanes']} Dateiübertragungen. Bitte in einigen Sekunden erneut versuchen.")
                _COND.wait(min(left, 1.0))
        finally:
            if exam and wait:
                _EXAM_WAITING[0] -= 1
                _COND.notify_all()
    return "exam" if exam else "normal"


def release(kind):
    with _COND:
        _USED[kind] = max(_USED[kind] - 1, 0)
        if _USED["normal"] + _USED["exam"] == 0:
            _lock_file(False)
        _COND.notify_all()


@contextmanager
def lane(kind="upload", exam=False, wait=0):
    """Synchroner Platz (Altaufrufer, Prüfungsabschluss, Kompatibilitäts-Upload). Belegt dieselben Plätze wie die Warteschlange."""
    token = acquire(exam, wait)
    try:
        if ACTIVITY:
            with ACTIVITY(kind):
                yield
        else:
            yield
    finally:
        release(token)


# ---- Hilfen ----

def _tx(c):
    return storage.begin(c)


def _end(c, started):
    if started:
        c.commit()


def _row_dict(row):
    return {k: row[k] for k in row.keys()}


def _authorize(job, owner_id, is_admin):
    if not is_admin and job["owner_id"] != owner_id:
        raise PermissionError("Kein Zugriff auf diesen Auftrag")


def _job(c, job_id):
    row = c.execute("SELECT * FROM transfer_jobs WHERE id=?", (str(job_id),)).fetchone()
    if row is None:
        raise NotFound("Auftrag nicht gefunden")
    return row


def _insert_job(c, owner_id, owner_name, kind, items, priority, retry_of, exam_closure_id, now):
    job_id = uuid.uuid4().hex
    total = sum(max(int(i.get("size") or 0), 0) for i in items)
    c.execute("INSERT INTO transfer_jobs(id,kind,owner_id,owner_name,priority,state,exam_closure_id,retry_of,total_bytes,items_total,created_at,queue_expires_at) "
              "VALUES(?,?,?,?,?,'queued',?,?,?,?,?,?)",
              (job_id, kind, owner_id, str(owner_name)[:80], priority, exam_closure_id, retry_of, total, len(items), now, now + QUEUE_TTL))
    for seq, i in enumerate(items):
        c.execute("INSERT INTO transfer_job_items(job_id,seq,device_id,device_name,file_name,source_kind,source_ref,size,sha256,state) VALUES(?,?,?,?,?,?,?,?,?,'pending')",
                  (job_id, seq, i.get("device_id"), str(i.get("device_name", ""))[:120], str(i.get("file_name", ""))[:200],
                   i.get("source_kind", "upload"), str(i.get("source_ref", "")), int(i.get("size") or 0), str(i.get("sha256", ""))))
    return job_id


def submit(c, owner, kind, items, priority=None, retry_of=None, exam_closure_id=None, now=None, pump_now=True):
    """Legt einen Auftrag mit unveränderlicher Geräteauswahl an und kehrt sofort zurück (HTTP 202). owner: dict mit id und username."""
    if kind not in KINDS:
        raise ValueError("Auftragsart unbekannt")
    if not items:
        raise ValueError("Keine Teilaufträge")
    priority = DEFAULT_PRIORITY[kind] if priority is None else int(priority)
    if not 0 <= priority <= 3:
        raise ValueError("Priorität ungültig")
    now = now if now is not None else storage.now_s()
    started = _tx(c)
    try:
        if priority > 0:  # Abschlüsse (P0) werden nie durch die Warteschlangengrenzen abgewiesen
            waiting = c.execute("SELECT COUNT(*) FROM transfer_jobs WHERE state='queued'").fetchone()[0]
            own = c.execute("SELECT COUNT(*) FROM transfer_jobs WHERE state='queued' AND owner_id IS ?", (owner["id"],)).fetchone()[0]
            if waiting >= QUEUE_MAX or own >= PER_USER_MAX:
                raise Busy("Die Warteschlange ist voll; bitte später erneut versuchen.")
        job_id = _insert_job(c, owner["id"], owner["username"], kind, items, priority, retry_of, exam_closure_id, now)
    except BaseException:
        if started:
            c.rollback()
        raise
    _end(c, started)
    if pump_now:
        pump(now=now)
    return job_id


# ---- Zustandsübergänge ----

class Control:
    """Wird dem Ausführer übergeben: kooperativer Abbruch, Teilauftragsfortschritt, Ergebnis je Gerät."""

    def __init__(self, job_id, items):
        self.job_id, self.items = job_id, items

    def cancelled(self):
        c = CON()
        try:
            row = c.execute("SELECT state FROM transfer_jobs WHERE id=?", (self.job_id,)).fetchone()
            return not row or row["state"] in ("cancelling", "cancelled")
        finally:
            c.close()

    def start_item(self, seq):
        c = CON()
        try:
            started = _tx(c)
            c.execute("UPDATE transfer_job_items SET state='running',started_at=? WHERE job_id=? AND seq=? AND state='pending'", (storage.now_s(), self.job_id, seq))
            _end(c, started)
        finally:
            c.close()

    def finish_item(self, seq, state, bytes_done=0, size=None, sha256=None, verification="", error_code="", error=""):
        """Idempotent: ein bereits endgültiger Teilauftrag bleibt unverändert. Abweichung von Größe/Prüfsumme muss der Ausführer als mismatch melden."""
        if state not in FINAL_ITEM:
            raise ValueError("Teilauftragszustand ungültig")
        c = CON()
        try:
            started = _tx(c)
            cur = c.execute("UPDATE transfer_job_items SET state=?,bytes_done=?,size=COALESCE(?,size),sha256=COALESCE(?,sha256),verification=?,error_code=?,error=?,finished_at=? "
                            "WHERE job_id=? AND seq=? AND state IN ('pending','running')",
                            (state, int(bytes_done), size, sha256, verification[:80], error_code[:40], str(error)[:600], storage.now_s(), self.job_id, seq))
            if cur.rowcount and state == "ok":
                c.execute("UPDATE transfer_jobs SET items_done=items_done+1,done_bytes=done_bytes+? WHERE id=?", (int(bytes_done), self.job_id))
            _end(c, started)
        finally:
            c.close()

    def set_archive(self, archive_id, legacy_id=None):
        c = CON()
        try:
            started = _tx(c)
            c.execute("UPDATE transfer_jobs SET archive_id=?,legacy_transfer_id=? WHERE id=?", (archive_id, legacy_id or archive_id, self.job_id))
            _end(c, started)
        finally:
            c.close()

    def reserve(self, need, add=True, path=None):
        """Nachreservieren (Einsammeln: 2 x Summe nach Auflistung); wirft storage.NoSpace (507)."""
        c = CON()
        try:
            return storage.reserve(c, "transfer_jobs", self.job_id, int(need), path=path or DATA, add=add)
        finally:
            c.close()


def _finalize(job_id, error_code="", error=""):
    """Endzustand aus den Teilaufträgen ableiten; Reservierung in derselben Transaktion frei."""
    c = CON()
    try:
        started = _tx(c)
        job = c.execute("SELECT state FROM transfer_jobs WHERE id=?", (job_id,)).fetchone()
        if not job or job["state"] not in ("running", "cancelling"):
            _end(c, started)
            return
        cancelling = job["state"] == "cancelling"
        if error_code and not cancelling:  # Ausführer abgebrochen (z. B. 507): offene Teilaufträge sind fehlgeschlagen, nicht abgebrochen
            c.execute("UPDATE transfer_job_items SET state='failed',error_code=?,error=?,finished_at=? WHERE job_id=? AND state='pending'",
                      (error_code[:40], error[:600], storage.now_s(), job_id))
        c.execute("UPDATE transfer_job_items SET state='cancelled',finished_at=? WHERE job_id=? AND state='pending'", (storage.now_s(), job_id))
        c.execute("UPDATE transfer_job_items SET state='unknown',finished_at=? WHERE job_id=? AND state='running'", (storage.now_s(), job_id))
        counts = {r[0]: r[1] for r in c.execute("SELECT state,COUNT(*) FROM transfer_job_items WHERE job_id=? GROUP BY state", (job_id,))}
        ok, total = counts.get("ok", 0), sum(counts.values())
        if ok == total:
            state = "done"
        elif cancelling and ok == 0 and set(counts) <= {"cancelled"}:
            state = "cancelled"
        elif ok:
            state = "partial"
        else:
            state = "failed"
        c.execute("UPDATE transfer_jobs SET state=?,finished_at=?,error_code=?,error=?,reserved_bytes=0 WHERE id=?",
                  (state, storage.now_s(), error_code[:40], error[:600], job_id))
        _end(c, started)
    finally:
        c.close()


def _run(job_id, token):
    try:
        c = CON()
        try:
            job = _row_dict(_job(c, job_id))
            items = [_row_dict(r) for r in c.execute("SELECT * FROM transfer_job_items WHERE job_id=? ORDER BY seq", (job_id,))]
        finally:
            c.close()
        code = message = ""
        try:
            executor = EXECUTORS.get(job["kind"])
            if executor is None:
                raise RuntimeError("Kein Ausführer für diese Auftragsart")
            ctx = ACTIVITY(job["kind"]) if ACTIVITY else None
            if ctx:
                with ctx:
                    executor(job, items, Control(job_id, items))
            else:
                executor(job, items, Control(job_id, items))
        except storage.StorageError as e:
            code, message = e.code, e.message
        except Exception as e:
            code, message = "error", str(e)[:300]
        _finalize(job_id, code, message)
    finally:
        with _COND:
            if token == "normal":
                _JOBS_RUNNING[0] = max(_JOBS_RUNNING[0] - 1, 0)
        release(token)
        with _COND:
            _THREADS.pop(job_id, None)
        pump()


def _claim(c, now):
    """Wählt den nächsten startbaren Auftrag (Priorität, dann Alter) und setzt ihn atomar auf running. Gibt (id, token) oder None."""
    s = storage.get_all(c)
    with _COND:
        started = _tx(c)
        rows = c.execute("SELECT id,priority FROM transfer_jobs WHERE state='queued' ORDER BY priority,created_at,rowid").fetchall()
        if rows and rows[0]["priority"] == 0:
            _EXAM_WAITING[0] = max(_EXAM_WAITING[0], 0)
        chosen = None
        for row in rows:
            exam = row["priority"] == 0
            total = _USED["normal"] + _USED["exam"]
            if total >= s["lanes"]:
                break
            if exam or (_USED["normal"] < max(s["lanes"] - s["lanes_exam_reserved"], 1) and _JOBS_RUNNING[0] < job_lanes(s["lanes"], s["lanes_exam_reserved"])
                        and not any(r["priority"] == 0 for r in rows)):
                chosen = (row["id"], exam)
                break
            if not exam:
                break  # ein wartender Abschluss blockiert nachrangige Aufträge; der Platz bleibt dem Abschluss
        if not chosen:
            _end(c, started)
            return None
        if not _lock_file(True):  # Aufbewahrung läuft: Auftrag bleibt queued
            _end(c, started)
            return None
        cur = c.execute("UPDATE transfer_jobs SET state='running',started_at=?,boot_id=? WHERE id=? AND state='queued'", (now, BOOT_ID, chosen[0]))
        _end(c, started)
        if not cur.rowcount:
            if _USED["normal"] + _USED["exam"] == 0:
                _lock_file(False)
            return None
        token = "exam" if chosen[1] else "normal"
        _USED[token] += 1
        if token == "normal":
            _JOBS_RUNNING[0] += 1
        return chosen[0], token


def expire_queue(c, now=None):
    """queued → expired (30 min) und wartende Abschlüsse nach EXAM_LANE_WAIT → failed (kein Übertragungsplatz). Gibt Anzahl zurück."""
    now = now if now is not None else storage.now_s()
    count = 0
    started = _tx(c)
    ids = [r[0] for r in c.execute("SELECT id FROM transfer_jobs WHERE state='queued' AND priority>0 AND queue_expires_at<=?", (now,))]
    for job_id in ids:
        c.execute("UPDATE transfer_jobs SET state='expired',finished_at=?,error_code='queue_expired',error='In der Warteschlange abgelaufen' WHERE id=? AND state='queued'", (now, job_id))
        c.execute("UPDATE transfer_job_items SET state='cancelled',finished_at=? WHERE job_id=? AND state='pending'", (now, job_id))
        count += 1
    late = [r[0] for r in c.execute("SELECT id FROM transfer_jobs WHERE state='queued' AND priority=0 AND created_at+?<=?", (EXAM_LANE_WAIT, now))]
    for job_id in late:
        c.execute("UPDATE transfer_jobs SET state='failed',finished_at=?,error_code='no_lane',error='Kein Übertragungsplatz' WHERE id=? AND state='queued'", (now, job_id))
        c.execute("UPDATE transfer_job_items SET state='failed',error_code='no_lane',error='Kein Übertragungsplatz',finished_at=? WHERE job_id=? AND state='pending'", (now, job_id))
        count += 1
    _end(c, started)
    return count


def pump(now=None):
    """Startet so viele wartende Aufträge, wie Plätze frei sind (je Auftrag ein eigener Thread). Kehrt sofort zurück."""
    now = now if now is not None else storage.now_s()
    started_ids = []
    c = CON()
    try:
        expire_queue(c, now)
        while True:
            claimed = _claim(c, now)
            if not claimed:
                break
            job_id, token = claimed
            thread = threading.Thread(target=_run, args=(job_id, token), daemon=True, name="sl-uebertragung")
            with _COND:
                _THREADS[job_id] = thread
            thread.start()
            started_ids.append(job_id)
    finally:
        c.close()
    return started_ids


def start(interval=2.0):
    """Hintergrundtakt: Abläufe und neue Plätze erkennen (z. B. nach Neustart eines anderen Prozesses)."""
    if _TICKER[0] and _TICKER[0].is_alive():
        return

    def loop():
        while True:
            try:
                pump()
            except Exception:
                pass
            time.sleep(interval)
    _TICKER[0] = threading.Thread(target=loop, daemon=True, name="sl-warteschlange")
    _TICKER[0].start()


def wait_idle(timeout=10.0):
    """Für Tests und Beendigung: wartet, bis alle Ausführer dieses Prozesses fertig sind."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with _COND:
            threads = list(_THREADS.values())
        if not threads:
            return True
        threads[0].join(0.05)
    return False


def recover(c, boot_id=None, now=None):
    """Neustartabgleich: running/cancelling → unknown, Teilaufträge running → unknown, Reservierung 0, nie automatische Wiederholung."""
    global BOOT_ID
    if boot_id:
        BOOT_ID = boot_id
    started = _tx(c)
    counts = storage.reconcile(c, BOOT_ID, now=now, restart=True)
    # Offene Teilaufträge bleiben pending: manuell wiederholbar, nie automatisch.
    _end(c, started)
    return counts


def open_jobs(c):
    """Anzahl offener Aufträge in der Datenbank (für die Aufbewahrung, auch aus manage.py)."""
    try:
        return c.execute("SELECT COUNT(*) FROM transfer_jobs WHERE state IN ('queued','running','cancelling')").fetchone()[0]
    except Exception:
        return 0


def cancel(c, job_id, owner_id, is_admin=False, now=None):
    """queued → cancelled sofort; running → cancelling (der Ausführer hält an der nächsten Teilauftragsgrenze an). Idempotent."""
    now = now if now is not None else storage.now_s()
    started = _tx(c)
    try:
        job = _job(c, job_id)
        _authorize(job, owner_id, is_admin)
        state = job["state"]
        if state == "queued":
            c.execute("UPDATE transfer_jobs SET state='cancelled',finished_at=?,reserved_bytes=0 WHERE id=? AND state='queued'", (now, job_id))
            c.execute("UPDATE transfer_job_items SET state='cancelled',finished_at=? WHERE job_id=? AND state='pending'", (now, job_id))
            state = "cancelled"
        elif state == "running":
            c.execute("UPDATE transfer_jobs SET state='cancelling' WHERE id=? AND state='running'", (job_id,))
            state = "cancelling"
    except BaseException:
        if started:
            c.rollback()
        raise
    _end(c, started)
    return state


def retry(c, job_id, owner, is_admin=False, items=None, now=None):
    """Manuelle Wiederholung = NEUER Auftrag (retry_of) mit nur den offenen Teilaufträgen (failed/mismatch/cancelled/unknown/pending);
    items: optionale Liste von seq zur weiteren Einschränkung. Doppelklick liefert den bereits offenen Wiederholungsauftrag."""
    job = _job(c, job_id)
    _authorize(job, owner["id"], is_admin)
    if job["kind"] == "exam_collect":
        raise BadState("Prüfungsabholungen werden nicht hier wiederholt; bitte POST /api/exams/<id>/closure/recollect verwenden")
    if job["state"] in ("queued", "running", "cancelling"):
        raise BadState("Der Auftrag läuft noch")
    existing = c.execute("SELECT id FROM transfer_jobs WHERE retry_of=? AND state IN ('queued','running','cancelling')", (job_id,)).fetchone()
    if existing:
        return existing[0]
    rows = c.execute("SELECT * FROM transfer_job_items WHERE job_id=? AND state<>'ok' ORDER BY seq", (job_id,)).fetchall()
    if items is not None:
        wanted = {int(x) for x in items}
        rows = [r for r in rows if r["seq"] in wanted]
    if not rows:
        raise ValueError("Keine offenen Teilaufträge")
    new_items = [{k: r[k] for k in ("device_id", "device_name", "file_name", "source_kind", "source_ref", "size", "sha256")} for r in rows]
    return submit(c, {"id": job["owner_id"] if is_admin else owner["id"], "username": job["owner_name"]}, job["kind"], new_items,
                  priority=job["priority"], retry_of=job_id, exam_closure_id=job["exam_closure_id"], now=now)


# ---- Abfragen ----

def _view(job, items=None):
    out = {"id": job["id"], "kind": job["kind"], "state": job["state"], "priority": job["priority"], "owner": job["owner_name"],
           "retry_of": job["retry_of"], "archive_id": job["archive_id"], "created_at": job["created_at"], "started_at": job["started_at"],
           "finished_at": job["finished_at"], "error_code": job["error_code"], "error": job["error"],
           "bytes_done": job["done_bytes"], "bytes_total": job["total_bytes"], "items_done": job["items_done"], "items_total": job["items_total"],
           "finished": job["state"] not in ("queued", "running", "cancelling")}
    if job["archive_id"]:
        out["download"] = f"/api/files/collections/{job['archive_id']}.zip"
    if items is not None:
        out["results"] = [{"id": i["device_id"], "name": i["device_name"], "file": i["file_name"], "state": i["state"],
                           "ok": i["state"] == "ok", "bytes_done": i["bytes_done"], "size": i["size"], "sha256": i["sha256"],
                           "verification": i["verification"], "error_code": i["error_code"], "error": i["error"]} for i in items]
    return out


def get(c, job_id, owner_id, is_admin=False):
    job = _job(c, job_id)
    _authorize(job, owner_id, is_admin)
    items = c.execute("SELECT * FROM transfer_job_items WHERE job_id=? ORDER BY seq", (job_id,)).fetchall()
    return _view(job, items)


def list_jobs(c, owner_id, is_admin=False, limit=50):
    if is_admin:
        rows = c.execute("SELECT * FROM transfer_jobs ORDER BY created_at DESC,rowid DESC LIMIT ?", (limit,)).fetchall()
    else:
        rows = c.execute("SELECT * FROM transfer_jobs WHERE owner_id IS ? ORDER BY created_at DESC,rowid DESC LIMIT ?", (owner_id, limit)).fetchall()
    return [_view(r) for r in rows]
