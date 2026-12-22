"""Speicherverwaltung 0.17.0: Einstellungen, Reservierung, Quoten, Abgleich, Löschprotokoll (Architekturvertrag 8.2 und 8.4).

Nur Standardbibliothek; importiert kein anderes Projektmodul. Die DDL der Tabellen upload_sessions, transfer_jobs und
transfer_job_items liegt hier zentral, damit die Reservierung sie summieren kann; uploads.py/transfers.py rufen storage.migrate.
Jeder Übergang ist eine kurze BEGIN-IMMEDIATE-Transaktion; hier wird nie Netz, SFTP oder Hash berechnet."""
import os, sqlite3, time

GIB = 2 ** 30
MIB = 2 ** 20

# key: (Standard, Minimum, Maximum)
SETTINGS = {
    "library_total": (20 * GIB, 1 * GIB, 4096 * GIB),
    "library_per_owner": (5 * GIB, 64 * MIB, 4096 * GIB),
    "uploads_open_max": (3, 1, 50),
    "lanes": (4, 2, 16),
    "lanes_exam_reserved": (1, 1, 4),
    "chunk": (8 * MIB, 64 * 1024, 64 * MIB),
    "file_max": (100 * MIB, 1 * MIB, 4 * GIB),
    "reserve_pct": (10, 1, 50),
    "reserve_min": (2 * GIB, 64 * MIB, 1024 * GIB),
    "upload_ttl": (86400, 600, 7 * 86400),
}

# Zustände, in denen eine Zeile Platz reserviert hält (Summe ergibt "reserviert") und Endzustände.
OPEN = {"upload_sessions": ("open", "verifying"),
        "transfer_jobs": ("queued", "running", "cancelling"),
        "exam_closures": ("claimed", "messaging", "locking", "collecting", "archiving")}
FINAL = {"upload_sessions": ("complete", "consumed", "failed", "aborted", "expired"),
         "transfer_jobs": ("done", "partial", "failed", "cancelled", "expired", "unknown"),
         "exam_closures": ("done", "partial", "failed", "unknown")}
DELETION_CATEGORIES = ("uploads", "upload_sessions", "collections", "exams", "library", "leftover")
DELETION_REASONS = ("retention", "user", "admin", "expired", "orphan", "abort")

DDL = (
    "CREATE TABLE IF NOT EXISTS storage_settings(key TEXT PRIMARY KEY,value INTEGER NOT NULL,updated_at INTEGER NOT NULL,updated_by TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE IF NOT EXISTS deletion_log(id INTEGER PRIMARY KEY,at INTEGER NOT NULL,actor TEXT NOT NULL,"
    "category TEXT NOT NULL CHECK(category IN ('uploads','upload_sessions','collections','exams','library','leftover')),"
    "object_id TEXT NOT NULL DEFAULT '',count INTEGER NOT NULL DEFAULT 0,bytes INTEGER NOT NULL DEFAULT 0,"
    "reason TEXT NOT NULL CHECK(reason IN ('retention','user','admin','expired','orphan','abort')),dry_run INTEGER NOT NULL DEFAULT 0)",
    "CREATE TABLE IF NOT EXISTS upload_sessions(id TEXT PRIMARY KEY,owner_id INTEGER REFERENCES users(id) ON DELETE SET NULL,"
    "owner_name TEXT NOT NULL DEFAULT '',purpose TEXT NOT NULL CHECK(purpose IN ('transfer','library')),filename TEXT NOT NULL,"
    "size INTEGER NOT NULL CHECK(size>=1),sha256 TEXT NOT NULL DEFAULT '',received INTEGER NOT NULL DEFAULT 0,"
    "reserved_bytes INTEGER NOT NULL DEFAULT 0 CHECK(reserved_bytes>=0),"
    "state TEXT NOT NULL CHECK(state IN ('open','verifying','complete','consumed','failed','aborted','expired')),"
    "created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,expires_at INTEGER NOT NULL,error TEXT NOT NULL DEFAULT '',"
    "CHECK(received>=0 AND received<=size))",
    "CREATE INDEX IF NOT EXISTS upload_sessions_owner ON upload_sessions(owner_id,state)",
    "CREATE INDEX IF NOT EXISTS upload_sessions_expiry ON upload_sessions(state,expires_at)",
    "CREATE TABLE IF NOT EXISTS transfer_jobs(id TEXT PRIMARY KEY,"
    "kind TEXT NOT NULL CHECK(kind IN ('distribute','collect','exam_collect','zip','archive')),"
    "owner_id INTEGER,owner_name TEXT NOT NULL DEFAULT '',priority INTEGER NOT NULL DEFAULT 2 CHECK(priority BETWEEN 0 AND 3),"
    "state TEXT NOT NULL CHECK(state IN ('queued','running','cancelling','done','partial','failed','cancelled','expired','unknown')),"
    "exam_closure_id INTEGER,retry_of TEXT,legacy_transfer_id TEXT,archive_id TEXT,reserved_bytes INTEGER NOT NULL DEFAULT 0 CHECK(reserved_bytes>=0),"
    "total_bytes INTEGER NOT NULL DEFAULT 0,done_bytes INTEGER NOT NULL DEFAULT 0,items_total INTEGER NOT NULL DEFAULT 0,"
    "items_done INTEGER NOT NULL DEFAULT 0,created_at INTEGER NOT NULL,queue_expires_at INTEGER,started_at INTEGER,finished_at INTEGER,"
    "boot_id TEXT NOT NULL DEFAULT '',error_code TEXT NOT NULL DEFAULT '',error TEXT NOT NULL DEFAULT '')",
    "CREATE INDEX IF NOT EXISTS transfer_jobs_queue ON transfer_jobs(state,priority,created_at)",
    "CREATE INDEX IF NOT EXISTS transfer_jobs_owner ON transfer_jobs(owner_id,created_at)",
    "CREATE TABLE IF NOT EXISTS transfer_job_items(job_id TEXT NOT NULL REFERENCES transfer_jobs(id) ON DELETE CASCADE,seq INTEGER NOT NULL,"
    "device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL,device_name TEXT NOT NULL DEFAULT '',file_name TEXT NOT NULL DEFAULT '',"
    "source_kind TEXT NOT NULL DEFAULT 'upload' CHECK(source_kind IN ('upload','library','device')),source_ref TEXT NOT NULL DEFAULT '',"
    "size INTEGER NOT NULL DEFAULT 0,sha256 TEXT NOT NULL DEFAULT '',"
    "state TEXT NOT NULL CHECK(state IN ('pending','running','ok','failed','mismatch','cancelled','unknown')),"
    "bytes_done INTEGER NOT NULL DEFAULT 0,verification TEXT NOT NULL DEFAULT '',error_code TEXT NOT NULL DEFAULT '',error TEXT NOT NULL DEFAULT '',"
    "started_at INTEGER,finished_at INTEGER,PRIMARY KEY(job_id,seq))",
)


class StorageError(OSError):
    """Basis: status ist die HTTP-Antwort, code der maschinenlesbare Grund, Text deutsch und ohne Pfade."""
    status, code = 500, "storage"

    def __init__(self, message, status=None, code=None):
        super().__init__(message)
        self.message = message
        if status:
            self.status = status
        if code:
            self.code = code


class NoSpace(StorageError):
    """Zu wenig Platz nach Abzug der Reservierungen und der Mindestreserve (507, error_code=reserve)."""
    status, code = 507, "reserve"


class QuotaExceeded(NoSpace):
    """Bibliotheksquote überschritten (507, error_code=quota)."""
    code = "quota"


class TooManyUploads(StorageError):
    status, code = 429, "uploads_open"


class TooLarge(StorageError):
    status, code = 413, "file_max"


def now_s():
    return int(time.time())


def migrate(c):
    """Idempotent, additiv. Bestehende Tabellen bleiben unverändert."""
    for statement in DDL:
        c.execute(statement)
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    c.execute("INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES('0.17.0-files',?)", (str(now_s()),))


def backup(source, target):
    """SQLite-Sicherung per Backup-API (vor der Migration). source: geöffnete Verbindung, target: Pfad."""
    destination = sqlite3.connect(str(target))
    try:
        source.backup(destination)
    finally:
        destination.close()


# ---- Einstellungen ----

def clean_setting(key, value):
    if key not in SETTINGS:
        raise ValueError("Unbekannte Einstellung")
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        else:
            raise ValueError("Wert muss eine ganze Zahl sein")
    default, low, high = SETTINGS[key]
    if not low <= value <= high:
        raise ValueError(f"Wert außerhalb des erlaubten Bereichs ({low} bis {high})")
    return value


def get(c, key):
    default = SETTINGS[key][0]
    try:
        row = c.execute("SELECT value FROM storage_settings WHERE key=?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return default
    if not row:
        return default
    try:
        return clean_setting(key, row[0])
    except ValueError:
        return default  # beschädigter Wert: sicherer Standard statt Absturz


def get_all(c):
    values = {key: get(c, key) for key in SETTINGS}
    # Abgeleitete Grenzen müssen zueinander passen: Platz je Person nie größer als gesamt, reservierte Plätze unter der Gesamtzahl.
    values["library_per_owner"] = min(values["library_per_owner"], values["library_total"])
    values["lanes_exam_reserved"] = min(values["lanes_exam_reserved"], values["lanes"] - 1)
    return values


def set_setting(c, key, value, by="", now=None):
    value = clean_setting(key, value)
    c.execute("INSERT INTO storage_settings(key,value,updated_at,updated_by) VALUES(?,?,?,?) "
              "ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at,updated_by=excluded.updated_by",
              (key, value, now if now is not None else now_s(), str(by)[:80]))
    return value


# ---- Reservierung ----

def fs_stat(path):
    """(frei für Nicht-Root, Gesamtgröße) in Bytes. Injizierbar: reserve(..., fs=...)."""
    st = os.statvfs(str(path))
    return st.f_bavail * st.f_frsize, st.f_blocks * st.f_frsize


def tables(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def reserved_total(c, exclude=None):
    """Summe reserved_bytes aller offenen Zeilen. exclude=(Tabelle, id): diese Zeile nicht mitzählen."""
    existing, total = tables(c), 0
    for table, states in OPEN.items():
        if table not in existing:
            continue
        marks = ",".join("?" * len(states))
        sql, args = f"SELECT COALESCE(SUM(reserved_bytes),0) FROM {table} WHERE state IN ({marks})", list(states)
        if exclude and exclude[0] == table:
            sql, args = sql + " AND id<>?", args + [exclude[1]]
        total += c.execute(sql, args).fetchone()[0]
    return total


def minimum_reserve(total, settings=None):
    pct, floor = (settings or {}).get("reserve_pct", SETTINGS["reserve_pct"][0]), (settings or {}).get("reserve_min", SETTINGS["reserve_min"][0])
    return max(total * pct // 100, floor)


def begin(c):
    """Kurze Schreibtransaktion; True, wenn sie hier begonnen wurde (dann gehört das Ende auch hierher)."""
    if c.in_transaction:
        return False
    c.execute("BEGIN IMMEDIATE")
    return True


def library_pending(c, owner_id=None):
    """Größe noch nicht übernommener Bibliotheks-Uploads (zählen zur Quote): (alle, dieses Konto)."""
    marks = "('open','verifying','complete')"
    total = c.execute(f"SELECT COALESCE(SUM(size),0) FROM upload_sessions WHERE purpose='library' AND state IN {marks}").fetchone()[0]
    own = c.execute(f"SELECT COALESCE(SUM(size),0) FROM upload_sessions WHERE purpose='library' AND state IN {marks} AND owner_id IS ?",
                    (owner_id,)).fetchone()[0]
    return total, own


def check_quota(c, add, owner_id, committed, settings=None):
    """committed: (Bibliothek gesamt, dieses Konto) in Bytes aus library.py. Zählt offene Bibliotheks-Uploads mit."""
    settings = settings or get_all(c)
    pending_total, pending_own = library_pending(c, owner_id)
    used_total, used_own = committed[0] + pending_total, committed[1] + pending_own
    if used_total + add > settings["library_total"]:
        raise QuotaExceeded("Die Bibliothek ist voll (Gesamtgrenze erreicht).")
    if used_own + add > settings["library_per_owner"]:
        raise QuotaExceeded("Ihr Speicherplatz in der Bibliothek ist ausgeschöpft.")


def check_upload(c, owner_id, size, settings=None):
    """Größe und Anzahl offener Uploads je Konto (413 / 429); vor der Reservierung, innerhalb derselben Transaktion."""
    settings = settings or get_all(c)
    if not isinstance(size, int) or isinstance(size, bool) or size < 1:
        raise StorageError("Dateigröße ungültig", 400, "size")
    if size > settings["file_max"]:
        raise TooLarge(f"Die Datei ist größer als {settings['file_max'] // MIB} MB.")
    count = c.execute("SELECT COUNT(*) FROM upload_sessions WHERE owner_id IS ? AND state IN ('open','verifying')", (owner_id,)).fetchone()[0]
    if count >= settings["uploads_open_max"]:
        raise TooManyUploads("Zu viele offene Uploads; bitte zuerst einen abschließen oder abbrechen.")


def admit(c, need, path=".", exclude=None, fs=None, settings=None):
    """Zulassung unter dem Schreibsperre der aufrufenden Transaktion (BEGIN IMMEDIATE muss bereits laufen): frei − bedarf ≥ Reserve.
    Wirft NoSpace (507). Gibt die verbleibenden freien Bytes nach Zulassung zurück."""
    settings = settings or get_all(c)
    free, total = (fs or fs_stat)(path)
    reserved = reserved_total(c, exclude)
    left = free - reserved - int(need)
    floor = minimum_reserve(total, settings)
    if left < floor:
        raise NoSpace(f"Zu wenig freier Speicherplatz auf dem Server ({max(free - reserved, 0) // MIB} MB verfügbar, "
                      f"{(int(need) + floor) // MIB} MB nötig).")
    return left


def reserve(c, table, row_id, need, path=".", owner_id=None, library_used=None, quota_add=None, add=False, fs=None, commit=True):
    """Reservierungsprotokoll für eine vorhandene Zeile: BEGIN IMMEDIATE, Quote (falls library_used=callable(c, owner_id)->(gesamt, Konto)),
    Platzprüfung, dann reserved_bytes setzen (add=True: zusätzlich zum bisherigen Wert, z. B. Nachreservieren je Gerät).
    Wirft NoSpace/QuotaExceeded; in dem Fall bleibt reserved_bytes unverändert und die hier begonnene Transaktion wird beendet."""
    if table not in OPEN:
        raise ValueError("Unbekannte Tabelle")
    if need < 0:
        raise ValueError("Bedarf darf nicht negativ sein")
    started = begin(c)
    try:
        row = c.execute(f"SELECT reserved_bytes FROM {table} WHERE id=?", (row_id,)).fetchone()
        if row is None:
            raise KeyError(row_id)
        current = row[0]
        settings = get_all(c)
        if library_used is not None:
            # Eine Upload-Sitzung zählt über library_pending bereits mit (Zeile existiert): sonst würde sie doppelt gerechnet.
            default_add = 0 if table == "upload_sessions" else need
            check_quota(c, default_add if quota_add is None else quota_add, owner_id, library_used(c, owner_id), settings)
        # Die eigene bisherige Reservierung zählt nur bei add=True weiter (dann kommt need obendrauf).
        admit(c, need, path, exclude=None if add else (table, row_id), fs=fs, settings=settings)
        value = current + need if add else need
        c.execute(f"UPDATE {table} SET reserved_bytes=? WHERE id=?", (value, row_id))
    except BaseException:
        if started:
            c.rollback()
        raise
    if started and commit:
        c.commit()
    return value


def release(c, table, row_id):
    """Reservierung freigeben; gehört in dieselbe Transaktion wie der Endzustand (daher kein eigenes Commit)."""
    if table not in OPEN:
        raise ValueError("Unbekannte Tabelle")
    c.execute(f"UPDATE {table} SET reserved_bytes=0 WHERE id=?", (row_id,))


def shrink(c, table, row_id, amount):
    """Reservierung um amount verringern (z. B. je empfangenem Abschnitt), nie unter 0."""
    if table not in OPEN:
        raise ValueError("Unbekannte Tabelle")
    c.execute(f"UPDATE {table} SET reserved_bytes=MAX(reserved_bytes-?,0) WHERE id=?", (max(int(amount), 0), row_id))


def reconcile(c, boot_id, now=None, restart=False):
    """Abgleich beim Start, alle 5 Minuten und nach Fehlern. Gibt Zähler zurück (für Protokoll und Tests).
    - Endzustände und unknown halten nie Platz.
    - Zeilen mit fremder boot_id in laufendem Zustand werden unknown (nie still wiederholt).
    - Abgelaufene offene Uploads werden expired; restart=True: verifying→open (Größenabgleich macht uploads.py)."""
    now = now if now is not None else now_s()
    existing, counts = tables(c), {"released": 0, "unknown": 0, "expired": 0, "reopened": 0}
    for table, states in FINAL.items():
        if table in existing:
            marks = ",".join("?" * len(states))
            counts["released"] += c.execute(f"UPDATE {table} SET reserved_bytes=0 WHERE reserved_bytes<>0 AND state IN ({marks})", states).rowcount
    if "transfer_jobs" in existing:
        counts["unknown"] += c.execute("UPDATE transfer_jobs SET state='unknown',reserved_bytes=0,finished_at=COALESCE(finished_at,?),"
                                       "error_code='restart',error='Server wurde neu gestartet' "
                                       "WHERE state IN ('running','cancelling') AND boot_id<>?", (now, boot_id)).rowcount
        c.execute("UPDATE transfer_job_items SET state='unknown' WHERE state='running' AND job_id IN "
                  "(SELECT id FROM transfer_jobs WHERE state='unknown')")
    if "exam_closures" in existing:
        marks = ",".join("?" * len(OPEN["exam_closures"]))
        counts["unknown"] += c.execute(f"UPDATE exam_closures SET state='unknown',reserved_bytes=0,finished_at=COALESCE(finished_at,?) "
                                       f"WHERE state IN ({marks}) AND boot_id<>?", (now, *OPEN["exam_closures"], boot_id)).rowcount
        # Die Gerätezeilen im selben Schritt: exams_close.recover sieht diese Abschlüsse danach nicht mehr als offen (C17-025).
        c.execute("UPDATE exam_closure_devices SET state='unknown' WHERE state IN ('pending','sent','reported','fetched') AND closure_id IN "
                  "(SELECT id FROM exam_closures WHERE state='unknown')")
    if "upload_sessions" in existing:
        counts["expired"] += c.execute("UPDATE upload_sessions SET state='expired',reserved_bytes=0,updated_at=? "
                                       "WHERE state IN ('open','verifying') AND expires_at<=?", (now, now)).rowcount
        if restart:
            counts["reopened"] += c.execute("UPDATE upload_sessions SET state='open',updated_at=? WHERE state='verifying'", (now,)).rowcount
    return counts


def log_deletion(c, actor, category, object_id="", count=0, size=0, reason="admin", dry_run=False, now=None):
    """Löschprotokoll ohne Dateinamen: nur Kategorie, Objekt-ID (nie ein Name), Anzahl und Bytes."""
    if category not in DELETION_CATEGORIES or reason not in DELETION_REASONS:
        raise ValueError("Löschprotokoll: Kategorie oder Grund unbekannt")
    cur = c.execute("INSERT INTO deletion_log(at,actor,category,object_id,count,bytes,reason,dry_run) VALUES(?,?,?,?,?,?,?,?)",
                    (now if now is not None else now_s(), str(actor)[:80], category, str(object_id)[:80], int(count), int(size), reason, 1 if dry_run else 0))
    return cur.lastrowid


def publish(partial, target):
    """Fertige Datei dauerhaft unter ihren Namen bringen (C17-032): Inhalt und Verzeichniseintrag liegen auf dem Datenträger,
    bevor der Aufrufer den Erfolg in der Datenbank festhält. Ohne das hinterlässt ein Stromausfall eine leere Datei."""
    for path, step in ((partial, lambda: os.replace(partial, target)), (os.path.dirname(os.path.abspath(target)), None)):
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        if step:
            step()
