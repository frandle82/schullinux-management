"""Prüfungsabschluss (0.17.0): servergenerierte Abschluss-ID, Sperre unabhängig von Übertragungsplätzen, Einsammeln als P0-Auftrag.

Importiert nur transfers und storage; alles andere (Verbindung, Geräteaktionen, SFTP, Manifestprüfung, Audit) kommt per configure(...).
Verfahren siehe docs/KONZEPT_0.17.0_ADVANCED_FILE_MANAGEMENT.md 8.2, 8.3, 8.6, 8.7.
Grundsätze: 'ok' gibt es nur bei bestätigter Abschluss-ID UND Manifest-Hash UND Datei-Prüfsummen; nichts wird still wiederholt;
bereits gesicherte Abgaben werden nie überschrieben; Löschen setzt ausdrückliche Bestätigung der Lehrkraft voraus (ein Download zählt nie)."""
import hashlib, json, logging, secrets, sqlite3, time, uuid, zipfile, os, shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import storage, transfers

LOG = logging.getLogger("schullinux")
DEPS = {}
OPEN_STATES = ("claimed", "messaging", "locking", "collecting", "archiving")
STATES = OPEN_STATES + ("done", "partial", "failed", "unknown")
DEVICE_OPEN = ("pending", "sent", "reported", "fetched")
VERDICTS = ("ok", "unvollstaendig", "unverifiziert", "fehler")
WORSE = {"ok": 0, "unverifiziert": 1, "unvollstaendig": 2, "fehler": 3}
LABEL = {"ok": "vollständig", "unvollstaendig": "unvollständig", "unverifiziert": "unverifiziert", "fehler": "fehlerhaft", "fehlend": "nicht eingesammelt"}
SYNC_WAIT = 90
JOB_WAIT = 1800
SAVE_MAX = 600
NOTHING_SECURED = "Von keinem Gerät konnten Abgaben eingesammelt werden. Es wurde kein Archiv angelegt."
CAPABILITY = "exam-close/1"
SLEEP = time.sleep
_PREP = {}   # Abschluss-ID -> {Geräte-ID: Prüfdaten}; nur im Speicher (nach Neustart gibt es bewusst keine Wiederholung)

DDL = (
    "CREATE TABLE IF NOT EXISTS exam_closures(id TEXT PRIMARY KEY,exam_id TEXT NOT NULL,attempt INTEGER NOT NULL,requested_by TEXT NOT NULL DEFAULT '',"
    "auto INTEGER NOT NULL DEFAULT 0,since INTEGER NOT NULL DEFAULT 0,lock_requested INTEGER NOT NULL DEFAULT 0,collect INTEGER NOT NULL DEFAULT 1,"
    "state TEXT NOT NULL CHECK(state IN ('claimed','messaging','locking','collecting','archiving','done','partial','failed','unknown')),"
    "archive_id TEXT,summary TEXT NOT NULL DEFAULT '{}',reserved_bytes INTEGER NOT NULL DEFAULT 0 CHECK(reserved_bytes>=0),boot_id TEXT NOT NULL DEFAULT '',"
    "created_at INTEGER NOT NULL,finished_at INTEGER,error TEXT NOT NULL DEFAULT '',UNIQUE(exam_id,attempt))",
    "CREATE UNIQUE INDEX IF NOT EXISTS exam_closures_open ON exam_closures(exam_id) WHERE state IN ('claimed','messaging','locking','collecting','archiving')",
    "CREATE TABLE IF NOT EXISTS exam_device_starts(device_id INTEGER PRIMARY KEY,exam_id TEXT NOT NULL,title TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS exam_closure_devices(closure_id TEXT NOT NULL REFERENCES exam_closures(id) ON DELETE CASCADE,seq INTEGER NOT NULL,"
    "device_id INTEGER REFERENCES devices(id) ON DELETE SET NULL,device_name TEXT NOT NULL DEFAULT '',nonce_hash TEXT NOT NULL DEFAULT '',"
    "agent_job_id TEXT NOT NULL DEFAULT '',supported INTEGER NOT NULL DEFAULT 0,manifest_sha256 TEXT NOT NULL DEFAULT '',"
    "state TEXT NOT NULL CHECK(state IN ('pending','sent','reported','fetched','ok','unvollstaendig','unverifiziert','fehler','unknown')),"
    "verification TEXT NOT NULL DEFAULT '',PRIMARY KEY(closure_id,seq))",
)


class ClosureBusy(ValueError):
    """Für diese Prüfung läuft oder existiert bereits ein offener Abschluss."""


class ClosureFailed(RuntimeError):
    """Abschluss ohne Archiv gescheitert (z. B. kein Übertragungsplatz); Sperre ist erfolgt, erneutes Einsammeln möglich."""


def configure(**kw):
    DEPS.update(kw)


def _con():
    return DEPS["con"]()


def _now():
    return int(time.time())


def migrate(c):
    """Idempotent und additiv. archive_meta bleibt kompatibel; die Bestätigung kommt als zusätzliche Spalten."""
    c.execute("CREATE TABLE IF NOT EXISTS archive_meta(id TEXT PRIMARY KEY,exam_id TEXT,status TEXT NOT NULL DEFAULT 'unbekannt',created_at INTEGER NOT NULL,downloaded_at INTEGER)")
    # Bestätigung in eigener Tabelle: archive_meta bleibt unverändert (positionale INSERTs und 0.16.0-Rückfall bleiben gültig).
    c.execute("CREATE TABLE IF NOT EXISTS archive_confirm(archive_id TEXT PRIMARY KEY,exam_id TEXT,confirmed_by TEXT NOT NULL,confirmed_at INTEGER NOT NULL)")
    for statement in DDL:
        c.execute(statement)
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    c.execute("INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES('0.17.0-exams',?)", (str(storage.now_s()),))


def recover(c, now=None):
    """Neustart: offene Abschlüsse sind 'unknown'; die Prüfung bleibt running; es gibt keine automatische Wiederholung."""
    now = _now() if now is None else now
    marks = ",".join("?" * len(OPEN_STATES))
    # Nur Abschlüsse einer fremden Dienstlaufkennung (frühere Prozesse); der laufende Dienst und manage.py bleiben unberührt.
    ids = [r[0] for r in c.execute(f"SELECT id FROM exam_closures WHERE state IN ({marks}) AND boot_id<>?", (*OPEN_STATES, transfers.BOOT_ID))]
    for cid in ids:
        c.execute("UPDATE exam_closures SET state='unknown',finished_at=?,reserved_bytes=0,error=CASE WHEN error='' THEN 'Server wurde neu gestartet; Ergebnis unklar' ELSE error END WHERE id=?", (now, cid))
        c.execute("UPDATE exam_closure_devices SET state='unknown' WHERE closure_id=? AND state IN ('pending','sent','reported','fetched')", (cid,))
    return len(ids)


ARCHIVE_LOST = ("Archiv auf dem Server beschädigt (z. B. Stromausfall). Bitte erneut einsammeln, aber nur, solange auf dem Gerät keine neue Prüfung "
                "begonnen hat; sonst liegen die Abgaben in der Gerätesicherung (sudo schulprofil abgaben)")


def check_archives(c, base):
    """Vorhandene, aber unlesbare Sammelarchive (C17-032) gelten nicht mehr als gesichert: Geräte lassen sich erneut einsammeln.
    Fehlende Dateien bleiben unberührt (Aufbewahrungsfrist löscht Archive). Gibt die betroffenen Prüfungen zurück; der Aufrufer schreibt fest."""
    exams = set()
    known = c.execute("SELECT id FROM transfers WHERE kind='collect' UNION SELECT id FROM archive_meta").fetchall()
    skip = {r[0] for r in c.execute("SELECT id FROM archive_meta WHERE status='beschaedigt'")}
    for aid in [r[0] for r in known if r[0] not in skip]:
        path = Path(base) / f"{aid}.zip"
        if not path.is_file() or zipfile.is_zipfile(path):
            continue
        LOG.error("Sammelarchiv %s ist beschädigt und gilt nicht als gesichert", aid)
        c.execute("INSERT OR IGNORE INTO archive_meta(id,exam_id,status,created_at,downloaded_at) VALUES(?,NULL,'beschaedigt',?,NULL)", (aid, _now()))
        c.execute("UPDATE archive_meta SET status='beschaedigt' WHERE id=?", (aid,))
        old = c.execute("SELECT details FROM transfers WHERE id=?", (aid,)).fetchone()
        if old:
            entries = [{**e, "ok": False, "status": "fehler", "error": ARCHIVE_LOST} for e in json.loads(old[0] or "[]")]
            c.execute("UPDATE transfers SET status='partial',details=? WHERE id=?", (json.dumps(entries, ensure_ascii=False), aid))
        lost = json.dumps({"m": "-", "p": [ARCHIVE_LOST]}, ensure_ascii=False)
        for row in c.execute("SELECT id,exam_id FROM exam_closures WHERE archive_id=?", (aid,)).fetchall():
            c.execute("UPDATE exam_closure_devices SET state='fehler',verification=? WHERE closure_id=? AND state IN ('ok','unvollstaendig','unverifiziert')", (lost, row["id"]))
            c.execute("UPDATE exam_closures SET state='failed',archive_id=NULL,error=? WHERE id=?", (ARCHIVE_LOST, row["id"]))
            exams.add(row["exam_id"])
        for job in c.execute("SELECT id FROM transfer_jobs WHERE archive_id=?", (aid,)).fetchall():
            c.execute("UPDATE transfer_job_items SET state='failed',verification='',error_code='archive_damaged',error=? WHERE job_id=? AND state='ok'", (ARCHIVE_LOST, job["id"]))
            c.execute("UPDATE transfer_jobs SET state='partial',archive_id=NULL,error_code='archive_damaged',error=? WHERE id=?", (ARCHIVE_LOST, job["id"]))
    return sorted(exams)


def has_closure(c, exam_id):
    return c.execute("SELECT 1 FROM exam_closures WHERE exam_id=?", (str(exam_id),)).fetchone() is not None


def open_exists(c):
    marks = ",".join("?" * len(OPEN_STATES))
    return c.execute(f"SELECT 1 FROM exam_closures WHERE state IN ({marks})", OPEN_STATES).fetchone() is not None


def _set(c, cid, **cols):
    """Schreibt nur in einen noch offenen Abschluss; unknown/Endzustände werden nie überschrieben (False bei Verweigerung)."""
    keys = list(cols)
    marks = ",".join("?" * len(OPEN_STATES))
    n = c.execute("UPDATE exam_closures SET " + ",".join(f"{k}=?" for k in keys) + f" WHERE id=? AND state IN ({marks})", [cols[k] for k in keys] + [cid, *OPEN_STATES]).rowcount
    c.commit()
    return n == 1


def _devices(c, cid):
    return c.execute("SELECT * FROM exam_closure_devices WHERE closure_id=? ORDER BY seq", (cid,)).fetchall()


def _open_row(c, exam_id, user, auto, since, lock, collect, devices, state="claimed"):
    """Legt den Abschluss an. Der eindeutige Teilindex ersetzt EXAM_ENDING prozessübergreifend."""
    cid, now = uuid.uuid4().hex, _now()
    try:
        c.execute("BEGIN IMMEDIATE")
        attempt = (c.execute("SELECT MAX(attempt) FROM exam_closures WHERE exam_id=?", (str(exam_id),)).fetchone()[0] or 0) + 1
        c.execute("INSERT INTO exam_closures(id,exam_id,attempt,requested_by,auto,since,lock_requested,collect,state,boot_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (cid, str(exam_id), attempt, str(user.get("username", ""))[:80], int(bool(auto)), int(since), int(bool(lock)), int(bool(collect)), state, transfers.BOOT_ID, now))
        for seq, d in enumerate(devices):
            c.execute("INSERT INTO exam_closure_devices(closure_id,seq,device_id,device_name,state) VALUES(?,?,?,?,'pending')", (cid, seq, d["id"], str(d["name"])[:120]))
        c.commit()
    except sqlite3.IntegrityError:
        c.rollback()
        raise ClosureBusy("Die Prüfung wird bereits beendet")
    except BaseException:
        c.rollback()
        raise
    return cid, attempt


def _owner(c, username):
    row = c.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
    return {"id": row[0] if row else None, "username": username}


def worse(a, b):
    return a if WORSE.get(a, 3) >= WORSE.get(b, 3) else b


# ---- Abschluss-ID und Manifest (Schritte 4 und 5) ----

def _agent_results(c, jobs, wait):
    """Wartet auf die Agentenaufträge; Ergebnis {Auftrag: (Status, data-dict)}. Nur Geräte mit Fähigkeit exam-close/1."""
    out, deadline = {}, time.monotonic() + wait
    while True:
        for did, job in jobs.items():
            if job in out:
                continue
            row = c.execute("SELECT status,result FROM agent_jobs WHERE id=?", (job,)).fetchone()
            if row and row[0] not in ("pending", "delivered", "running"):
                try:
                    res = json.loads(row[1] or "{}")
                except ValueError:
                    res = {}
                data = res.get("data", res) if isinstance(res, dict) else {}
                out[job] = (row[0], data if isinstance(data, dict) else {})
        if len(out) == len(jobs) or time.monotonic() >= deadline:
            return out
        SLEEP(min(1.0, max(deadline - time.monotonic(), 0)))


def scrub_nonces(c, job_ids):
    """Der Klartext-Nonce steht nur solange in agent_jobs.params, wie der Agent den Auftrag noch braucht (pending/delivered/running);
    sobald der Auftrag beendet ist (success/failed/expired/unknown/cancelled), wird params geleert. Offene Aufträge behalten ihn
    bis zu ihrem Ende (Ablauf des Auftrags oder Löschung durch die Agentenaufbewahrung); dort wird er hier erneut nicht gespeichert."""
    marks = ",".join("?" * len(job_ids))
    if not job_ids:
        return 0
    n = c.execute(f"UPDATE agent_jobs SET params='{{}}' WHERE id IN ({marks}) AND status NOT IN ('pending','delivered','running') AND params<>'{{}}'", job_ids).rowcount
    c.commit()
    return n


def prepare(cid, devices, since, username, work, wait=None):
    """Final synchronisieren und Manifest je Gerät holen und prüfen. Ergebnis wird in _PREP[cid] abgelegt: {Geräte-ID: dict}.
    cap = schlechtestes zulässiges Gerätergebnis (Abschluss-ID fehlt/falsch/alt -> nie ok)."""
    wait = SYNC_WAIT if wait is None else wait
    c = _con()
    try:
        able = set(DEPS["supported"](c)) if DEPS.get("supported") else set()
        nonces = {x["id"]: secrets.token_hex(16) for x in devices if x["id"] in able}      # 128 Bit; nur der Hash wird gespeichert
        hashes = {did: hashlib.sha256(n.encode("ascii")).hexdigest() for did, n in nonces.items()}
        jobs = DEPS["agent_job"](username, uuid.uuid4().hex, [(did, {"closure": n}) for did, n in nonces.items()]) if nonces else {}
        for x in devices:
            c.execute("UPDATE exam_closure_devices SET supported=?,nonce_hash=?,agent_job_id=?,state=CASE WHEN ?<>'' THEN 'sent' ELSE state END WHERE closure_id=? AND device_id=?",
                      (int(x["id"] in jobs), hashes.get(x["id"], "") if x["id"] in jobs else "", jobs.get(x["id"]) or "", jobs.get(x["id"]) or "", cid, x["id"]))
        c.commit()
        results = _agent_results(c, {did: j for did, j in jobs.items() if j}, wait) if jobs else {}
        scrub_nonces(c, [j for j in jobs.values() if j])
    finally:
        c.close()
    prep, legacy = {}, []
    by_id = {x["id"]: x for x in devices}

    def modern(did):
        device, job = by_id[did], jobs[did]
        status, data = results.get(job, ("timeout", {}))
        info = {"method": "abschluss-id", "manifest": None, "mstate": "fehlt", "problems": [], "cap": "ok", "sha": ""}
        if status != "success":
            return did, None   # Fallback auf die Zeitprüfung, aber höchstens unverifiziert
        reported = str(data.get("manifest_sha256") or "").lower()
        info["sha"] = reported
        try:
            raw = DEPS["fetch_raw"](device["host"], work, did)
        except Exception as e:
            info.update(mstate="fehler", cap="unverifiziert", problems=[f"Manifest nicht lesbar: {str(e)[:120]}"])
            return did, info
        if raw is None:
            info.update(cap="unverifiziert", problems=["Kein Manifest vorhanden"])
            return did, info
        try:
            info["manifest"] = DEPS["parse_manifest"](raw)
            closure = json.loads(raw).get("closure")
        except Exception:
            info.update(mstate="ungueltig", cap="fehler", problems=["Manifest ungültig"])
            return did, info
        info["mstate"] = "complete" if info["manifest"]["complete"] else "unvollstaendig"
        if hashlib.sha256(raw).hexdigest() != reported:
            info.update(cap="fehler", problems=["Manifest weicht von der Meldung des Agenten ab"])
        elif not isinstance(closure, str) or not hmac_eq(closure, hashes[did]):
            info.update(mstate="veraltet", cap="unverifiziert", problems=["Abschluss-ID stimmt nicht (altes oder fremdes Manifest)"])
        elif data.get("closure_ok") is not True:
            info.update(cap="unverifiziert", problems=["Agent bestätigt die Abschluss-ID nicht"])
        elif data.get("complete") is not True and info["mstate"] == "complete":
            info.update(mstate="unvollstaendig", problems=["Agent meldet die Synchronisation als unvollständig"])
        return did, info
    if jobs:
        with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
            for did, info in pool.map(modern, list(jobs)):
                if info is None:
                    legacy.append(by_id[did])
                else:
                    prep[did] = info
    legacy += [x for x in devices if x["id"] not in jobs]
    if legacy:
        gathered = DEPS["gather_manifests"](legacy, work, {"since": since})
        for x in legacy:
            m, state, problems = gathered.get(x["id"], (None, "fehler", []))
            prep[x["id"]] = {"method": "zeit", "manifest": m, "mstate": state, "problems": list(problems) + ["Ohne Abschluss-ID nur zeitlich geprüft"], "cap": "unverifiziert", "sha": ""}
    c = _con()
    try:
        exam = c.execute("SELECT e.started_at FROM exam_closures c JOIN exams e ON e.id=c.exam_id WHERE c.id=?", (cid,)).fetchone()
        for info in prep.values():
            check_reset(info, exam[0] if exam else None, _now())
        for did, info in prep.items():
            c.execute("UPDATE exam_closure_devices SET state='fetched',manifest_sha256=? WHERE closure_id=? AND device_id=? AND state IN ('pending','sent','reported')", (info.get("sha", ""), cid, did))
        c.commit()
    finally:
        c.close()
    _PREP.setdefault(cid, {}).update(prep)
    return prep


def check_reset(info, started, now):
    """C17-024: Nach einem Profilreset seit Prüfungsbeginn ist ein leerer oder unvollständiger Abgabeordner kein Nachweis. reset_at und
    written_at stammen beide von der Client-Uhr, Beginn und jetzt von der Server-Uhr; verglichen werden nur die Abstände."""
    m = info.get("manifest")
    if not m:
        return
    reset = m.get("reset_at")
    if reset is None:
        cap, text = "unverifiziert", "Client meldet keinen Profilreset-Stand (Abgleich oder Profilreset veraltet)"
    elif reset and started is not None and m["written_at"] - reset <= now - started:
        cap, text = "unvollstaendig", "Profil seit Prüfungsbeginn zurückgesetzt; Abgaben liegen gesichert auf dem Gerät (sudo schulprofil abgaben)"
    else:
        return
    info["cap"] = worse(info["cap"], cap)
    info["problems"] = [text] + list(info["problems"])


def mark_start(c, exam_id, title, device_ids):
    """C17-033: je Gerät die zuletzt begonnene Prüfung. Steht vor dem Wegsichern der alten Abgaben, gilt also auch bei abgebrochenem Start."""
    c.executemany("INSERT OR REPLACE INTO exam_device_starts(device_id,exam_id,title) VALUES(?,?,?)", [(d, str(exam_id), title) for d in device_ids])


def later_start(c, exam_id, device_id):
    """Titel einer Prüfung, die auf dem Gerät nach dieser begonnen hat, sonst None. Ihr Abgabeordner gehört dann nicht mehr zu dieser."""
    row = c.execute("SELECT exam_id,title FROM exam_device_starts WHERE device_id=?", (device_id,)).fetchone()
    if row:
        return row["title"] if row["exam_id"] != str(exam_id) else None
    # Prüfungen von vor diesem Stand haben keinen Merker
    for r in c.execute("SELECT title,devices FROM exams WHERE (started_at,rowid)>(SELECT started_at,rowid FROM exams WHERE id=?) ORDER BY started_at", (str(exam_id),)):
        if device_id in json.loads(r["devices"]):
            return r["title"]
    return None


def later_start_text(title):
    return f"Inzwischen hat auf diesem Gerät die Prüfung „{title}“ begonnen; erneutes Einsammeln würde deren Abgaben holen. Ältere Abgaben gegebenenfalls direkt am Gerät holen (sudo schulprofil abgaben)"


def hmac_eq(a, b):
    import hmac
    return hmac.compare_digest(str(a).encode("utf-8", "replace"), str(b).encode("ascii", "replace"))


# ---- Übertragung als P0-Auftrag (Schritte 6 bis 9) ----

def executor(job, items, ctl):
    """transfers-Ausführer für kind 'exam_collect'. Je Gerät: abholen, Größe+SHA-256 gegen das Manifest prüfen, Ergebnis speichern;
    ein Archiv enthält alles Abgeholte. Fehler eines Geräts betreffen nur dieses Gerät."""
    cid = job["exam_closure_id"]
    c = _con()
    try:
        closure = c.execute("SELECT * FROM exam_closures WHERE id=?", (cid,)).fetchone()
        if closure is not None and closure["state"] not in OPEN_STATES:
            raise RuntimeError("Der Prüfungsabschluss ist bereits beendet; Bewertungen werden nicht überschrieben")
        exam_id = closure["exam_id"] if closure else None
        since = closure["since"] if closure else 0
        username = closure["requested_by"] if closure else job["owner_name"]
    finally:
        c.close()
    ids = [x["device_id"] for x in items if x["device_id"]]
    devices = {d["id"]: d for d in DEPS["selected_devices"](ids)}
    work = Path(DEPS["data"]) / "collections" / uuid.uuid4().hex
    work.mkdir(mode=0o700, parents=True, exist_ok=False)
    archive_id, outcome = uuid.uuid4().hex, {}
    try:
        missing = [devices[i] for i in ids if i in devices and i not in _PREP.get(cid, {})]
        if missing:
            prepare(cid, missing, since, username, work)
        received_all = {}
        for item in items:
            did, device = item["device_id"], devices.get(item["device_id"])
            if ctl.cancelled():
                break
            ctl.start_item(item["seq"])
            if device is None:
                outcome[item["seq"]] = ("fehler", "Gerät nicht mehr aktiv", ["Gerät nicht mehr aktiv"], "-")
                continue
            info = _PREP.get(cid, {}).get(did) or {"manifest": None, "mstate": "fehlt", "problems": [], "cap": "unverifiziert", "method": "zeit"}
            try:
                need = 2 * sum(f[0] for f in (info["manifest"]["files"].values() if info["manifest"] else []))
                if need:
                    ctl.reserve(need, add=True, path=work)
                received, skipped, failed = DEPS["collect_from_device"](device, work)
                c = _con()
                try:
                    newer = later_start(c, exam_id, did)   # erst nach dem Abholen prüfen: der Merker entsteht vor dem Wegsichern
                finally:
                    c.close()
                if newer is not None:
                    for _, path in received:
                        path.unlink(missing_ok=True)
                    outcome[item["seq"]] = ("fehler", later_start_text(newer), [later_start_text(newer)], "-")
                    continue
                problems = list(info["problems"])
                check = DEPS["verify_manifest"](info["manifest"], info["mstate"], received, failed, problems)
                status = worse(check["status"], info["cap"])
                if info.get("method") == "zeit":
                    status = worse(status, "unverifiziert")
                received_all[did] = (device, received)
                outcome[item["seq"]] = (status, "; ".join(check["problems"])[:600], check["problems"], info.get("method", ""))
            except storage.NoSpace as e:
                outcome[item["seq"]] = ("fehler", e.message, [e.message], "-")
            except Exception as e:
                LOG.warning("Abschluss: Abruf von Gerät %s fehlgeschlagen: %s", did, e.__class__.__name__)
                outcome[item["seq"]] = ("fehler", f"Abruf fehlgeschlagen: {str(e)[:200]}", [str(e)[:200]], "-")
        if ctl.cancelled():
            return
        _write_archive(job, closure, exam_id, archive_id, received_all, outcome, items, ctl)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        _PREP.pop(cid, None)


def _write_archive(job, closure, exam_id, archive_id, received_all, outcome, items, ctl):
    # Nichts gesichert (jedes Gerät gescheitert): kein leeres Archiv, die Prüfung bleibt running (C17-009).
    # Ein erreichtes Gerät mit leerem Abgabeordner zählt als eingesammelt.
    if not (any(files for _, files in received_all.values()) or any(v[0] in ("ok", "unverifiziert") for v in outcome.values())):
        _record_devices(job, items, outcome)
        _finish_items(items, outcome, ctl)
        return
    base = Path(DEPS["data"]) / "collections"
    archive, partial = base / f"{archive_id}.zip", base / f"{archive_id}.zip.part"
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for did, (device, files) in received_all.items():
                for filename, source in files:
                    z.write(source, f"{DEPS['folder_name'](device['name'])}-{did}/{filename}")
        os.chmod(partial, 0o600)
        storage.publish(partial, archive)
    finally:
        partial.unlink(missing_ok=True)
    verdicts = [v[0] for v in outcome.values()]
    overall = "ok" if all(v == "ok" for v in verdicts) else "teilweise" if any(v in ("fehler", "unvollstaendig") for v in verdicts) else "unverifiziert"
    status = "vollstaendig" if overall == "ok" else overall
    c = _con()
    try:
        results = [{"id": i["device_id"], "name": i["device_name"], "ok": outcome.get(i["seq"], ("fehler",))[0] == "ok", "status": outcome.get(i["seq"], ("fehler",))[0]} for i in items]
        c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?)", (archive_id, time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()), job["owner_name"], "collect", "abgaben.zip",
                                                              "completed" if status == "vollstaendig" else "partial", json.dumps(results)))
        c.execute("INSERT OR REPLACE INTO archive_meta(id,exam_id,status,created_at,downloaded_at) VALUES(?,?,?,?,NULL)", (archive_id, exam_id, status, _now()))
        c.commit()
    finally:
        c.close()
    _record_devices(job, items, outcome)
    ctl.set_archive(archive_id)
    _finish_items(items, outcome, ctl)


def _record_devices(job, items, outcome):
    c = _con()
    try:
        for item in items:
            verdict, text, problems, method = outcome.get(item["seq"], ("fehler", "Nicht verarbeitet", [], "-"))
            c.execute("UPDATE exam_closure_devices SET state=?,verification=? WHERE closure_id=? AND device_id IS ?",
                      (verdict, json.dumps({"m": method, "p": problems[:10]}, ensure_ascii=False), job["exam_closure_id"], item["device_id"]))
        c.commit()
    finally:
        c.close()


def _finish_items(items, outcome, ctl):
    for item in items:
        verdict, text, problems, method = outcome.get(item["seq"], ("fehler", "Nicht verarbeitet", [], "-"))
        if verdict == "ok":
            ctl.finish_item(item["seq"], "ok", 0, verification=f"{method}:ok")
        else:
            ctl.finish_item(item["seq"], "failed", error_code=verdict[:40], error=text or LABEL[verdict], verification=method)


# ---- Ablauf ----

def _wait_job(job_id, timeout):
    deadline = time.monotonic() + timeout
    while True:
        c = _con()
        try:
            row = c.execute("SELECT state FROM transfer_jobs WHERE id=?", (job_id,)).fetchone()
        finally:
            c.close()
        if not row or row[0] not in ("queued", "running", "cancelling") or time.monotonic() >= deadline:
            return row[0] if row else None
        SLEEP(0.5)


def settle(cid, now=None):
    """Schließt einen Abschluss ab, sobald sein Übertragungsauftrag endgültig ist (idempotent). Wartet ein Abschluss länger als
    EXAM_LANE_WAIT auf einen Platz, wird er abgebrochen: failed 'kein Übertragungsplatz' (Sperre ist längst erfolgt)."""
    now = _now() if now is None else now
    c = _con()
    try:
        row = c.execute("SELECT * FROM exam_closures WHERE id=?", (cid,)).fetchone()
        if not row or row["state"] not in ("collecting", "archiving"):
            return row
        job = c.execute("SELECT * FROM transfer_jobs WHERE exam_closure_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (cid,)).fetchone()
        error = ""
        if job and job["state"] == "queued" and now - job["created_at"] > transfers.EXAM_LANE_WAIT:
            try:
                transfers.cancel(c, job["id"], job["owner_id"], True, now=now)
            except Exception:
                LOG.exception("Abschluss konnte den wartenden Auftrag nicht abbrechen")
            job = c.execute("SELECT * FROM transfer_jobs WHERE id=?", (job["id"],)).fetchone()
            error = "kein Übertragungsplatz"
        if not job or job["state"] in ("queued", "running", "cancelling"):
            return row
        devices = _devices(c, cid)
        for d in devices:
            if d["state"] in DEVICE_OPEN:
                c.execute("UPDATE exam_closure_devices SET state='fehler',verification=? WHERE closure_id=? AND seq=?",
                          (json.dumps({"m": "-", "p": [error or job["error"] or "nicht eingesammelt"]}, ensure_ascii=False), cid, d["seq"]))
        devices = _devices(c, cid)
        archive = job["archive_id"]
        all_ok = devices and all(d["state"] == "ok" for d in devices)
        state = "done" if (archive and all_ok and job["state"] == "done") else "partial" if archive else "failed"
        if not archive:
            error = error or job["error"] or NOTHING_SECURED
        summary = json.loads(row["summary"] or "{}")
        summary["counts"] = {k: sum(1 for d in devices if d["state"] == k) for k in VERDICTS}
        c.execute("UPDATE exam_closures SET state=?,archive_id=?,summary=?,finished_at=?,reserved_bytes=0,error=? WHERE id=? AND state IN ('collecting','archiving')",
                  (state, archive, json.dumps(summary, ensure_ascii=False), now, error or job["error"] or "", cid))
        c.commit()
        row = c.execute("SELECT * FROM exam_closures WHERE id=?", (cid,)).fetchone()
    finally:
        c.close()
    if archive and DEPS.get("mark_exam"):
        DEPS["mark_exam"](row["exam_id"], view(row["exam_id"]))
    if DEPS.get("audit"):
        DEPS["audit"]({"username": row["requested_by"]}, "pruefung_abschluss", [], {"exam": row["exam_id"], "attempt": row["attempt"], "state": state, "counts": summary["counts"]})
    return row


def tick():
    """Hintergrund: Abschlüsse, deren Aufrufer nicht mehr wartet, zu Ende führen."""
    c = _con()
    try:
        ids = [r[0] for r in c.execute("SELECT id FROM exam_closures WHERE state IN ('collecting','archiving') AND boot_id=?", (transfers.BOOT_ID,))]
    finally:
        c.close()
    for cid in ids:
        settle(cid)


def run(user, row, options, auto=False):
    """Vollständiger Abschluss (Schritte 1 bis 9). Gibt view(exam_id) zurück. Nachricht und Sperre erfolgen vor jeder Übertragung und
    belegen nie einen Übertragungsplatz; Fehler beim Einsammeln heben die Sperre nie auf. Wirft nach dem Eintrag eines 'failed'-Abschlusses
    die Ausnahme weiter (Prüfung bleibt running, erneutes Einsammeln möglich)."""
    ids = json.loads(row["devices"])
    devices = DEPS["selected_devices"](ids)
    ended = _now()
    since = min(ended, row["ends_at"]) if "ends_at" in row.keys() else ended
    lock, collect = bool(options.get("lock")), bool(options.get("collect"))
    save = max(0, min(int(options.get("save_seconds") or 0), SAVE_MAX))
    c = _con()
    try:
        cid, attempt = _open_row(c, row["id"], user, auto, since, lock, collect, devices)
        owner = _owner(c, user["username"])
    finally:
        c.close()
    summary = {}
    try:
        if devices:
            c = _con()
            try:
                _set(c, cid, state="messaging")
            finally:
                c.close()
            text = f"Die Prüfung „{row['title']}“ ist beendet."
            if save:
                text += f" Bitte speichern Sie Ihre Arbeit jetzt im Abgabeordner; in {save} Sekunden wird gesperrt. Nur Dateien im Abgabeordner werden gesichert."
            try:
                summary["message_results"] = DEPS["device_action"](user, devices, "nachricht", {"text": text})
            except Exception:
                LOG.exception("Prüfungsende: Nachricht fehlgeschlagen")
            if save:
                SLEEP(save)   # ungespeicherte Anwendungsinhalte zählen nie als gesichert; maßgeblich ist allein das Manifest
            if lock:
                c = _con()
                try:
                    _set(c, cid, state="locking")
                finally:
                    c.close()
                summary["lock_results"] = DEPS["device_action"](user, devices, "sperren", {"text": f"Die Prüfung „{row['title']}“ ist beendet."})
        c = _con()
        try:
            if not collect or not devices:
                _set(c, cid, state="done", summary=json.dumps(summary, ensure_ascii=False), finished_at=_now())
                result = None
            else:
                _set(c, cid, state="collecting", summary=json.dumps(summary, ensure_ascii=False))
        finally:
            c.close()
        if collect and devices:
            work = Path(DEPS["data"]) / "collections" / uuid.uuid4().hex
            work.mkdir(mode=0o700, parents=True, exist_ok=False)
            try:
                prepare(cid, devices, since, user["username"], work)
            finally:
                shutil.rmtree(work, ignore_errors=True)
            items = [{"device_id": d["id"], "device_name": d["name"], "source_kind": "device"} for d in devices]
            c = _con()
            try:
                job = transfers.submit(c, owner, "exam_collect", items, priority=0, exam_closure_id=cid)
            finally:
                c.close()
            _wait_job(job, JOB_WAIT)
            settle(cid)
            final = view(row["id"])
            if final["state"] == "failed":
                raise ClosureFailed(final["error"] or "Einsammeln fehlgeschlagen")
    except BaseException as e:
        c = _con()
        try:
            c.execute("UPDATE exam_closures SET state='failed',finished_at=?,error=? WHERE id=? AND state IN ('claimed','messaging','locking','collecting','archiving')", (_now(), str(e)[:300], cid))
            c.commit()
        finally:
            c.close()
        _PREP.pop(cid, None)
        raise
    if not (collect and devices):
        if DEPS.get("mark_exam"):
            DEPS["mark_exam"](row["id"], view(row["id"]))
    return view(row["id"])


def recollect(user, exam_id, device_ids=None, is_admin=False):
    """Neuer Versuch (attempt+1) nur für die gewählten, noch nicht gesicherten Geräte. Gesicherte (ok) werden nie überschrieben;
    jeder Versuch schreibt ein neues Archiv. Gibt (Auftrag, Versuch) zurück."""
    c = _con()
    try:
        v = view_c(c, exam_id)
        if v is None:
            raise ValueError("Für diese Prüfung gibt es noch keinen Abschluss")
        if v["state"] in OPEN_STATES:
            raise ClosureBusy("Der Abschluss läuft noch")
        wanted = None if device_ids is None else {int(x) for x in device_ids}
        targets = [d for d in v["devices"] if d["state"] != "ok" and (wanted is None or d["device_id"] in wanted)]
        if not targets:
            raise ValueError("Alle gewählten Geräte sind bereits gesichert")
        active = {d["id"]: d for d in DEPS["selected_devices"]([t["device_id"] for t in targets if t["device_id"]])}
        targets = [t for t in targets if t["device_id"] in active]
        if not targets:
            raise ValueError("Keines der gewählten Geräte ist noch aktiv")
        newer = {t["device_id"]: later_start(c, exam_id, t["device_id"]) for t in targets}
        targets = [t for t in targets if newer[t["device_id"]] is None]
        if not targets:
            raise ValueError(later_start_text(next(iter(newer.values()))))
        last = c.execute("SELECT since FROM exam_closures WHERE exam_id=? ORDER BY attempt LIMIT 1", (str(exam_id),)).fetchone()
        cid, attempt = _open_row(c, exam_id, user, False, last[0] if last else _now(), False, True, [active[t["device_id"]] for t in targets], state="collecting")
        owner = _owner(c, user["username"])
        items = [{"device_id": t["device_id"], "device_name": active[t["device_id"]]["name"], "source_kind": "device"} for t in targets]
        try:
            job = transfers.submit(c, owner, "exam_collect", items, priority=0, exam_closure_id=cid)
        except BaseException:
            c.execute("UPDATE exam_closures SET state='failed',finished_at=?,error='Auftrag nicht angelegt' WHERE id=?", (_now(), cid))
            c.commit()
            raise
    finally:
        c.close()
    return job, attempt


# ---- Anzeige ----

def _parse(text):
    try:
        v = json.loads(text or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def view_c(c, exam_id):
    rows = c.execute("SELECT * FROM exam_closures WHERE exam_id=? ORDER BY attempt", (str(exam_id),)).fetchall()
    if not rows:
        return None
    latest = rows[-1]
    merged = {}
    for r in rows:   # je Gerät gilt der jüngste Versuch, in dem es vorkam
        for d in _devices(c, r["id"]):
            merged[d["device_id"] if d["device_id"] is not None else ("n", r["id"], d["seq"])] = (d, r["attempt"])
    devices = []
    for d, attempt in merged.values():
        data = _parse(d["verification"])
        state = d["state"]
        verdict = state if state in VERDICTS else "fehlend"
        error = list(data.get("p", []))
        newer = later_start(c, exam_id, d["device_id"]) if state != "ok" and d["device_id"] is not None else None
        if newer is not None:
            error.insert(0, later_start_text(newer))
        devices.append({"device_id": d["device_id"], "name": d["device_name"], "state": state, "label": LABEL.get(verdict, LABEL["fehlend"]),
                        "verification": data.get("m", ""), "error": "; ".join(dict.fromkeys(error))[:600] if state != "ok" else "", "attempt": attempt})
    summary = {"expected": len(devices), **{k: sum(1 for x in devices if x["state"] == k) for k in VERDICTS}}
    summary["fehlend"] = summary["expected"] - sum(summary[k] for k in VERDICTS)
    archives = [{"id": r["archive_id"], "attempt": r["attempt"]} for r in rows if r["archive_id"]]
    meta = {}
    for a in archives:
        m = c.execute("SELECT m.status,k.confirmed_by,k.confirmed_at,m.downloaded_at FROM archive_meta m LEFT JOIN archive_confirm k ON k.archive_id=m.id WHERE m.id=?", (a["id"],)).fetchone()
        meta[a["id"]] = m
    confirmed = [m for m in meta.values() if m and m["confirmed_at"]]
    detail = _parse(latest["summary"])
    return {"id": latest["id"], "state": latest["state"], "attempt": latest["attempt"], "created_at": rows[0]["created_at"], "finished_at": latest["finished_at"],
            "archive_id": archives[-1]["id"] if archives else None, "archives": archives,
            "archive_confirmed": bool(archives) and len(confirmed) == len(archives),
            "archive_confirmed_by": confirmed[-1]["confirmed_by"] if confirmed else None,
            "archive_confirmed_at": confirmed[-1]["confirmed_at"] if confirmed else None,
            "error": latest["error"], "summary": summary, "devices": devices, "details": {k: detail[k] for k in ("message_results", "lock_results") if k in detail}}


def view(exam_id):
    c = _con()
    try:
        return view_c(c, exam_id)
    finally:
        c.close()


def exam_secured(c, exam_id):
    """Alle Geräte der Prüfung gesichert (ok)? Ohne Abschlusszeile (Altbestand): alle Archive 'vollstaendig'."""
    v = view_c(c, exam_id)
    if v is not None:
        return v["state"] not in OPEN_STATES and v["summary"]["expected"] > 0 and v["summary"]["ok"] == v["summary"]["expected"]
    rows = c.execute("SELECT status FROM archive_meta WHERE exam_id=?", (str(exam_id),)).fetchall()
    return bool(rows) and all(r[0] == "vollstaendig" for r in rows)


def confirm(c, user, exam_id):
    """Ausdrückliche Bestätigung durch die verantwortliche Lehrkraft oder einen Administrator (Aufrufer prüft die Berechtigung).
    Ein Download oder X-Accel-Redirect ist nie eine Bestätigung."""
    if c.execute("SELECT 1 FROM exam_closures WHERE exam_id=? AND state IN ('claimed','messaging','locking','collecting','archiving')", (str(exam_id),)).fetchone():
        raise ClosureBusy("Der Abschluss läuft noch")
    ids = [r[0] for r in c.execute("SELECT id FROM archive_meta WHERE exam_id=?", (str(exam_id),))]
    if not ids:
        raise ValueError("Für diese Prüfung gibt es noch kein Archiv")
    now, by = _now(), str(user.get("username", ""))[:80]
    for archive in ids:
        c.execute("INSERT OR IGNORE INTO archive_confirm(archive_id,exam_id,confirmed_by,confirmed_at) VALUES(?,?,?,?)", (archive, str(exam_id), by, now))
    c.commit()
    row = c.execute("SELECT confirmed_by,confirmed_at FROM archive_confirm WHERE exam_id=? ORDER BY confirmed_at LIMIT 1", (str(exam_id),)).fetchone()
    return {"confirmed_by": row[0], "confirmed_at": row[1]}
