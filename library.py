"""Materialbibliothek 0.17.0 (Architekturvertrag 8.1/8.2): Materialien mit Versionen, Quoten, Suche, Integritätsprüfung.

Importiert nur storage und die Standardbibliothek (kein app, kein uploads, kein transfers). Abhängigkeiten kommen über configure():
  consume(c, upload_id, target_path) -> None   (uploads.consume: atomares rename, markiert den Upload als consumed)
  status(c, owner_id, upload_id, is_admin) -> dict   (uploads.status; erwartet Schlüssel state, purpose, filename, size, sha256)
  in_use(item_id, version) -> bool   (True, solange eine laufende Verteilung die Version referenziert)
Benutzer sind Mappings mit id, username und role ('administrator' sieht und verwaltet alles, 'lehrkraft' nur eigene Materialien).

Fehlermodell: Fremdes und Nicht-Vorhandenes liefert dieselbe NotFound (LookupError, kein Existenzhinweis); PermissionError nur
für fehlende Anmeldung/Administratorpflicht. Quote: storage.QuotaExceeded (507, code 'quota'). Integrität: IntegrityError (422).

Datenmodell (DDL hier, additiv, idempotent): library_items und library_versions wie Vertrag 8.2; ZUSÄTZLICH library_items.category
(TEXT NOT NULL DEFAULT '') für Kategorien, per ALTER TABLE ergänzt, falls eine ältere Tabelle sie nicht hat.
Ablauf Datei vor Zeile: erst rename (uploads.consume) nach DATA/library/<item_id>/<version>-<sicherer Name>, dann Zeile in BEGIN IMMEDIATE;
verwaiste Dateien räumt storage/Abgleich. Gelöscht wird weich (deleted_at), danach die Datei, mit deletion_log (ohne Namen).
Keine automatische Löschung: delete_after bleibt NULL.

Bewusst NICHT umgesetzt (Begründung): Deduplizierung über SHA-256. Gleiche Inhalte mehrerer Lehrkräfte würden Eigentum, Quote,
Löschen und Berechtigungen koppeln (Löschen bei Fremdreferenz, Quotenzuordnung, Seitenkanal "Datei existiert bereits"); der Platzgewinn
bei 20 GiB Gesamtgrenze rechtfertigt das nicht. Jede Version besitzt genau eine eigene Datei.

Vorbereitung Freigabe an Fachkollegen (nur Konzept, nicht implementiert): eine Tabelle library_shares(item_id, user_id, mode 'read',
created_at, created_by, PK(item_id,user_id)); _item() würde dann zusätzlich Lesezugriff (nie Schreiben/Löschen) über diese Tabelle
erlauben. Alle Zugriffe laufen schon heute durch _item(), sodass nur diese eine Stelle zu erweitern wäre."""
import hashlib, os, re, sqlite3, threading, unicodedata, uuid
from pathlib import Path

import storage

NAME_MAX = 120
TITLE_MAX, DESC_MAX, CAT_MAX = 120, 2000, 40
HASH_BLOCK = 1024 * 1024
HEX64 = re.compile(r"[0-9a-f]{64}")

DDL = (
    "CREATE TABLE IF NOT EXISTS library_items(id TEXT PRIMARY KEY,owner_id INTEGER,owner_name TEXT NOT NULL DEFAULT '',"
    "title TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',category TEXT NOT NULL DEFAULT '',current_version INTEGER NOT NULL DEFAULT 1,"
    "created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,deleted_at INTEGER,delete_after INTEGER)",
    "CREATE TABLE IF NOT EXISTS library_versions(id INTEGER PRIMARY KEY,item_id TEXT NOT NULL REFERENCES library_items(id) ON DELETE RESTRICT,"
    "version INTEGER NOT NULL,filename TEXT NOT NULL,size INTEGER NOT NULL CHECK(size>0),sha256 TEXT NOT NULL,path TEXT NOT NULL UNIQUE,"
    "created_at INTEGER NOT NULL,created_by TEXT NOT NULL DEFAULT '',upload_session_id TEXT REFERENCES upload_sessions(id) ON DELETE SET NULL,"
    "deleted_at INTEGER,UNIQUE(item_id,version))",
    "CREATE INDEX IF NOT EXISTS library_items_owner ON library_items(owner_id,deleted_at)",
    "CREATE INDEX IF NOT EXISTS library_versions_item ON library_versions(item_id,deleted_at)",
)

_cfg = {"data": None, "consume": None, "status": None, "in_use": None}
_lock = threading.Lock()  # serialisiert Versionsvergabe innerhalb des Prozesses; UNIQUE(item_id,version) sichert prozessübergreifend


class NotFound(LookupError):
    """Nicht vorhanden oder nicht berechtigt (nicht unterscheidbar); app.py: 404."""


class InUse(storage.StorageError):
    status, code = 409, "in_use"


class IntegrityError(storage.StorageError):
    status, code = 422, "integrity"


class UnsafePath(storage.StorageError):
    status, code = 403, "path"


class Conflict(storage.StorageError):
    status, code = 409, "conflict"


class Invalid(ValueError):
    pass


def configure(data_dir=None, consume=None, status=None, in_use=None):
    """data_dir: Datenverzeichnis (Bibliothek unter <data_dir>/library). Nur übergebene Werte werden gesetzt."""
    if data_dir is not None:
        _cfg["data"] = Path(data_dir)
    for key, value in (("consume", consume), ("status", status), ("in_use", in_use)):
        if value is not None:
            _cfg[key] = value


def root():
    if _cfg["data"] is None:
        raise RuntimeError("library.configure(data_dir=...) fehlt")
    return _cfg["data"] / "library"


def migrate(c):
    """Idempotent, additiv. Ergänzt category in einer älteren Tabelle."""
    for statement in DDL:
        c.execute(statement)
    columns = {r[1] for r in c.execute("PRAGMA table_info(library_items)")}
    if "category" not in columns:
        c.execute("ALTER TABLE library_items ADD COLUMN category TEXT NOT NULL DEFAULT ''")
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    c.execute("INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES('0.17.0-library',?)", (str(storage.now_s()),))


# ---- Bereinigung ----

def safe_name(value):
    """Dateiname wie app.safe_filename, aber bereinigend: NFC, letzte Komponente, keine Steuerzeichen/Trenner, Länge ≤120 mit Endung."""
    text = unicodedata.normalize("NFC", str(value or ""))
    text = re.split(r"[\\/]", text)[-1]
    text = "".join("_" if unicodedata.category(ch)[0] == "C" or ch in '<>:"|?*' else ch for ch in text).strip(" .")
    if not text or text in (".", ".."):
        text = "datei"
    if len(text) > NAME_MAX:
        stem, dot, ext = text.rpartition(".")
        if dot and 0 < len(ext) <= 16:
            text = stem[:NAME_MAX - len(ext) - 1].rstrip(" .") + "." + ext
        else:
            text = text[:NAME_MAX]
    return text


def _text(value, limit, label, required=False):
    text = unicodedata.normalize("NFC", str(value or "")).strip()
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    if required and not text:
        raise Invalid(f"{label} fehlt")
    if len(text) > limit:
        raise Invalid(f"{label} ist zu lang (höchstens {limit} Zeichen)")
    return text


# ---- Berechtigung ----

def _is_admin(user):
    return user.get("role") == "administrator"


def _uid(user):
    if not user or user.get("id") is None:
        raise PermissionError("Anmeldung erforderlich")
    return user["id"]


def _item(c, user, item_id):
    """Einzige Zugriffsstelle: eigene oder (Admin) beliebige, nicht gelöschte Materialien; sonst NotFound ohne Unterschied."""
    uid = _uid(user)
    row = c.execute("SELECT id,owner_id,owner_name,title,description,category,current_version,created_at,updated_at FROM library_items "
                    "WHERE id=? AND deleted_at IS NULL", (str(item_id),)).fetchone()
    if row is None or (not _is_admin(user) and row[1] != uid):
        raise NotFound("Material nicht gefunden")
    return row


def _item_dict(row):
    keys = ("id", "owner_id", "owner_name", "title", "description", "category", "current_version", "created_at", "updated_at")
    return dict(zip(keys, tuple(row)))


def _version(c, item_id, version):
    row = c.execute("SELECT version,filename,size,sha256,path,created_at,created_by FROM library_versions "
                    "WHERE item_id=? AND version=? AND deleted_at IS NULL", (item_id, int(version))).fetchone()
    if row is None:
        raise NotFound("Version nicht gefunden")
    return row


def _version_dict(row):
    return dict(zip(("version", "filename", "size", "sha256", "path", "created_at", "created_by"), tuple(row)))


# ---- Pfade ----

def _resolve(rel):
    """Absoluter Pfad einer gespeicherten Datei; muss unter DATA/library liegen, keine Symlinks in Komponenten oder Datei."""
    base = root()
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or ".." in Path(rel).parts:
        raise UnsafePath("Ungültiger Dateipfad")
    path = base / rel
    current = base
    for part in Path(rel).parts:
        current = current / part
        try:
            if current.is_symlink():
                raise UnsafePath("Ungültiger Dateipfad")
        except OSError:
            raise UnsafePath("Ungültiger Dateipfad")
    try:
        resolved = path.resolve(strict=False)
        if base.resolve() not in resolved.parents:
            raise UnsafePath("Ungültiger Dateipfad")
    except (OSError, RuntimeError):
        raise UnsafePath("Ungültiger Dateipfad")
    return path


def _hash(path):
    digest, size = hashlib.sha256(), 0
    fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        with os.fdopen(fd, "rb") as handle:
            for block in iter(lambda: handle.read(HASH_BLOCK), b""):
                digest.update(block)
                size += len(block)
    except BaseException:
        raise
    return size, digest.hexdigest()


def _remove_file(path):
    try:
        os.unlink(str(path))
    except FileNotFoundError:
        pass
    except OSError:
        return False
    try:
        os.rmdir(str(Path(path).parent))  # nur wenn leer
    except OSError:
        pass
    return True


# ---- Speicher ----

def committed(c, owner_id=None):
    """(gesamt, Konto) Bytes nicht gelöschter Versionen; passt zu storage.check_quota(committed=...)."""
    base = "SELECT COALESCE(SUM(v.size),0) FROM library_versions v JOIN library_items i ON i.id=v.item_id WHERE v.deleted_at IS NULL AND i.deleted_at IS NULL"
    total = c.execute(base).fetchone()[0]
    own = c.execute(base + " AND i.owner_id IS ?", (owner_id,)).fetchone()[0]
    return total, own


def usage(c, user):
    """Lehrkraft: eigener Verbrauch und Grenzen. Administrator zusätzlich je Besitzer."""
    uid = _uid(user)
    settings = storage.get_all(c)
    total, own = committed(c, uid)
    out = {"used_total": total, "used_own": own, "limit_total": settings["library_total"], "limit_owner": settings["library_per_owner"]}
    if _is_admin(user):
        out["owners"] = [{"owner_id": r[0], "owner_name": r[1], "bytes": r[2], "items": r[3]} for r in c.execute(
            "SELECT i.owner_id,MAX(i.owner_name),COALESCE(SUM(v.size),0),COUNT(DISTINCT i.id) FROM library_items i "
            "JOIN library_versions v ON v.item_id=i.id AND v.deleted_at IS NULL WHERE i.deleted_at IS NULL GROUP BY i.owner_id ORDER BY 3 DESC")]
    return out


# ---- Anlegen ----

def _upload(c, user, upload_id):
    if not _cfg["status"] or not _cfg["consume"]:
        raise RuntimeError("library.configure(consume=..., status=...) fehlt")
    try:
        info = _cfg["status"](c, _uid(user), upload_id, _is_admin(user))
    except LookupError:
        raise NotFound("Upload nicht gefunden")
    if info.get("purpose", "library") != "library" or info.get("state") != "complete":
        raise Conflict("Der Upload ist nicht abgeschlossen oder nicht für die Bibliothek bestimmt.")
    if not isinstance(info.get("size"), int) or info["size"] < 1:
        raise Invalid("Upload ungültig")
    return info


def _preflight(c, user, owner_id, info):
    """Quote vorab (507 'quota') unter Schreibsperre; der Upload selbst zählt bereits als offener Bibliotheks-Upload."""
    started = storage.begin(c)
    try:
        storage.check_quota(c, 0, owner_id, committed(c, owner_id))
    finally:
        if started:
            c.rollback()


def _take(c, user, owner_id, info, upload_id, item_id, version):
    """Datei übernehmen (rename), Größe und SHA-256 erneut prüfen. Rückgabe: (relativer Pfad, Name, Größe, Hash)."""
    name = safe_name(info.get("filename"))
    rel = f"{item_id}/{version}-{name}"
    target = root() / item_id / f"{version}-{name}"
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
    _resolve(rel)
    try:
        _cfg["consume"](c, upload_id, target)
    except BaseException:
        _remove_file(target)
        raise
    try:
        size, digest = _hash(target)
    except OSError:
        _remove_file(target)
        raise IntegrityError("Die übernommene Datei ist nicht lesbar.")
    declared = str(info.get("sha256") or "").lower()
    if size != info["size"] or (declared and HEX64.fullmatch(declared) and declared != digest):
        _remove_file(target)
        raise IntegrityError("Die Datei stimmt nicht mit dem Upload überein (Größe oder Prüfsumme).")
    return rel, name, size, digest


def create_item(c, user, title, description, category, upload_id, now=None):
    """Neues Material mit Version 1 aus einem abgeschlossenen Bibliotheks-Upload. Gibt das Material (dict) zurück."""
    owner_id = _uid(user)
    title = _text(title, TITLE_MAX, "Titel", True)
    description, category = _text(description, DESC_MAX, "Beschreibung"), _text(category, CAT_MAX, "Kategorie")
    info = _upload(c, user, upload_id)
    _preflight(c, user, owner_id, info)
    item_id, now = uuid.uuid4().hex, now if now is not None else storage.now_s()
    rel, name, size, digest = _take(c, user, owner_id, info, upload_id, item_id, 1)
    started = storage.begin(c)
    try:
        storage.check_quota(c, size, owner_id, committed(c, owner_id))
        c.execute("INSERT INTO library_items(id,owner_id,owner_name,title,description,category,current_version,created_at,updated_at) VALUES(?,?,?,?,?,?,1,?,?)",
                  (item_id, owner_id, str(user.get("username", ""))[:80], title, description, category, now, now))
        c.execute("INSERT INTO library_versions(item_id,version,filename,size,sha256,path,created_at,created_by,upload_session_id) VALUES(?,?,?,?,?,?,?,?,?)",
                  (item_id, 1, name, size, digest, rel, now, str(user.get("username", ""))[:80], str(upload_id)))
        if started:
            c.commit()
    except BaseException:
        if started:
            c.rollback()
        _remove_file(root() / rel)
        raise
    return get_item(c, user, item_id)


def add_version(c, user, item_id, upload_id, now=None):
    """Neue Version eines eigenen (Admin: beliebigen) Materials; ältere Versionen bleiben abrufbar."""
    row = _item(c, user, item_id)
    owner_id = row[1]
    info = _upload(c, user, upload_id)
    _preflight(c, user, owner_id, info)
    now = now if now is not None else storage.now_s()
    with _lock:
        version = c.execute("SELECT COALESCE(MAX(version),0)+1 FROM library_versions WHERE item_id=?", (row[0],)).fetchone()[0]
        rel, name, size, digest = _take(c, user, owner_id, info, upload_id, row[0], version)
        started = storage.begin(c)
        try:
            storage.check_quota(c, size, owner_id, committed(c, owner_id))
            if c.execute("SELECT 1 FROM library_items WHERE id=? AND deleted_at IS NULL", (row[0],)).fetchone() is None:
                raise NotFound("Material nicht gefunden")
            c.execute("INSERT INTO library_versions(item_id,version,filename,size,sha256,path,created_at,created_by,upload_session_id) VALUES(?,?,?,?,?,?,?,?,?)",
                      (row[0], version, name, size, digest, rel, now, str(user.get("username", ""))[:80], str(upload_id)))
            c.execute("UPDATE library_items SET current_version=?,updated_at=? WHERE id=?", (version, now, row[0]))
            if started:
                c.commit()
        except sqlite3.IntegrityError:
            if started:
                c.rollback()
            _remove_file(root() / rel)
            raise Conflict("Die Version wurde gleichzeitig angelegt; bitte erneut versuchen.")
        except BaseException:
            if started:
                c.rollback()
            _remove_file(root() / rel)
            raise
    return get_item(c, user, item_id)


def update_item(c, user, item_id, title=None, description=None, category=None, now=None):
    row = _item(c, user, item_id)
    values = {"title": _text(title, TITLE_MAX, "Titel", True) if title is not None else row[3],
              "description": _text(description, DESC_MAX, "Beschreibung") if description is not None else row[4],
              "category": _text(category, CAT_MAX, "Kategorie") if category is not None else row[5]}
    started = storage.begin(c)
    c.execute("UPDATE library_items SET title=?,description=?,category=?,updated_at=? WHERE id=?",
              (values["title"], values["description"], values["category"], now if now is not None else storage.now_s(), row[0]))
    if started:
        c.commit()
    return get_item(c, user, item_id)


# ---- Lesen und Suche ----

def get_item(c, user, item_id):
    row = _item(c, user, item_id)
    out = _item_dict(row)
    out["versions"] = [{k: v for k, v in _version_dict(r).items() if k != "path"} for r in c.execute(
        "SELECT version,filename,size,sha256,path,created_at,created_by FROM library_versions WHERE item_id=? AND deleted_at IS NULL ORDER BY version DESC", (row[0],))]
    return out


def _like(text):
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def list_items(c, user, q="", category="", owner_id=None, limit=50, offset=0):
    """Suche (Titel, Beschreibung, Dateiname; Groß-/Kleinschreibung nur ASCII, NFC), Kategorie, Besitzer (nur Administrator).
    Rückgabe {total, items}; items ohne Pfade, mit Größe der aktuellen Version."""
    uid = _uid(user)
    where, args = ["i.deleted_at IS NULL"], []
    if _is_admin(user):
        if owner_id is not None:
            where.append("i.owner_id IS ?")
            args.append(int(owner_id))
    else:
        if owner_id is not None and int(owner_id) != uid:
            raise PermissionError("Administratorrechte erforderlich")
        where.append("i.owner_id=?")
        args.append(uid)
    q = unicodedata.normalize("NFC", str(q or "")).strip()[:100]
    if q:
        pattern = _like(q)
        where.append("(i.title LIKE ? ESCAPE '\\' OR i.description LIKE ? ESCAPE '\\' OR EXISTS(SELECT 1 FROM library_versions v WHERE v.item_id=i.id "
                     "AND v.deleted_at IS NULL AND v.filename LIKE ? ESCAPE '\\'))")
        args += [pattern] * 3
    category = unicodedata.normalize("NFC", str(category or "")).strip()
    if category:
        where.append("i.category=?")
        args.append(category)
    clause = " AND ".join(where)
    limit, offset = max(1, min(int(limit), 200)), max(0, int(offset))
    total = c.execute(f"SELECT COUNT(*) FROM library_items i WHERE {clause}", args).fetchone()[0]
    rows = c.execute(f"SELECT i.id,i.owner_id,i.owner_name,i.title,i.description,i.category,i.current_version,i.created_at,i.updated_at,"
                     f"COALESCE((SELECT v.size FROM library_versions v WHERE v.item_id=i.id AND v.version=i.current_version AND v.deleted_at IS NULL),0) "
                     f"FROM library_items i WHERE {clause} ORDER BY i.updated_at DESC,i.id LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    items = []
    for r in rows:
        d = _item_dict(r[:9])
        d["size"] = r[9]
        items.append(d)
    return {"total": total, "items": items}


def categories(c, user):
    uid = _uid(user)
    sql, args = "SELECT category,COUNT(*) FROM library_items WHERE deleted_at IS NULL AND category<>''", []
    if not _is_admin(user):
        sql, args = sql + " AND owner_id=?", [uid]
    return [{"category": r[0], "count": r[1]} for r in c.execute(sql + " GROUP BY category ORDER BY category", args)]


# ---- Prüfen und Abrufen ----

def _check(rel, size, sha256):
    try:
        path = _resolve(rel)
    except UnsafePath:
        return {"status": "mismatch", "reason": "path"}
    try:
        actual_size, digest = _hash(path)
    except FileNotFoundError:
        return {"status": "fehlt"}
    except OSError:
        return {"status": "mismatch", "reason": "unreadable"}
    ok = actual_size == size and digest == sha256
    return {"status": "ok" if ok else "mismatch", "size": actual_size, "sha256": digest}


def verify(c, user, item_id, version=None):
    """Prüft Größe und SHA-256 einer Version (Standard: aktuelle). Ergebnis {status: ok|mismatch|fehlt, version}."""
    row = _item(c, user, item_id)
    v = _version(c, row[0], row[6] if version is None else version)
    out = _check(v[4], v[2], v[3])
    out["version"] = v[0]
    return out


def open_for_download(c, user, item_id, version=None):
    """(Pfad, Dateiname, Größe, sha256) nach Berechtigungs-, Containment- und Symlinkprüfung; Größe muss zur Datei passen."""
    row = _item(c, user, item_id)
    v = _version(c, row[0], row[6] if version is None else version)
    path = _resolve(v[4])
    try:
        st = os.lstat(str(path))
    except FileNotFoundError:
        raise NotFound("Datei fehlt")
    if not os.path.isfile(str(path)) or st.st_size != v[2]:
        raise IntegrityError("Die Datei stimmt nicht mit der Bibliothek überein.")
    return path, v[1], v[2], v[3]


def source_for_distribution(c, user, item_id, version=None):
    """Quelle für transfer_job_items (source_kind 'library'); gleiche Berechtigung wie Download."""
    path, name, size, digest = open_for_download(c, user, item_id, version)
    row = _item(c, user, item_id)
    number = row[6] if version is None else int(version)
    return {"source_kind": "library", "source_ref": f"{row[0]}:{number}", "file_name": name, "size": size, "sha256": digest, "path": path}


# ---- Löschen ----

def _delete(c, user, row, versions, in_use, now):
    """versions: Liste (version, path, size). Weich löschen, danach Dateien; Verteilung in Arbeit → InUse (409)."""
    check = in_use or _cfg["in_use"]
    if check:
        for version, _, _ in versions:
            if check(row[0], version):
                raise InUse("Das Material wird gerade verteilt und kann jetzt nicht gelöscht werden.")
    now = now if now is not None else storage.now_s()
    started = storage.begin(c)
    try:
        for version, _, _ in versions:
            c.execute("UPDATE library_versions SET deleted_at=? WHERE item_id=? AND version=? AND deleted_at IS NULL", (now, row[0], version))
        left = c.execute("SELECT MAX(version) FROM library_versions WHERE item_id=? AND deleted_at IS NULL", (row[0],)).fetchone()[0]
        if left is None:
            c.execute("UPDATE library_items SET deleted_at=?,updated_at=? WHERE id=?", (now, now, row[0]))
        else:
            c.execute("UPDATE library_items SET current_version=?,updated_at=? WHERE id=?", (left, now, row[0]))
        reason = "admin" if _is_admin(user) and row[1] != user.get("id") else "user"
        storage.log_deletion(c, user.get("username", ""), "library", f"{row[0]}:{','.join(str(v[0]) for v in versions)}"[:80],
                             len(versions), sum(v[2] for v in versions), reason, now=now)
        if started:
            c.commit()
    except BaseException:
        if started:
            c.rollback()
        raise
    for _, rel, _ in versions:
        try:
            _remove_file(_resolve(rel))
        except UnsafePath:
            pass  # verwaiste/unsichere Datei wird nie über einen fremden Pfad gelöscht; Abgleich meldet sie
    return {"deleted": len(versions), "bytes": sum(v[2] for v in versions)}


def delete_version(c, user, item_id, version, in_use=None, now=None):
    row = _item(c, user, item_id)
    v = _version(c, row[0], version)
    return _delete(c, user, row, [(v[0], v[4], v[2])], in_use, now)


def delete_item(c, user, item_id, in_use=None, now=None):
    row = _item(c, user, item_id)
    versions = [(r[0], r[1], r[2]) for r in c.execute(
        "SELECT version,path,size FROM library_versions WHERE item_id=? AND deleted_at IS NULL ORDER BY version", (row[0],))]
    return _delete(c, user, row, versions, in_use, now)
