"""Abschnittsweise, wiederaufnehmbare Uploads 0.17.0 (Architekturvertrag 8.2/8.3). Importiert nur storage und die Standardbibliothek.

Datei: DATA/uploads/.sessions/<id>.part (0600, O_NOFOLLOW, nie im Arbeitsspeicher gepuffert). Reihenfolge je Abschnitt:
pwrite + fsync, danach erst die Zeile (received). Bei Abbruch dazwischen gilt die Zeile; überschüssige Bytes werden abgeschnitten.
Kein Hash, keine Dateiarbeit innerhalb einer Datenbanktransaktion."""
import hashlib, os, re, stat, threading, time, unicodedata, uuid
from pathlib import Path

import storage

DATA = Path(os.getenv("SCHULLINUX_DATA_DIR", "/var/lib/schullinux"))
READ_BLOCK = 64 * 1024
ORPHAN_AGE = 24 * 3600
NAME_BYTES = 220  # mit der 32-stelligen Kennung davor unter der Grenze von 255 Bytes je Dateiname
SHA_RE = re.compile(r"[0-9a-f]{64}")
_BUSY, _BUSY_LOCK = set(), threading.Lock()


class UploadError(storage.StorageError):
    status, code = 400, "upload"


class NotFound(UploadError):
    status, code = 404, "not_found"


class OffsetMismatch(UploadError):
    """409: der Client muss bei `received` weitermachen (Antwort enthält den bestätigten Offset)."""
    status, code = 409, "offset"

    def __init__(self, received):
        super().__init__("Falscher Offset; bitte beim bestätigten Stand fortsetzen.")
        self.received = received


class BadState(UploadError):
    status, code = 409, "state"


class ChunkBusy(BadState):
    """429 statt 409: Nach einem Verbindungsabbruch hält der alte Abschnitt den Upload noch bis zum Lese-Timeout; der Client soll
    später wiederholen, nicht den Upload verwerfen (C17-015)."""
    status, code = 429, "upload_busy"


def configure(data=None):
    global DATA
    if data is not None:
        DATA = Path(data)


def session_dir():
    return DATA / "uploads" / ".sessions"


def part_path(upload_id):
    if not re.fullmatch(r"[0-9a-f]{32}", str(upload_id)):
        raise NotFound("Upload nicht gefunden")
    return session_dir() / f"{upload_id}.part"


def allowed_char(c):
    """Buchstaben (auch Umlaute), Ziffern und wenige Zeichen; keine Pfad-, Glob- oder Quoting-Zeichen von sftp."""
    kind = unicodedata.category(c)
    return c in " ._-()+," or kind[0] in "LM" or kind == "Nd"


def valid_name(value):
    return 0 < len(value) <= 120 and value not in (".", "..") and all(map(allowed_char, value)) and len(value.encode()) <= NAME_BYTES


def valid_file_id(value):
    """Speichername eines Uploads: Kennung, Bindestrich, Dateiname (auch Grundlage der Aufbewahrung)."""
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{32}-.+", value, re.S)) and valid_name(value[33:])


def clean_name(value):
    """Strenge Bereinigung: NFC, nur Basisname, nur erlaubte Zeichen (C17-027: Umlaute bleiben), keine führenden Punkte, höchstens 120 Zeichen und 220 Bytes."""
    text = unicodedata.normalize("NFC", str(value or "")).replace("\\", "/").rsplit("/", 1)[-1]
    text = "".join(ch if allowed_char(ch) else "_" for ch in text).strip(" .")
    stem, dot, ext = text.rpartition(".")
    if not (dot and stem and len(ext) <= 16):
        stem, dot, ext = text, "", ""
    while stem and (len(stem + dot + ext) > 120 or len((stem + dot + ext).encode()) > NAME_BYTES):  # Endung bleibt erhalten
        stem = stem[:-1]
    text = (stem + dot + ext).strip(" .")
    if not text:
        raise UploadError("Dateiname ungültig")
    return text


def migrate(c):
    storage.migrate(c)


def _now(now):
    return now if now is not None else storage.now_s()


def _row(c, upload_id):
    row = c.execute("SELECT * FROM upload_sessions WHERE id=?", (str(upload_id),)).fetchone()
    if row is None:
        raise NotFound("Upload nicht gefunden")
    return row


def _authorize(row, owner_id, is_admin):
    if not is_admin and row["owner_id"] != owner_id:
        raise PermissionError("Kein Zugriff auf diesen Upload")


def _commit(c, started):
    if started:
        c.commit()


def _open_part(path, flags):
    fd = os.open(str(path), flags | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise UploadError("Zieldatei ist keine einfache Datei")
    return fd


def _unlink(path):
    try:
        os.unlink(str(path))
    except FileNotFoundError:
        pass


def _view(row):
    return {"id": row["id"], "state": row["state"], "filename": row["filename"], "size": row["size"], "sha256": row["sha256"],
            "received": row["received"], "purpose": row["purpose"], "expires_at": row["expires_at"]}


def create(c, owner_id, owner_name, purpose, filename, size, sha256, now=None, library_used=None, quota_add=None, fs=None):
    """Legt eine Sitzung an (oder setzt eine offene mit gleicher Identität Besitzer+Zweck+Name+Größe+SHA-256 fort: resumed=True)."""
    if purpose not in ("transfer", "library"):
        raise UploadError("Zweck ungültig")
    sha256 = str(sha256 or "").lower()
    if not SHA_RE.fullmatch(sha256):
        raise UploadError("SHA-256 ungültig")
    name = clean_name(filename)
    now = _now(now)
    started = storage.begin(c)
    upload_id = "0" * 32
    try:
        existing = c.execute("SELECT * FROM upload_sessions WHERE owner_id IS ? AND purpose=? AND filename=? AND size=? AND sha256=? AND state='open'",
                             (owner_id, purpose, name, size if isinstance(size, int) else -1, sha256)).fetchone()
        if existing:
            _commit(c, started)
            return {**_view(existing), "resumed": True, "chunk": storage.get(c, "chunk")}
        settings = storage.get_all(c)
        storage.check_upload(c, owner_id, size, settings)
        upload_id = uuid.uuid4().hex
        c.execute("INSERT INTO upload_sessions(id,owner_id,owner_name,purpose,filename,size,sha256,received,reserved_bytes,state,created_at,updated_at,expires_at) "
                  "VALUES(?,?,?,?,?,?,?,0,0,'open',?,?,?)",
                  (upload_id, owner_id, str(owner_name)[:80], purpose, name, size, sha256, now, now, now + settings["upload_ttl"]))
        storage.reserve(c, "upload_sessions", upload_id, size, path=DATA if DATA.exists() else ".", owner_id=owner_id,
                        library_used=library_used if purpose == "library" else None, quota_add=quota_add, fs=fs, commit=False)
        directory = session_dir()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(_open_part(part_path(upload_id), os.O_WRONLY | os.O_CREAT | os.O_EXCL))
    except BaseException:
        if started:
            c.rollback()
        try:
            _unlink(part_path(upload_id))
        except Exception:
            pass
        raise
    _commit(c, started)
    return {**_view(_row(c, upload_id)), "resumed": False, "chunk": settings["chunk"]}


def _reconcile_one(c, row, holds_busy=False):
    """Bestätigter Offset = Zeile; Datei wird darauf gebracht (Überschuss abschneiden). Fehlende Bytes: Zeile folgt der Datei."""
    if row["state"] != "open":
        return row["received"]
    with _BUSY_LOCK:
        if not holds_busy and row["id"] in _BUSY:
            return row["received"]  # ein Abschnitt wird gerade geschrieben: nicht kürzen (sonst Datenverlust im laufenden Schreibvorgang)
        if not holds_busy:
            _BUSY.add(row["id"])
    try:
        return _reconcile_locked(c, row)
    finally:
        if not holds_busy:
            with _BUSY_LOCK:
                _BUSY.discard(row["id"])


def _reconcile_locked(c, row):
    try:
        fd = _open_part(part_path(row["id"]), os.O_RDWR)
    except FileNotFoundError:
        actual = 0
    else:
        try:
            actual = os.fstat(fd).st_size
            if actual > row["received"]:
                os.ftruncate(fd, row["received"])
                os.fsync(fd)
                actual = row["received"]
        finally:
            os.close(fd)
    if actual < row["received"]:
        started = storage.begin(c)
        c.execute("UPDATE upload_sessions SET received=?,reserved_bytes=reserved_bytes+? WHERE id=? AND state='open'",
                  (actual, row["received"] - actual, row["id"]))
        _commit(c, started)
    return actual


def status(c, owner_id, upload_id, is_admin=False):
    row = _row(c, upload_id)
    _authorize(row, owner_id, is_admin)
    received = _reconcile_one(c, row)
    row = _row(c, upload_id)
    return {**_view(row), "received": received, "chunk": storage.get(c, "chunk")}


def put_chunk(c, owner_id, upload_id, offset, stream, length, now=None):
    """Hängt genau `length` Bytes aus `stream` am bestätigten Offset an; gibt den neuen received-Wert zurück."""
    row = _row(c, upload_id)
    _authorize(row, owner_id, False)
    if row["state"] != "open":
        raise BadState("Upload ist nicht mehr offen")
    if not isinstance(length, int) or length < 1 or length > storage.get(c, "chunk"):
        raise storage.TooLarge("Abschnitt zu groß oder leer", 413, "chunk")
    if not isinstance(offset, int) or offset < 0:
        raise UploadError("Offset ungültig")
    with _BUSY_LOCK:
        if upload_id in _BUSY:
            raise ChunkBusy("Für diesen Upload läuft bereits ein Abschnitt; bitte in einigen Sekunden erneut versuchen.")
        _BUSY.add(upload_id)
    try:
        received = _reconcile_one(c, _row(c, upload_id), holds_busy=True)
        if offset != received:
            raise OffsetMismatch(received)
        if received + length > row["size"]:
            raise UploadError("Abschnitt überschreitet die angekündigte Größe")
        fd = _open_part(part_path(upload_id), os.O_WRONLY)
        try:
            done = 0
            try:
                while done < length:
                    try:
                        piece = stream.read(min(READ_BLOCK, length - done))
                    except (TimeoutError, ConnectionError):  # Client verstummt oder weg: kein Serverfehler (nur das Lesen, nie das Schreiben)
                        piece = b""
                    if not piece:
                        raise UploadError("Unvollständiger Abschnitt")
                    view = memoryview(piece)
                    while view:
                        written = os.pwrite(fd, view, offset + done)
                        done += written
                        view = view[written:]
                os.fsync(fd)
            except BaseException:
                os.ftruncate(fd, received)  # nie ein halber Abschnitt als bestätigter Stand
                raise
        finally:
            os.close(fd)
        now = _now(now)
        started = storage.begin(c)
        try:
            cur = c.execute("UPDATE upload_sessions SET received=?,updated_at=?,expires_at=? WHERE id=? AND state='open' AND received=?",
                            (received + length, now, now + storage.get(c, "upload_ttl"), upload_id, received))
            if cur.rowcount != 1:
                raise BadState("Upload wurde parallel verändert")
            storage.shrink(c, "upload_sessions", upload_id, length)
        except BaseException:
            if started:
                c.rollback()
            raise
        _commit(c, started)
        return received + length
    finally:
        with _BUSY_LOCK:
            _BUSY.discard(upload_id)


def _file_sha256(path):
    digest, size = hashlib.sha256(), 0
    fd = _open_part(path, os.O_RDONLY)
    with os.fdopen(fd, "rb") as handle:
        while True:
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
            size += len(block)
    return size, digest.hexdigest()


def _fail(c, upload_id, owner_name, message, now):
    started = storage.begin(c)
    c.execute("UPDATE upload_sessions SET state='failed',reserved_bytes=0,error=?,updated_at=? WHERE id=?", (message, now, upload_id))
    _commit(c, started)


def finalize(c, owner_id, upload_id, is_admin=False, now=None):
    """open→verifying→complete. Größe und SHA-256 müssen exakt passen, sonst failed (nie Erfolg). Gibt den Pfad der .part-Datei zurück."""
    row = _row(c, upload_id)
    _authorize(row, owner_id, is_admin)
    now = _now(now)
    if row["state"] == "complete":
        return str(part_path(upload_id))
    if row["state"] != "open":
        raise BadState("Upload kann nicht abgeschlossen werden")
    started = storage.begin(c)
    cur = c.execute("UPDATE upload_sessions SET state='verifying',updated_at=? WHERE id=? AND state='open' AND received=size", (now, upload_id))
    _commit(c, started)
    if cur.rowcount != 1:
        raise BadState("Upload ist noch nicht vollständig")
    try:
        size, digest = _file_sha256(part_path(upload_id))  # außerhalb jeder Transaktion
    except (OSError, UploadError):
        _fail(c, upload_id, row["owner_name"], "Datei nicht lesbar", now)
        raise UploadError("Die hochgeladene Datei ist nicht lesbar.", 422, "unreadable")
    if size != row["size"] or digest != row["sha256"]:
        _fail(c, upload_id, row["owner_name"], "Größe oder Prüfsumme weicht ab", now)
        _unlink(part_path(upload_id))
        raise UploadError("Prüfsumme oder Größe stimmt nicht überein; die Datei wurde verworfen.", 422, "checksum")
    started = storage.begin(c)
    cur = c.execute("UPDATE upload_sessions SET state='complete',updated_at=? WHERE id=? AND state='verifying'", (now, upload_id))
    _commit(c, started)
    if cur.rowcount != 1:
        raise BadState("Upload ist inzwischen abgelaufen oder abgebrochen")  # nie expired/aborted -> complete
    return str(part_path(upload_id))


def consume(c, id, target_path, now=None):
    """complete→consumed: atomares os.rename auf gleichem Dateisystem, nie ein vorhandenes Ziel überschreiben. Idempotent bei Wiederholung."""
    row = _row(c, id)
    target = Path(target_path)
    if row["state"] == "consumed":
        if os.path.lexists(target):
            return None
        raise BadState("Upload wurde bereits übernommen")
    if row["state"] != "complete":
        raise BadState("Upload ist nicht abgeschlossen")
    if os.path.lexists(target):
        raise FileExistsError("Ziel existiert bereits")
    started = storage.begin(c)  # erst die Zeile atomar beanspruchen (nur aus complete), dann die Datei verschieben
    cur = c.execute("UPDATE upload_sessions SET state='consumed',reserved_bytes=0,updated_at=? WHERE id=? AND state='complete'", (_now(now), id))
    _commit(c, started)
    if cur.rowcount != 1:
        raise BadState("Upload ist nicht abgeschlossen")
    try:
        os.rename(str(part_path(id)), str(target))
    except OSError:
        started = storage.begin(c)
        c.execute("UPDATE upload_sessions SET state='complete',updated_at=? WHERE id=? AND state='consumed'", (_now(now), id))
        _commit(c, started)
        raise
    return None


def abort(c, owner_id, upload_id, is_admin=False, now=None):
    row = _row(c, upload_id)
    _authorize(row, owner_id, is_admin)
    if row["state"] in ("aborted", "expired", "failed"):
        return
    if row["state"] == "consumed":
        raise BadState("Upload wurde bereits übernommen")
    started = storage.begin(c)
    c.execute("UPDATE upload_sessions SET state='aborted',reserved_bytes=0,updated_at=? WHERE id=?", (_now(now), upload_id))
    storage.log_deletion(c, row["owner_name"] or "user", "upload_sessions", upload_id, 1, row["received"], "abort", now=now)
    _commit(c, started)
    _unlink(part_path(upload_id))


def cleanup(c, now=None):
    """Abgelaufene offene/abgeschlossene Sitzungen → expired + Datei weg; verwaiste .part ohne Zeile nach 24 h. verifying/aktive nie. Gibt Anzahl zurück."""
    now, count = _now(now), 0
    rows = c.execute("SELECT id,received,owner_name FROM upload_sessions WHERE state IN ('open','complete') AND expires_at<=?", (now,)).fetchall()
    for row in rows:
        started = storage.begin(c)
        cur = c.execute("UPDATE upload_sessions SET state='expired',reserved_bytes=0,updated_at=? WHERE id=? AND state IN ('open','complete') AND expires_at<=?",
                        (now, row["id"], now))
        if cur.rowcount:
            storage.log_deletion(c, "system", "upload_sessions", row["id"], 1, row["received"], "expired", now=now)
        _commit(c, started)
        if cur.rowcount:
            _unlink(part_path(row["id"]))
            count += 1
    directory = session_dir()
    if directory.is_dir():
        for entry in os.scandir(directory):
            match = re.fullmatch(r"([0-9a-f]{32})\.part", entry.name)
            if not match or entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                continue
            row = c.execute("SELECT state,owner_name FROM upload_sessions WHERE id=?", (match.group(1),)).fetchone()
            state = row["state"] if row else None
            # "expired" setzt auch storage.reconcile (läuft vor diesem Schritt): die Datei sofort löschen (C17-051).
            if state in ("open", "verifying", "complete") or (state != "expired" and now - entry.stat(follow_symlinks=False).st_mtime < ORPHAN_AGE):
                continue
            size = entry.stat(follow_symlinks=False).st_size
            _unlink(entry.path)
            started = storage.begin(c)
            category, reason = ("upload_sessions", "expired") if state == "expired" else ("leftover", "orphan")
            storage.log_deletion(c, "system", category, match.group(1), 1, size, reason, now=now)
            _commit(c, started)
            count += 1
    return count


def begin_inline(c, owner_id, owner_name, filename, size, now=None, fs=None):
    """Reservierung für den Ein-Anfrage-Upload (Kompatibilität): Zeile ohne Sitzungsdatei, gleiche Größen-/Platzprüfung wie create."""
    name, now = clean_name(filename), _now(now)
    started = storage.begin(c)
    upload_id = uuid.uuid4().hex
    try:
        settings = storage.get_all(c)
        if not isinstance(size, int) or size < 1:
            raise storage.StorageError("Dateigröße ungültig", 400, "size")
        if size > settings["file_max"]:
            raise storage.TooLarge(f"Die Datei ist größer als {settings['file_max'] // storage.MIB} MB.")
        c.execute("INSERT INTO upload_sessions(id,owner_id,owner_name,purpose,filename,size,sha256,received,reserved_bytes,state,created_at,updated_at,expires_at) "
                  "VALUES(?,?,?,'transfer',?,?,'',0,0,'open',?,?,?)", (upload_id, owner_id, str(owner_name)[:80], name, size, now, now, now + settings["upload_ttl"]))
        storage.reserve(c, "upload_sessions", upload_id, size, path=DATA if DATA.exists() else ".", fs=fs, commit=False)
    except BaseException:
        if started:
            c.rollback()
        raise
    _commit(c, started)
    return upload_id


def end_inline(c, upload_id, ok, now=None):
    started = storage.begin(c)
    c.execute("UPDATE upload_sessions SET state=?,reserved_bytes=0,received=CASE WHEN ? THEN size ELSE received END,updated_at=? WHERE id=? AND state='open'",
              ("consumed" if ok else "failed", 1 if ok else 0, _now(now), upload_id))
    _commit(c, started)
