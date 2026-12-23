"""Zentrale Agent-Updates: Pakete, Aufträge, gestaffelte Verteilung (docs/AGENT_UPDATE.md, docs/UPDATE_SECURITY.md).

Der Server verteilt nur Pakete, deren Signatur er selbst geprüft hat und die ein Administrator freigegeben hat.
Die Prüfung ist dieselbe Datei wie auf dem Client (client/schullinux-updater); der Server führt sie nie aus.
Der Zustand liegt vollständig in SQLite: Ein Neustart des Servers setzt Verteilungen nahtlos fort.
"""
import importlib.machinery, importlib.util, json, logging, os, re, secrets, threading, time
from pathlib import Path

LOG = logging.getLogger("schullinux.update")
APP = Path(__file__).resolve().parent
PACKAGES = Path(os.getenv("SCHULLINUX_AGENT_PACKAGES", str(APP / "agent-packages")))
TRUST_DIRS = [APP / "deployment" / "trust", Path("/etc/schullinux/update-trust")]
FILES = ("manifest.json", "manifest.sig", "package.tar.gz")
VERSION = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
ACTIVE = ("downloading", "verifying", "backing_up", "installing", "restarting", "checking", "rollback")
QUEUED = ("scheduled", "waiting")
FINISHED = ("success", "failed", "restored", "cancelled")
REPORTABLE = ("downloading", "verifying", "backing_up", "installing", "restarting", "checking", "success", "failed", "rollback", "restored")
ORDER = {s: i for i, s in enumerate(("downloading", "verifying", "backing_up", "installing", "restarting", "checking", "success"))}
DEFAULT_PARALLEL, MAX_PARALLEL, GLOBAL_PARALLEL = 4, 8, 8
DELIVER_ACK, RUN_TIMEOUT, DEFAULT_EXPIRY, MAX_ATTEMPTS = 180, 1200, 7 * 86400, 3
STOP_FAILURES = 3  # so viele Fehlschläge in einer Verteilung (oder mehr als die Hälfte der Abgeschlossenen) halten sie an
CODE = re.compile(r"[a-z][a-z0-9-]{0,39}")
LOCK = threading.Lock()


def load_updater():
    """Die Prüflogik des Clients (eine Datei, kein zweiter Code)."""
    path = APP / "client" / "schullinux-updater"
    loader = importlib.machinery.SourceFileLoader("schullinux_updater_server", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def vtuple(value):
    match = VERSION.fullmatch(value) if isinstance(value, str) else None
    return tuple(int(x) for x in match.groups()) if match else (0, 0, 0)


def migrate(c):
    c.execute("CREATE TABLE IF NOT EXISTS agent_packages(version TEXT PRIMARY KEY,key_id TEXT NOT NULL,manifest_sha256 TEXT NOT NULL,"
              "released TEXT NOT NULL DEFAULT '',min_server TEXT NOT NULL,max_server TEXT NOT NULL,min_agent TEXT NOT NULL,"
              "files TEXT NOT NULL DEFAULT '[]',imported_at INTEGER NOT NULL,approved_by TEXT,approved_at INTEGER,status TEXT NOT NULL DEFAULT 'verified')")
    c.execute("CREATE TABLE IF NOT EXISTS agent_revoked_keys(key_id TEXT PRIMARY KEY,revoked_at INTEGER NOT NULL,by_version TEXT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS agent_update_runs(id TEXT PRIMARY KEY,kind TEXT NOT NULL,version TEXT NOT NULL,created_by TEXT NOT NULL,"
              "created_at INTEGER NOT NULL,state TEXT NOT NULL,pilot INTEGER NOT NULL DEFAULT 0,max_parallel INTEGER NOT NULL DEFAULT 4,"
              "note TEXT NOT NULL DEFAULT '')")
    c.execute("CREATE TABLE IF NOT EXISTS agent_update_jobs(id TEXT PRIMARY KEY,run_id TEXT NOT NULL,device_id INTEGER NOT NULL,kind TEXT NOT NULL,"
              "target_version TEXT NOT NULL,state TEXT NOT NULL,created_by TEXT NOT NULL,created_at INTEGER NOT NULL,not_before INTEGER NOT NULL,"
              "expires_at INTEGER NOT NULL,dispatched_at INTEGER,delivered_at INTEGER,updated_at INTEGER NOT NULL,finished_at INTEGER,"
              "from_version TEXT NOT NULL DEFAULT '',attempts INTEGER NOT NULL DEFAULT 0,error_code TEXT NOT NULL DEFAULT '',"
              "error TEXT NOT NULL DEFAULT '',blocked TEXT NOT NULL DEFAULT '')")
    c.execute("CREATE TABLE IF NOT EXISTS presentations(id TEXT PRIMARY KEY,source_device_id INTEGER NOT NULL,targets TEXT NOT NULL,mode TEXT NOT NULL,"
              "username TEXT NOT NULL,started_at INTEGER NOT NULL,ended_at INTEGER,state TEXT NOT NULL DEFAULT 'starting',result TEXT NOT NULL DEFAULT '{}')")
    c.execute("CREATE INDEX IF NOT EXISTS agent_update_jobs_device ON agent_update_jobs(device_id,state)")
    c.execute("CREATE INDEX IF NOT EXISTS agent_update_jobs_run ON agent_update_jobs(run_id,state)")


# Pakete

def trusted_dirs():
    return [d for d in TRUST_DIRS if d.is_dir()]


def scan(c, server_version, username="system"):
    """Pakete im Ordner prüfen und eintragen. Nicht prüfbare Ordner werden gemeldet und nie verteilt."""
    updater, found, problems = load_updater(), [], []
    try:
        folders = sorted(p for p in PACKAGES.glob("*.*.*") if p.is_dir() and VERSION.fullmatch(p.name))
    except OSError:
        folders = []
    verified = []
    for folder in folders:
        try:
            raw, signature = (folder / "manifest.json").read_bytes(), (folder / "manifest.sig").read_bytes()
            manifest, key = updater.verify_package(raw, signature, trusted_dirs())
            if manifest["version"] != folder.name:
                raise updater.UpdateError("invalid", "Ordnername entspricht nicht der Paketversion")
            import hashlib, tempfile
            with tempfile.TemporaryDirectory() as work:
                updater.read_members(folder / "package.tar.gz", manifest, work)
            digest = hashlib.sha256(raw).hexdigest()
        except (updater.UpdateError, OSError, ValueError, KeyError) as error:
            problems.append({"version": folder.name, "error": str(error)[:200]})
            LOG.warning("Agent-Paket %s nicht übernommen: %s", folder.name, error)
            continue
        verified.append((folder, manifest, key, digest))
    # Widerrufene Schlüssel (revoke_keys eines geprüften Pakets, das mit einem anderen Schlüssel signiert ist) gelten auch für den Server:
    # Pakete mit diesem Schlüssel werden weder eingetragen noch verteilt (die Clients entfernen ihn bei der Installation).
    # Der Widerruf wird dauerhaft gemerkt (C17-031): Er gilt weiter, wenn das widerrufende Paket entfernt wird.
    # Ein bereits widerrufener Schlüssel kann selbst nichts mehr widerrufen.
    revoked = {r["key_id"] for r in c.execute("SELECT key_id FROM agent_revoked_keys")}
    for _, manifest, key, _ in [x for x in verified if x[2] not in revoked]:
        for item in manifest.get("revoke_keys", []):
            if item != key:
                revoked.add(item)
                c.execute("INSERT OR IGNORE INTO agent_revoked_keys VALUES(?,?,?)", (item, int(time.time()), manifest["version"]))
    for item in revoked:  # auch bereits eingetragene Pakete, deren Ordner fehlt
        c.execute("UPDATE agent_packages SET status='revoked' WHERE key_id=? AND status<>'revoked'", (item,))
    for folder, manifest, key, digest in verified:
        if key in revoked:
            problems.append({"version": folder.name, "error": "Der Signaturschlüssel dieses Pakets wurde widerrufen"})
            LOG.warning("Agent-Paket %s: Signaturschlüssel %s widerrufen", folder.name, key)
            continue
        row = c.execute("SELECT manifest_sha256 FROM agent_packages WHERE version=?", (manifest["version"],)).fetchone()
        if row and row["manifest_sha256"] != digest:
            problems.append({"version": folder.name, "error": "Manifest weicht von der bereits freigegebenen Version ab"})
            continue
        if not row:
            c.execute("INSERT INTO agent_packages(version,key_id,manifest_sha256,released,min_server,max_server,min_agent,files,imported_at) "
                      "VALUES(?,?,?,?,?,?,?,?,?)", (manifest["version"], key, digest, manifest.get("released", ""), manifest["min_server"],
                                                    manifest["max_server"], manifest["min_agent"],
                                                    json.dumps([x["path"] for x in manifest["files"]]), int(time.time())))
        found.append(manifest["version"])
    return {"found": found, "problems": problems}


def package_row(c, version):
    return c.execute("SELECT * FROM agent_packages WHERE version=?", (version,)).fetchone()


def approve(c, version, username):
    row = package_row(c, version)
    if not row:
        raise ValueError("Paket unbekannt oder nicht geprüft")
    if row["status"] == "revoked":
        raise ValueError("Der Signaturschlüssel dieses Pakets wurde widerrufen")
    if row["status"] == "approved":
        return False
    c.execute("UPDATE agent_packages SET status='approved',approved_by=?,approved_at=? WHERE version=?", (username, int(time.time()), version))
    return True


def latest_approved(c, server_version):
    best = None
    for row in c.execute("SELECT * FROM agent_packages WHERE status='approved'"):
        if vtuple(row["min_server"]) <= vtuple(server_version) <= vtuple(row["max_server"]) and (best is None or vtuple(row["version"]) > vtuple(best["version"])):
            best = row
    return best


def package_file(c, version, name):
    """Pfad einer Paketdatei, nur für freigegebene, unveränderte Pakete."""
    import hashlib
    row = package_row(c, version)
    if name not in FILES or not row or row["status"] != "approved" or not VERSION.fullmatch(version):
        return None
    folder = PACKAGES / version
    try:
        if hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest() != row["manifest_sha256"]:
            return None
    except OSError:
        return None
    path = folder / name
    return path if path.is_file() and not path.is_symlink() else None


# Aufträge

def new_id():
    return secrets.token_hex(16)


def agent_info(c, device_id):
    row = c.execute("SELECT * FROM agents WHERE device_id=?", (device_id,)).fetchone()
    return row


def create_run(c, username, version, kind, device_ids, *, not_before=None, pilot=False, max_parallel=DEFAULT_PARALLEL, expires=DEFAULT_EXPIRY, now=None):
    """Legt eine Verteilung mit je einem Auftrag je Gerät an. Geräte mit offenem Auftrag werden übersprungen (Rückgabe)."""
    now = int(now if now is not None else time.time())
    if kind not in ("update", "restore"):
        raise ValueError("Art ungültig")
    if kind == "update" and not (package_row(c, version) and package_row(c, version)["status"] == "approved"):
        raise ValueError("Diese Version ist nicht freigegeben")
    max_parallel = min(max(int(max_parallel), 1), MAX_PARALLEL)
    if not_before is not None and not now - 60 <= int(not_before) <= now + 90 * 86400:
        raise ValueError("Zeitpunkt ungültig (höchstens 90 Tage im Voraus)")
    run = new_id()
    skipped, created = [], []
    c.execute("INSERT INTO agent_update_runs(id,kind,version,created_by,created_at,state,pilot,max_parallel) VALUES(?,?,?,?,?,?,?,?)",
              (run, kind, version if kind == "update" else "", username, now, "pilot" if pilot and len(device_ids) > 1 else "running", int(bool(pilot)), max_parallel))
    for device in device_ids:
        busy = c.execute("SELECT 1 FROM agent_update_jobs WHERE device_id=? AND state NOT IN ('success','failed','restored','cancelled')", (device,)).fetchone()
        agent = agent_info(c, device)
        if busy or not agent or agent["status"] != "active":
            skipped.append({"device_id": device, "reason": "Auftrag läuft bereits" if busy else "Gerät hat keinen aktiven Agenten"})
            continue
        if kind == "update" and vtuple(agent["version"]) >= vtuple(version):
            skipped.append({"device_id": device, "reason": "Bereits aktuell"})
            continue
        # Eine Wiederherstellung darf nur als Erfolg enden, wenn der Agent die
        # Version der zuletzt erfolgreich aktualisierten Sicherung erneut meldet.
        # Ohne diesen Server-seitigen Bezug wäre „restored“ lediglich eine
        # Behauptung des Clients und könnte einen falschen Stand als Erfolg zeigen.
        restore_version = ""
        if kind == "restore":
            previous = c.execute("SELECT from_version FROM agent_update_jobs WHERE device_id=? AND kind='update' AND state='success' "
                                 "AND from_version<>'' ORDER BY finished_at DESC,rowid DESC LIMIT 1", (device,)).fetchone()
            restore_version = previous["from_version"] if previous else ""
            if not VERSION.fullmatch(restore_version):
                skipped.append({"device_id": device, "reason": "Keine bestätigte Wiederherstellungsversion vorhanden"})
                continue
        start = int(not_before) if not_before else now
        c.execute("INSERT INTO agent_update_jobs(id,run_id,device_id,kind,target_version,state,created_by,created_at,not_before,expires_at,updated_at,from_version) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                  (new_id(), run, device, kind, version if kind == "update" else restore_version, "scheduled" if start > now else "waiting",
                   username, now, start, start + expires, now, agent["version"]))
        created.append(device)
    if not created:
        c.execute("DELETE FROM agent_update_runs WHERE id=?", (run,))
        return None, created, skipped
    return run, created, skipped


def cancel(c, job_id=None, run_id=None):
    """Nur noch nicht ausgelieferte Aufträge können verworfen werden; ein laufendes Update wird nie abgebrochen."""
    now = int(time.time())
    where, arg = ("id=?", job_id) if job_id else ("run_id=?", run_id)
    n = c.execute(f"UPDATE agent_update_jobs SET state='cancelled',error_code='cancelled',error='Vom Administrator verworfen',finished_at=?,updated_at=? "
                  f"WHERE {where} AND state IN ('scheduled','waiting')", (now, now, arg)).rowcount
    if run_id:
        c.execute("UPDATE agent_update_runs SET state='cancelled' WHERE id=? AND NOT EXISTS (SELECT 1 FROM agent_update_jobs WHERE run_id=? AND state IN "
                  "('downloading','verifying','backing_up','installing','restarting','checking','rollback'))", (run_id, run_id))
    return n


def retry(c, username, device_ids, now=None):
    """Fehlgeschlagene Geräte erneut versuchen: neue Verteilung mit derselben Zielversion."""
    now = int(now if now is not None else time.time())
    rows = [c.execute("SELECT * FROM agent_update_jobs WHERE device_id=? AND kind='update' ORDER BY created_at DESC,rowid DESC LIMIT 1", (d,)).fetchone() for d in device_ids]
    by_version = {}
    for d, row in zip(device_ids, rows):
        if row and row["state"] in ("failed", "restored"):
            by_version.setdefault(row["target_version"], []).append(d)
    results = []
    for version, ids in by_version.items():
        results.append(create_run(c, username, version, "update", ids, now=now))
    return results


def release_run(c, run_id):
    return c.execute("UPDATE agent_update_runs SET state='running' WHERE id=? AND state IN ('pilot_ok','paused','stopped')", (run_id,)).rowcount


# Zustände durch Meldungen des Agenten

def clean_update_report(value):
    if not isinstance(value, dict):
        return None
    job, state, version = value.get("job"), value.get("state"), value.get("version", "")
    error, code = value.get("error", ""), value.get("code", "")
    if not (isinstance(job, str) and re.fullmatch(r"[0-9a-f]{32}", job) and state in REPORTABLE and isinstance(version, str)
            and (version == "" or VERSION.fullmatch(version)) and isinstance(error, str) and len(error) <= 300
            and isinstance(code, str) and (code == "" or CODE.fullmatch(code))):
        return None
    return {"job": job, "state": state, "version": version, "error": error[:200], "code": code}


def apply_report(c, device_id, report, reported_version, now=None):
    """Der Agent meldet den Stand seines Updates. Erfolg gilt nur mit der erwarteten Version in der Meldung selbst."""
    now = int(now if now is not None else time.time())
    row = c.execute("SELECT * FROM agent_update_jobs WHERE id=? AND device_id=?", (report["job"], device_id)).fetchone()
    if not row or row["state"] in FINISHED:
        return
    state = report["state"]
    if row["state"] in QUEUED:
        return  # nie ausgeliefert: eine solche Meldung ist erfunden
    if state == "success":
        if row["kind"] == "update" and reported_version != row["target_version"]:
            return
        c.execute("UPDATE agent_update_jobs SET state='success',finished_at=?,updated_at=?,error='',error_code='' WHERE id=?", (now, now, row["id"]))
        return
    if state == "restored" and row["kind"] == "restore":
        # Wiederherstellungsauftrag: "restored" ist hier das Ziel, kein Rückfall nach einem Fehler (C17-005) - aber nur,
        # wenn der Agent auch die Version der gesicherten Installation meldet.
        if reported_version != row["target_version"]:
            c.execute("UPDATE agent_update_jobs SET state='failed',finished_at=?,updated_at=?,error=?,error_code='version' WHERE id=?",
                      (now, now, "Wiederhergestellte Agentversion entspricht nicht der erwarteten Sicherung", row["id"]))
            return
        c.execute("UPDATE agent_update_jobs SET state='success',finished_at=?,updated_at=?,error='',error_code='' WHERE id=?", (now, now, row["id"]))
        return
    if state in ("failed", "restored"):
        c.execute("UPDATE agent_update_jobs SET state=?,finished_at=?,updated_at=?,error=?,error_code=? WHERE id=?",
                  (state, now, now, report["error"] or "Fehlgeschlagen", report["code"] or "failed", row["id"]))
        return
    if state == "rollback" or row["state"] == "rollback" or ORDER[state] >= ORDER.get(row["state"], 0):
        c.execute("UPDATE agent_update_jobs SET state=?,updated_at=?,error=?,error_code=? WHERE id=?",
                  (state, now, report["error"] if state == "rollback" else row["error"], report["code"] if state == "rollback" else row["error_code"], row["id"]))


def pending_command(c, device_id, server_version, now=None):
    """Der Auftrag, den der Agent jetzt abholen soll (genau einmal je Zustellung)."""
    now = int(now if now is not None else time.time())
    row = c.execute("SELECT * FROM agent_update_jobs WHERE device_id=? AND state='downloading' AND delivered_at IS NULL ORDER BY created_at LIMIT 1", (device_id,)).fetchone()
    if not row:
        return []
    c.execute("UPDATE agent_update_jobs SET delivered_at=?,updated_at=? WHERE id=? AND delivered_at IS NULL", (now, now, row["id"]))
    if row["kind"] == "restore":
        return [{"id": row["id"], "action": "agent-restore"}]
    package = package_row(c, row["target_version"])
    return [{"id": row["id"], "action": "agent-update", "version": row["target_version"], "manifest_sha256": package["manifest_sha256"],
             "server_version": server_version}]


# Planung

def blocked_reason(c, device_id, agent, capabilities, run, server_version, now=None):
    """Warum ein Gerät jetzt nicht aktualisiert wird (leer = frei). Reihenfolge: harte Hindernisse zuerst."""
    if not agent or agent["status"] != "active":
        return "Kein aktiver Agent"
    if not agent["last_seen_at"] or (now if now is not None else time.time()) - agent["last_seen_at"] >= 90:
        return "Gerät offline"
    needed = "agent-restore" if run["kind"] == "restore" else "agent-update"
    if needed not in capabilities:
        return "Agent unterstützt zentrale Updates nicht (einmalige Installation nötig)"
    if run["kind"] == "update":
        package = package_row(c, run["version"])
        if not package or package["status"] != "approved":
            return "Version nicht freigegeben"
        if not vtuple(package["min_server"]) <= vtuple(server_version) <= vtuple(package["max_server"]):
            return "Version passt nicht zum Server"
        if vtuple(agent["version"]) < vtuple(package["min_agent"]):
            return "Agent zu alt für dieses Paket"
    for exam in c.execute("SELECT devices FROM exams WHERE status='running'"):
        if device_id in json.loads(exam["devices"] or "[]"):
            return "Prüfung läuft"
    if c.execute("SELECT 1 FROM live_sessions WHERE device_id=? AND mode='steuern' AND ended_at IS NULL", (device_id,)).fetchone():
        return "Fernsteuerung läuft"
    if c.execute("SELECT 1 FROM agent_jobs WHERE device_id=? AND status IN ('pending','delivered','running') AND action IN ('logout','reboot','shutdown')", (device_id,)).fetchone():
        return "Abmelden, Neustart oder Herunterfahren ist offen"
    if c.execute("SELECT 1 FROM presentations WHERE ended_at IS NULL AND (source_device_id=? OR EXISTS (SELECT 1 FROM json_each(targets) WHERE value=?))", (device_id, device_id)).fetchone():
        return "Präsentation läuft"
    return ""


def tick(c, server_version, now=None):
    """Ein Planungsschritt: Zeitabläufe, Anhalten bei Fehlern, Zuteilung höchstens N gleichzeitig."""
    now = int(now if now is not None else time.time())
    c.execute("UPDATE agent_update_jobs SET state='waiting',updated_at=? WHERE state='scheduled' AND not_before<=?", (now, now))
    c.execute("UPDATE agent_update_jobs SET state='failed',finished_at=?,updated_at=?,error_code='expired',error='Gerät wurde nicht rechtzeitig erreichbar' "
              "WHERE state IN ('scheduled','waiting') AND expires_at<=?", (now, now, now))
    # Zustellung ohne Rückmeldung: erneut anbieten, nach MAX_ATTEMPTS aufgeben. Danach nicht mehr erwartbare Meldungen: Zeitüberschreitung.
    for row in c.execute("SELECT * FROM agent_update_jobs WHERE state='downloading' AND delivered_at IS NOT NULL AND delivered_at<=? AND updated_at=delivered_at", (now - DELIVER_ACK,)).fetchall():
        if row["attempts"] + 1 >= MAX_ATTEMPTS:
            c.execute("UPDATE agent_update_jobs SET state='failed',finished_at=?,updated_at=?,attempts=attempts+1,error_code='no-response',error='Der Agent hat nicht reagiert' WHERE id=?", (now, now, row["id"]))
        else:
            c.execute("UPDATE agent_update_jobs SET state='waiting',delivered_at=NULL,dispatched_at=NULL,attempts=attempts+1,updated_at=? WHERE id=?", (now, row["id"]))
    c.execute("UPDATE agent_update_jobs SET state='failed',finished_at=?,updated_at=?,error_code='timeout',error='Zeitüberschreitung: keine Rückmeldung des Agenten' "
              "WHERE state IN ('downloading','verifying','backing_up','installing','restarting','checking','rollback') AND updated_at<=?", (now, now, now - RUN_TIMEOUT))
    # Pilot und Anhalten bei Fehlern
    for run in c.execute("SELECT * FROM agent_update_runs WHERE state IN ('pilot','running')").fetchall():
        jobs = c.execute("SELECT state FROM agent_update_jobs WHERE run_id=?", (run["id"],)).fetchall()
        failed = sum(1 for j in jobs if j["state"] in ("failed", "restored"))
        done = sum(1 for j in jobs if j["state"] in FINISHED and j["state"] != "cancelled")
        ok = sum(1 for j in jobs if j["state"] == "success")
        open_ = sum(1 for j in jobs if j["state"] not in FINISHED)
        if run["state"] == "pilot":
            if failed:
                c.execute("UPDATE agent_update_runs SET state='stopped',note='Pilotgerät fehlgeschlagen' WHERE id=?", (run["id"],))
            elif ok:
                c.execute("UPDATE agent_update_runs SET state='pilot_ok' WHERE id=?", (run["id"],))
        elif failed >= STOP_FAILURES or (done >= 2 and failed * 2 > done):
            c.execute("UPDATE agent_update_runs SET state='stopped',note='Angehalten wegen gehäufter Fehler' WHERE id=?", (run["id"],))
        elif not open_:
            c.execute("UPDATE agent_update_runs SET state='done' WHERE id=?", (run["id"],))
    active_total = c.execute("SELECT COUNT(*) FROM agent_update_jobs WHERE state IN ('downloading','verifying','backing_up','installing','restarting','checking','rollback')").fetchone()[0]
    dispatched = 0
    for run in c.execute("SELECT * FROM agent_update_runs WHERE state IN ('pilot','running') ORDER BY created_at,rowid").fetchall():
        active = c.execute("SELECT COUNT(*) FROM agent_update_jobs WHERE run_id=? AND state IN ('downloading','verifying','backing_up','installing','restarting','checking','rollback')", (run["id"],)).fetchone()[0]
        room = min(1 if run["state"] == "pilot" else run["max_parallel"], run["max_parallel"]) - active
        for job in c.execute("SELECT * FROM agent_update_jobs WHERE run_id=? AND state='waiting' ORDER BY created_at,rowid", (run["id"],)).fetchall():
            if room <= 0 or active_total + dispatched >= GLOBAL_PARALLEL:
                break
            agent = agent_info(c, job["device_id"])
            caps = json.loads(agent["capabilities"]) if agent else []
            reason = blocked_reason(c, job["device_id"], agent, caps, run, server_version, now)
            if c.execute("SELECT 1 FROM agent_update_jobs WHERE device_id=? AND id<>? AND state IN ('downloading','verifying','backing_up','installing','restarting','checking','rollback')", (job["device_id"], job["id"])).fetchone():
                reason = "Anderer Updateauftrag aktiv"
            if reason:
                if reason != job["blocked"]:
                    c.execute("UPDATE agent_update_jobs SET blocked=? WHERE id=?", (reason, job["id"]))
                continue
            c.execute("UPDATE agent_update_jobs SET state='downloading',dispatched_at=?,updated_at=?,blocked='',from_version=? WHERE id=? AND state='waiting'",
                      (now, now, agent["version"], job["id"]))
            room -= 1
            dispatched += 1
            if run["state"] == "pilot":
                break
    return dispatched


def recover(c):
    """Nach einem Neustart: bereits zugestellte, aber unbestätigte Aufträge werden vom Zeitablauf in tick behandelt."""
    return c.execute("SELECT COUNT(*) FROM agent_update_jobs WHERE state NOT IN ('success','failed','restored','cancelled')").fetchone()[0]


# Anzeige

def overview(c, server_version, names, rooms, now=None):
    now = int(now if now is not None else time.time())
    latest = latest_approved(c, server_version)
    available = latest["version"] if latest else ""
    packages = [{"version": r["version"], "status": r["status"], "released": r["released"], "key_id": r["key_id"], "min_server": r["min_server"],
                 "max_server": r["max_server"], "approved_by": r["approved_by"], "approved_at": r["approved_at"]}
                for r in c.execute("SELECT * FROM agent_packages ORDER BY imported_at DESC,rowid DESC")]
    devices, summary = [], {"total": 0, "current": 0, "outdated": 0, "offline": 0, "unsupported": 0, "running": 0, "failed": 0}
    for r in c.execute("SELECT a.*,d.name,d.room_id FROM agents a JOIN devices d ON d.id=a.device_id WHERE d.enabled=1 ORDER BY d.name"):
        caps = json.loads(r["capabilities"] or "[]")
        online = r["status"] == "active" and bool(r["last_seen_at"]) and now - r["last_seen_at"] < 90
        job = c.execute("SELECT * FROM agent_update_jobs WHERE device_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (r["device_id"],)).fetchone()
        outdated = bool(available) and vtuple(r["version"]) < vtuple(available)
        if job and job["state"] not in FINISHED:
            state = "offline" if job["state"] in QUEUED and not online else job["state"]
        elif outdated:
            state = "available"
        else:
            state = "current"
        if r["status"] != "active":
            state = "revoked"
        compat = "ok"
        if r["status"] == "active" and "agent-update" not in caps and online:
            compat = "Einmalige Installation des neuen Agenten nötig"
            summary["unsupported"] += 1
        summary["total"] += 1
        summary["current"] += state == "current"
        summary["outdated"] += outdated
        summary["offline"] += not online
        summary["running"] += bool(job and job["state"] in ACTIVE)
        summary["failed"] += bool(job and job["kind"] == "update" and job["state"] in ("failed", "restored") and outdated)
        devices.append({"device_id": r["device_id"], "name": r["name"], "room": rooms.get(r["room_id"], ""), "online": online, "installed": r["version"],
                        "available": available, "state": state, "compat": compat, "capabilities": [x for x in caps if x.startswith("agent-")],
                        "job": None if not job else {"id": job["id"], "run": job["run_id"], "kind": job["kind"], "state": job["state"], "target": job["target_version"],
                                                     "from": job["from_version"], "error": job["error"], "code": job["error_code"], "blocked": job["blocked"],
                                                     "not_before": job["not_before"], "updated_at": job["updated_at"], "attempts": job["attempts"]}})
    runs = [dict(r) for r in c.execute("SELECT * FROM agent_update_runs ORDER BY created_at DESC,rowid DESC LIMIT 20")]
    for run in runs:
        counts = {s: n for s, n in c.execute("SELECT state,COUNT(*) FROM agent_update_jobs WHERE run_id=? GROUP BY state", (run["id"],))}
        run["counts"] = counts
    return {"server_version": server_version, "available": available, "packages": packages, "devices": devices, "summary": summary, "runs": runs,
            "can_restore": bool(c.execute("SELECT 1 FROM agent_update_jobs WHERE state='success' AND kind='update' LIMIT 1").fetchone())}


def history(c, names, limit=200):
    rows = c.execute("SELECT * FROM agent_update_jobs ORDER BY created_at DESC,rowid DESC LIMIT ?", (limit,)).fetchall()
    return [{"id": r["id"], "run": r["run_id"], "device_id": r["device_id"], "name": names.get(r["device_id"], ""), "kind": r["kind"], "state": r["state"],
             "from": r["from_version"], "target": r["target_version"], "created_by": r["created_by"], "created_at": r["created_at"],
             "finished_at": r["finished_at"], "error": r["error"], "code": r["error_code"], "attempts": r["attempts"]} for r in rows]


WAKE = threading.Event()


def wake():
    WAKE.set()


def watch(connect, server_version, interval=5):
    """Planungsschleife im Hintergrund. Ein Fehler beendet sie nicht."""
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                with connect() as c:
                    c.execute("BEGIN IMMEDIATE")
                    changed = tick(c, server_version)
                if changed:  # erst nach dem Commit wecken: die Meldungen müssen den neuen Stand lesen
                    import agent_server
                    agent_server.notify()
            except Exception:  # noqa: BLE001 - die Schleife muss weiterlaufen
                LOG.exception("Updateplanung fehlgeschlagen")
            WAKE.wait(interval)
            WAKE.clear()
    threading.Thread(target=loop, daemon=True, name="agent-update").start()
    return stop
