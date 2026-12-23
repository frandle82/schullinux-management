"""Geräteeinrichtung (0.14.0): Voraussetzungen, Schulkonfiguration, Fortschritt, Funktionsprüfung, Diagnose.

Alles hier ist Lesen, Prüfen oder Speichern von Meldungen. Das Modul führt nichts auf Clients aus und kennt weder Codes im Klartext
noch private Geräteschlüssel. Prüfungen melden nur, was tatsächlich geprüft wurde (Datei gelesen, Port verbunden, Signatur verifiziert).
Vertrauensmodell: docs/ONBOARDING.md.
"""
import base64, certlife, hashlib, importlib.machinery, importlib.util, io, ipaddress, json, os, re, socket, ssl, subprocess, tarfile, tempfile, time
from pathlib import Path

_loader = importlib.machinery.SourceFileLoader("schullinux_school", str(Path(__file__).resolve().parent / "client" / "schullinux_school.py"))
school = importlib.util.module_from_spec(importlib.util.spec_from_loader("schullinux_school", _loader))
_loader.exec_module(school)

CONFIG_FORMAT = 1
CONFIG_DAYS = 365
STEP_IDS = ("code", "cert", "mtls", "agent", "session", "files", "maintenance", "internet", "updates", "verify")
STEP_LABELS = {"code": "Registrierungscode bestätigt", "cert": "Gerätezertifikat erstellt", "mtls": "Sichere Verbindung hergestellt",
               "agent": "Agentendienst gestartet", "session": "Sitzungs-Agent eingerichtet", "files": "Dateiverwaltung eingerichtet",
               "maintenance": "Wartung konfiguriert", "internet": "Internetsperre vorbereitet", "updates": "Automatische Agentenupdates konfiguriert",
               "verify": "Funktionsprüfung durchgeführt"}
STEP_STATES = ("running", "ok", "error", "skipped")
CHECK_STATES = ("ok", "needs", "error", "off")  # grün, gelb, rot, grau
CHECK_LEVELS = ("installed", "configured", "reachable", "functional", "untested")
CHECK_ID = re.compile(r"[a-z][a-z0-9_]{0,39}")
CHECK_GROUPS = ("system", "teaching", "files", "admin")
DETAIL = re.compile(r"[^\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]{0,240}")
MAX_CHECKS = 40
CODE_ATTEMPT_NOTE = "Der Code wird nur einmal angezeigt und serverseitig ausschließlich als Hash gespeichert."

# Schaltbare Funktionen (agent_server.FEATURES) mit Gruppe, Erklärung und Voraussetzung. Nur was hier als verfügbar gemeldet wird, wird angeboten.
FEATURE_CATALOG = (
    {"id": "screen", "group": "Unterricht", "label": "Bildschirmübertragung", "help": "Lehrkräfte sehen Vorschau und Live-Ansicht des Schülerbildschirms.", "default": True},
    {"id": "control", "group": "Unterricht", "label": "Fernsteuerung", "help": "Maus und Tastatur des Schülergeräts aus dem Dashboard bedienen. Bleibt auf dem Client ausdrücklich zu bestätigen.",
     "default": False, "requires": ["screen"]},
    {"id": "files", "group": "Dateien", "label": "Dateiverteilung und Einsammeln", "help": "Dateien an Schüler verteilen und Abgaben einsammeln (SFTP, getrennte Verzeichnisse).",
     "default": True, "needs": "transfer_key"},
    {"id": "internet", "group": "Verwaltung", "label": "Internetsperre und Prüfungsmodus", "help": "Internet pro Schülerkonto sperren oder auf Domains einschränken; Grundlage des Prüfungsmodus.",
     "default": True, "needs": "networks"},
    {"id": "maintenance", "group": "Verwaltung", "label": "Zentrale Wartung", "help": "Systemupdates prüfen und installieren, Neustart (vier feste Aktionen).",
     "default": True, "needs": "maintenance_key"},
    {"id": "auto_update", "group": "Verwaltung", "label": "Automatische Agentenupdates", "help": "Der Agent nimmt zentral freigegebene, signierte Updates selbst an (Pilot, Raumverteilung, Rollback).",
     "default": True},
)
ALWAYS_ON = ({"id": "lock", "group": "Unterricht", "label": "Bildschirm sperren", "help": "Immer mit dem Agenten enthalten."},
             {"id": "message", "group": "Unterricht", "label": "Nachrichten", "help": "Immer mit dem Agenten enthalten."},
             {"id": "launch", "group": "Unterricht", "label": "Programme starten und Webseiten öffnen", "help": "Immer mit dem Agenten enthalten; Lehrkräfte sehen nur den freigegebenen Programmkatalog."})


def now():
    return int(time.time())


def ensure_schema(c):
    c.execute("CREATE TABLE IF NOT EXISTS onboarding_steps(device_id INTEGER NOT NULL,step TEXT NOT NULL,state TEXT NOT NULL,detail TEXT NOT NULL DEFAULT '',at INTEGER NOT NULL,PRIMARY KEY(device_id,step))")
    c.execute("CREATE TABLE IF NOT EXISTS onboarding_checks(device_id INTEGER NOT NULL,check_id TEXT NOT NULL,grp TEXT NOT NULL,state TEXT NOT NULL,level TEXT NOT NULL,"
              "detail TEXT NOT NULL DEFAULT '',at INTEGER NOT NULL,PRIMARY KEY(device_id,check_id))")
    c.execute("CREATE TABLE IF NOT EXISTS onboarding_devices(device_id INTEGER PRIMARY KEY,batch_id TEXT NOT NULL DEFAULT '',created_by TEXT NOT NULL,created_at INTEGER NOT NULL,"
              "features TEXT NOT NULL DEFAULT '{}')")


# Fortschritt und Meldungen

def set_step(c, device_id, step, state, detail=""):
    """Schreibt einen Schritt; "ok" wird nie von einem späteren "running" überschrieben (wiederholte Meldungen sind harmlos)."""
    if step not in STEP_IDS or state not in STEP_STATES:
        return
    old = c.execute("SELECT state FROM onboarding_steps WHERE device_id=? AND step=?", (device_id, step)).fetchone()
    if old and old["state"] in ("ok", "skipped") and state == "running":
        return
    c.execute("INSERT OR REPLACE INTO onboarding_steps(device_id,step,state,detail,at) VALUES(?,?,?,?,?)", (device_id, step, state, detail[:240], now()))


def reset_progress(c, device_id):
    c.execute("DELETE FROM onboarding_steps WHERE device_id=?", (device_id,))
    c.execute("DELETE FROM onboarding_checks WHERE device_id=?", (device_id,))


def clean_detail(value):
    return value if isinstance(value, str) and DETAIL.fullmatch(value) else ""


def store_report(connect, print_, data):
    """Meldung des Clients zu Einrichtung und Funktionsprüfung über mTLS. Gerät und Berechtigung stammen allein aus dem Zertifikat."""
    if not isinstance(data, dict):
        return 400, {"error": "Meldung ungültig"}
    steps, checks = data.get("steps", []), data.get("checks", [])
    if not isinstance(steps, list) or not isinstance(checks, list) or len(steps) > len(STEP_IDS) or len(checks) > MAX_CHECKS:
        return 400, {"error": "Meldung ungültig"}
    with connect() as c:
        try:
            device_id = certlife.authenticate(c, print_, "agent")
        except certlife.Refused as refused:
            return refused.status, {"error": "Zertifikat ist nicht (mehr) zugelassen"}
        for step in steps:
            if isinstance(step, dict) and step.get("id") in STEP_IDS and step.get("state") in STEP_STATES:
                set_step(c, device_id, step["id"], step["state"], clean_detail(step.get("detail")))
        if checks:
            c.execute("DELETE FROM onboarding_checks WHERE device_id=?", (device_id,))
        for check in checks:
            if not (isinstance(check, dict) and isinstance(check.get("id"), str) and CHECK_ID.fullmatch(check["id"]) and check.get("state") in CHECK_STATES
                    and check.get("level") in CHECK_LEVELS and check.get("group") in CHECK_GROUPS):
                continue
            c.execute("INSERT OR REPLACE INTO onboarding_checks(device_id,check_id,grp,state,level,detail,at) VALUES(?,?,?,?,?,?,?)",
                      (device_id, check["id"], check["group"], check["state"], check["level"], clean_detail(check.get("detail")), now()))
    return 200, {"ok": True}


def note_enrolled(c, device_id):
    """Vom Server selbst beobachtet: Code eingelöst und Zertifikat ausgestellt."""
    reset_progress(c, device_id)
    set_step(c, device_id, "code", "ok")
    set_step(c, device_id, "cert", "ok")


def note_heartbeat(c, device_id):
    """Erste authentifizierte Meldung über mTLS: die Verbindung steht tatsächlich."""
    if not c.execute("SELECT 1 FROM onboarding_steps WHERE device_id=? AND step='mtls' AND state='ok'", (device_id,)).fetchone() \
            and c.execute("SELECT 1 FROM onboarding_steps WHERE device_id=? AND step='cert'", (device_id,)).fetchone():
        set_step(c, device_id, "mtls", "ok")


def steps_of(c, device_id):
    have = {r["step"]: r for r in c.execute("SELECT * FROM onboarding_steps WHERE device_id=?", (device_id,))}
    return [{"id": s, "label": STEP_LABELS[s], "state": have[s]["state"] if s in have else "pending", "detail": have[s]["detail"] if s in have else "",
             "at": have[s]["at"] if s in have else None} for s in STEP_IDS]


# Zustand eines Geräts in der Einrichtung

def device_state(c, device_id, host, at=None):
    """vorbereitet, code_aktiv, code_abgelaufen, einrichtung, fehler, eingerichtet, getrennt, gesperrt - aus gespeicherten Tatsachen abgeleitet."""
    at = at or now()
    agent = c.execute("SELECT status,last_seen_at FROM agents WHERE device_id=?", (device_id,)).fetchone()
    if agent:
        if agent["status"] != "active":
            return "gesperrt"
        steps = {r["step"]: r["state"] for r in c.execute("SELECT step,state FROM onboarding_steps WHERE device_id=?", (device_id,))}
        if "error" in steps.values():
            return "fehler"
        if steps.get("verify") == "ok" or (not steps and agent["last_seen_at"]):
            return "eingerichtet"
        return "einrichtung"
    token = c.execute("SELECT expires_at FROM enrollment_tokens WHERE device_id=? AND used_at IS NULL ORDER BY expires_at DESC LIMIT 1", (device_id,)).fetchone()
    if token:
        return "code_aktiv" if token["expires_at"] > at else "code_abgelaufen"
    return "vorbereitet"


def overview(c, room_id=None):
    """Alle Geräte, die in der Einrichtung sind oder waren (vorbereitet, Code, Registrierung) - ohne Codes."""
    rows = c.execute("SELECT d.id,d.name,d.host,d.room_id,r.name AS room_name FROM devices d LEFT JOIN rooms r ON r.id=d.room_id WHERE d.host LIKE 'pending-%' "
                     "OR EXISTS(SELECT 1 FROM onboarding_devices o WHERE o.device_id=d.id) OR EXISTS(SELECT 1 FROM onboarding_steps s WHERE s.device_id=d.id) "
                     "ORDER BY r.name,d.name").fetchall()
    items = []
    for row in rows:
        if room_id is not None and row["room_id"] != room_id:
            continue
        state = device_state(c, row["id"], row["host"])
        token = c.execute("SELECT expires_at FROM enrollment_tokens WHERE device_id=? AND used_at IS NULL ORDER BY expires_at DESC LIMIT 1", (row["id"],)).fetchone()
        steps = steps_of(c, row["id"])
        items.append({"device_id": row["id"], "name": row["name"], "room_id": row["room_id"], "room": row["room_name"] or "",
                      "address": "" if row["host"].startswith("pending-") else row["host"], "state": state,
                      "code_expires_at": token["expires_at"] if token and state == "code_aktiv" else None,
                      "steps": steps, "done": sum(1 for s in steps if s["state"] in ("ok", "skipped")), "total": len(steps)})
    return items


def summary(items):
    groups = {}
    for item in items:
        g = groups.setdefault(item["room"] or "Ohne Raum", {"room": item["room"] or "Ohne Raum", "prepared": 0, "done": 0, "running": 0, "pending": 0, "error": 0})
        g["prepared"] += 1
        key = {"eingerichtet": "done", "einrichtung": "running", "fehler": "error"}.get(item["state"], "pending")
        g[key] += 1
    return sorted(groups.values(), key=lambda g: g["room"])


# Diagnose und Reparatur

CHECK_FEATURE = {"auto_updates": "auto_update", "screen_share": "screen", "remote_control": "control", "sftp": "files", "lesson_dir": "files",
                 "handin_dir": "files", "sync_service": "files", "maintenance": "maintenance", "internet_lock": "internet"}


def diagnosis(c, device_id, latest_version=None, at=None):
    """Probleme eines Geräts aus Server-Beobachtung und der letzten Clientmeldung. Jedes Problem nennt eine zulässige Reparatur."""
    at = at or now()
    problems = []

    def add(code, level, text, repair):
        problems.append({"code": code, "level": level, "text": text, "repair": repair})
    dev = c.execute("SELECT host,enabled FROM devices WHERE id=?", (device_id,)).fetchone()
    agent = c.execute("SELECT * FROM agents WHERE device_id=?", (device_id,)).fetchone()
    if not dev:
        return {"problems": [], "known": False}
    if not agent:
        add("not_registered", "error", "Das Gerät ist noch nicht registriert.", "code")
        return {"problems": problems, "known": True}
    if agent["status"] != "active":
        add("revoked", "error", "Die Registrierung wurde gesperrt.", "reenroll")
    if agent["duplicate_at"]:
        add("duplicate_identity", "error", "Zwei Geräte verwenden dieselbe Geräteidentität (geklontes Image?).", "reenroll")
    seen = agent["last_seen_at"]
    if not seen or at - seen > 600:
        add("unreachable", "error", "Der Agent hat sich seit über 10 Minuten nicht gemeldet.", "client_repair")
    elif at - seen > 90:
        add("flaky", "needs", "Der Agent meldet sich verzögert.", "recheck")
    caps = json.loads(agent["capabilities"] or "[]")
    report = json.loads(agent["report"] or "{}")
    if agent["version"] and latest_version and tuple(int(x) for x in agent["version"].split(".")) < tuple(int(x) for x in latest_version.split(".")):
        add("outdated", "needs", f"Agentenversion {agent['version']} ist älter als die freigegebene {latest_version}.", "update")
    if report.get("graphical") is None and seen:
        add("old_agent", "needs", "Der Agent liefert noch keine Sitzungsdaten (veraltet oder Sitzungs-Agent fehlt).", "update")
    try:
        features = json.loads(agent["features"] or "{}")
    except ValueError:
        features = {}
    for row in c.execute("SELECT * FROM onboarding_checks WHERE device_id=? AND state IN ('error','needs')", (device_id,)):
        if features.get(CHECK_FEATURE.get(row["check_id"])) is False:
            continue  # bewusst nicht aktivierte Funktion: kein Fehler, die Funktionsprüfung zeigt sie als "Nicht aktiviert"
        add("check_" + row["check_id"], row["state"], row["detail"] or "Prüfung nicht bestanden", "client_repair")
    if "agent" in {r["step"] for r in c.execute("SELECT step FROM onboarding_steps WHERE device_id=? AND state='error'", (device_id,))}:
        add("install_incomplete", "error", "Die Einrichtung ist nicht vollständig abgeschlossen.", "client_repair")
    return {"problems": problems, "known": True, "capabilities": caps}


def checks_of(c, device_id, features=None):
    """Prüfungen für Schritt 5: Clientmeldung mit Server-Beobachtung. Fehlt eine Meldung, bleibt die Prüfung "ungeprüft" - nie grün."""
    rows = {r["check_id"]: dict(r) for r in c.execute("SELECT * FROM onboarding_checks WHERE device_id=?", (device_id,))}
    agent = c.execute("SELECT last_seen_at,version,report,features,capabilities FROM agents WHERE device_id=?", (device_id,)).fetchone()
    at = now()
    out = []

    def item(cid, group, label, state, level, detail=""):
        out.append({"id": cid, "group": group, "label": label, "state": state, "level": level, "detail": detail})

    def client(cid, group, label, feature=None, off_detail="Nicht aktiviert"):
        if feature and features is not None and features.get(feature) is False:
            return item(cid, group, label, "off", "untested", off_detail)
        row = rows.get(cid)
        if not row:
            return item(cid, group, label, "needs", "untested", "Noch nicht vom Client gemeldet")
        item(cid, group, label, row["state"], row["level"], row["detail"])
    seen = agent["last_seen_at"] if agent else None
    live = bool(seen and at - seen <= 90)
    report = json.loads(agent["report"] or "{}") if agent else {}
    client("device_cert", "system", "Gerätezertifikat")
    item("management", "system", "Managementverbindung", "ok" if live else ("error" if seen else "needs"), "reachable" if live else "untested",
         "Letzte Meldung vor %d Sekunden" % (at - seen) if seen else "Noch keine Meldung")
    client("agent_service", "system", "Agentendienst")
    client("auto_updates", "system", "Automatische Updates", "auto_update")
    graphical = report.get("graphical")
    if graphical is True:
        item("user_detect", "teaching", "Benutzererkennung", "ok", "functional", "Angemeldeter Benutzer wird gemeldet")
    elif graphical is False:
        item("user_detect", "teaching", "Benutzererkennung", "needs", "installed", "Der Sitzungsdienst wird nach der nächsten Anmeldung des Schülers verfügbar.")
    else:
        item("user_detect", "teaching", "Benutzererkennung", "needs", "untested", "Der Sitzungsdienst wird nach der nächsten Anmeldung des Schülers verfügbar.")
    client("screen_share", "teaching", "Bildschirmübertragung", "screen")
    client("remote_control", "teaching", "Fernsteuerung verfügbar", "control")
    client("screen_lock", "teaching", "Bildschirmsteuerung")
    client("messages", "teaching", "Nachrichtenfunktion")
    client("sftp", "files", "SFTP-Verbindung", "files")
    client("lesson_dir", "files", "Unterrichtsverzeichnis", "files")
    client("handin_dir", "files", "Abgabeverzeichnis", "files")
    client("sync_service", "files", "Synchronisationsdienst", "files")
    client("maintenance", "admin", "Wartungszugang", "maintenance")
    client("internet_lock", "admin", "Internetsperre vorbereitet", "internet")
    client("profile_reset", "admin", "Profilreset-Kompatibilität")
    return out


# Voraussetzungen des Servers

def run(args, timeout=10, **kw):
    return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout, **kw)


def cert_end(path):
    """(Ablaufzeit Unix, noch gültig) eines PEM-Zertifikats über openssl; None, wenn nicht lesbar."""
    done = run(["openssl", "x509", "-noout", "-enddate", "-in", str(path)])
    match = re.search(r"notAfter=(.+)", done.stdout) if done.returncode == 0 else None
    if not match:
        return None
    from email.utils import parsedate_to_datetime
    try:
        stamp = int(parsedate_to_datetime(match.group(1).replace(" GMT", " +0000")).timestamp())
    except (TypeError, ValueError):
        return None
    return stamp, stamp > now()


def cert_names_ok(path, names):
    done = run(["openssl", "x509", "-noout", "-text", "-in", str(path)])
    if done.returncode != 0:
        return None
    text = done.stdout
    return [n for n in names if (f"IP Address:{n}" not in text and f"DNS:{n}" not in text)]


def spki_sha256(pem):
    return school.spki_sha256(pem)


def port_open(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def trust_keys(dirs):
    """Öffentliche Update-Schlüssel (*.pub) aus den Vertrauensverzeichnissen; gleiche Dateinamen zählen einmal."""
    found = {}
    for directory in dirs:
        if Path(directory).is_dir():
            for pub in sorted(Path(directory).glob("*.pub")):
                found.setdefault(pub.name, pub)
    return [found[k] for k in sorted(found)]


def verify_package(pkg_path, trust_dirs):
    """True, wenn die Signatur des Pakets zu einem Schlüssel in trust_dirs passt (openssl dgst -verify). Prüft die Datei, nicht eine mitgelieferte Prüfsumme."""
    sig = Path(str(pkg_path) + ".sig")
    if not sig.is_file():
        return False, "keine Signaturdatei"
    for pub in trust_keys(trust_dirs):
        if run(["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature", str(sig), str(pkg_path)]).returncode == 0:
            return True, pub.stem
    return False, "Signatur passt zu keinem vertrauten Schlüssel"


def preflight(ctx):
    """Voraussetzungen vor einer Registrierung. ctx: version, agent_cfg, tls_cert, https_port, client_dir, package (Info oder None), trust_dirs, agent_pki,
    transfer_key, maintenance_key, networks, agent_package. Jede Zeile ist eine echte Prüfung; "blocking" trennt Pflicht von optional."""
    out = []

    def add(cid, label, state, detail, solution="", blocking=True):
        out.append({"id": cid, "label": label, "state": state, "detail": detail, "solution": solution, "blocking": blocking})
    cfg = ctx.get("agent_cfg") or {}
    add("management", "Managementserver erreichbar", "ok", "Das Dashboard hat diese Anfrage beantwortet.")
    if not cfg:
        add("agent_service", "Agentendienst aktiv", "error", "Die Agentenregistrierung ist nicht eingerichtet (agent.json fehlt oder ist nicht aktiviert).",
            "Auf dem Managementserver: sudo bash /opt/schullinux/scripts/update.sh ausführen oder /etc/schullinux/agent.json mit \"enabled\": true anlegen (deployment/README.md).")
    else:
        port, bind = int(cfg.get("port", 8444)), cfg.get("bind", "127.0.0.1")
        host = "127.0.0.1" if bind in ("0.0.0.0", "", "::") else bind
        if port_open(host, port):
            add("agent_service", "Agentendienst aktiv", "ok", f"Port {port} nimmt Verbindungen an.")
        else:
            add("agent_service", "Agentendienst aktiv", "error", f"Port {port} antwortet nicht.", "Auf dem Managementserver: sudo systemctl restart schullinux; danach journalctl -u schullinux.")
    names = cfg.get("server_names") or []
    bad = [n for n in names if n in ("localhost", "127.0.0.1", "::1")]
    if not names:
        add("server_address", "Erreichbare Serveradresse", "error", "Keine Serveradresse in der Agentenkonfiguration.", "server_names in /etc/schullinux/agent.json setzen.")
    elif bad:
        add("server_address", "Erreichbare Serveradresse", "error", "Die Adresse " + ", ".join(bad) + " ist von Clients aus nicht erreichbar.", "Die IP-Adresse oder den Namen des Servers im Schulnetz eintragen.")
    else:
        add("server_address", "Erreichbare Serveradresse", "ok", ", ".join(names))
    tls = Path(ctx["tls_cert"])
    end = cert_end(tls) if tls.is_file() else None
    if not end:
        add("tls", "Serverzertifikat verfügbar", "error", "Das Webzertifikat ist nicht lesbar.", "Pfad SCHULLINUX_TLS_CERT und Leserechte des Dienstes prüfen.")
    else:
        stamp, valid = end
        days = (stamp - now()) // 86400
        if not valid:
            add("tls_validity", "Zertifikatsgültigkeit", "error", "Das Webzertifikat ist abgelaufen.", "Neues Zertifikat ausstellen; danach eine neue Schulkonfiguration exportieren (docs/ONBOARDING.md).")
        elif days < 30:
            add("tls_validity", "Zertifikatsgültigkeit", "needs", f"Das Webzertifikat läuft in {days} Tagen ab.", "Rechtzeitig erneuern; Clients mit gespeicherter Schulkonfiguration prüfen den Schlüssel, nicht das Ablaufdatum.", blocking=False)
        else:
            add("tls_validity", "Zertifikatsgültigkeit", "ok", f"Noch {days} Tage gültig.")
        add("tls", "Serverzertifikat verfügbar", "ok", "Zertifikat gelesen.")
    agent_cert = Path(ctx.get("agent_pki", "")) / "server.crt"
    if cfg and agent_cert.is_file():
        end = cert_end(agent_cert)
        missing = cert_names_ok(agent_cert, names) if names else []
        if not end or not end[1]:
            add("agent_cert", "Zertifikat des Agentenkanals", "error", "Das Agentenzertifikat ist abgelaufen oder nicht lesbar.", "Dienst neu starten; das Zertifikat wird erneuert.")
        elif missing:
            add("agent_cert", "Zertifikat des Agentenkanals", "error", "Es enthält nicht: " + ", ".join(missing), "Dienst neu starten; das Zertifikat wird mit den Namen aus agent.json neu ausgestellt.")
        else:
            add("agent_cert", "Zertifikat des Agentenkanals", "ok", "Gültig und passend zu den Serveradressen.")
    elif cfg:
        add("agent_cert", "Zertifikat des Agentenkanals", "error", "Noch nicht ausgestellt.", "Dienst einmal starten (sudo systemctl restart schullinux).")
    pkg = ctx.get("package")
    if not pkg:
        add("package", "Installationspaket vorhanden", "error", "Auf dem Server liegt kein Client-Paket.", "agent-packages/client/ muss schullinux-client_<Version>_all.deb mit .sig enthalten (nach sudo schullinux-update vorhanden).")
    else:
        add("package", "Installationspaket vorhanden", "ok", f"{pkg['file']} ({pkg['size'] // 1024} KiB)")
        path = Path(ctx["client_dir"]) / pkg["file"]
        ok, detail = verify_package(path, ctx["trust_dirs"])
        if ok:
            add("package_signature", "Paketsignatur gültig", "ok", "Signatur geprüft mit Schlüssel " + detail + ".")
        else:
            add("package_signature", "Paketsignatur gültig", "error", detail, "Paket neu beziehen (schullinux-update); eine Datei ohne gültige Signatur wird nicht angeboten.")
        version = re.search(r"_(\d+\.\d+\.\d+)_", pkg["file"])
        if version and version.group(1) != ctx["version"]:
            add("package_version", "Versionskompatibilität", "needs", f"Das Paket ist {version.group(1)}, der Server {ctx['version']}.", "Mit sudo schullinux-update das passende Paket installieren.", blocking=False)
        else:
            add("package_version", "Versionskompatibilität", "ok", "Paket und Server haben dieselbe Version.")
    keys = trust_keys(ctx["trust_dirs"])
    add("public_keys", "Öffentliche Prüfschlüssel", "ok" if keys else "error", f"{len(keys)} Schlüssel für Agentenupdates." if keys else "Kein Update-Schlüssel hinterlegt.",
        "" if keys else "deployment/trust/*.pub fehlt; Installation vom Release erneuern.")
    add("auto_updates", "Automatische Updates verfügbar", "ok" if ctx.get("agent_package") else "needs",
        ("Freigegebenes Agent-Paket " + ctx["agent_package"]) if ctx.get("agent_package") else "Noch kein freigegebenes Agent-Paket; automatische Updates erst nach Freigabe möglich.",
        "" if ctx.get("agent_package") else "Agent und Updates → Pakete: Paket prüfen und freigeben.", blocking=False)
    add("files", "Dateiverwaltung", "ok" if ctx.get("transfer_key") else "needs", "Transferschlüssel vorhanden." if ctx.get("transfer_key") else "Kein Transferschlüssel auf dem Server.",
        "" if ctx.get("transfer_key") else "Auf dem Managementserver: sudo bash /opt/schullinux/deployment/server/transfer-key.sh", blocking=False)
    add("maintenance", "Wartungsfunktionen", "ok" if ctx.get("maintenance_key") else "needs", "Wartungsschlüssel vorhanden." if ctx.get("maintenance_key") else "Kein Wartungsschlüssel auf dem Server.",
        "" if ctx.get("maintenance_key") else "Auf dem Managementserver: sudo bash /opt/schullinux/deployment/server/maintenance-key.sh", blocking=False)
    add("networks", "Schulnetzwerke", "ok" if ctx.get("networks") else "needs", ", ".join(ctx["networks"]) if ctx.get("networks") else "Kein Schulnetz hinterlegt; die Internetsperre kann nicht eingerichtet werden.",
        "" if ctx.get("networks") else "Internet → Schulnetze: mindestens ein Netz eintragen.", blocking=False)
    return {"checks": out, "ready": not any(x["blocking"] and x["state"] == "error" for x in out)}


# Schulkonfiguration (öffentlich)

def canonical(value):
    return school.canonical(value)


def build_school_config(ctx, at=None):
    """Öffentliche, signierte Angaben für Clients. Nichts Geheimes: Serveradressen, Ports, Schlüssel-Pins, CA-Zertifikat, Prüfschlüssel."""
    at = at or now()
    cfg = ctx.get("agent_cfg") or {}
    names = cfg.get("server_names") or []
    ca = Path(ctx["agent_pki"]) / "ca.crt"
    if not names or not ca.is_file() or not Path(ctx["tls_cert"]).is_file():
        raise ValueError("Die Schulkonfiguration kann nicht erstellt werden: Agentenregistrierung oder Zertifikat fehlt")
    tls_pem = re.search(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", Path(ctx["tls_cert"]).read_text(), re.S)
    if not tls_pem:
        raise ValueError("Webzertifikat nicht lesbar")
    der = ssl.PEM_cert_to_DER_cert(tls_pem.group(0))
    ca_pem = ca.read_text()
    keys = [{"id": p.stem, "public_key_pem": p.read_text()} for p in trust_keys(ctx["trust_dirs"])]
    config = {"format": CONFIG_FORMAT, "server": {"names": names, "https_port": ctx["https_port"], "agent_port": int(cfg.get("port", 8444)),
              "tls_sha256": hashlib.sha256(der).hexdigest(), "tls_spki_sha256": spki_sha256(tls_pem.group(0))},
              "agent_ca_pem": ca_pem, "agent_ca_sha256": hashlib.sha256(ssl.PEM_cert_to_DER_cert(ca_pem)).hexdigest(),
              "update_keys": keys, "server_version": ctx["version"], "issued_at": at, "not_after": at + CONFIG_DAYS * 86400}
    config["config_id"] = hashlib.sha256(canonical({k: v for k, v in config.items() if k not in ("issued_at", "not_after")})).hexdigest()[:16]
    key = Path(ctx["agent_pki"]) / "ca.key"
    with tempfile.TemporaryDirectory() as work:
        payload = Path(work, "p")
        payload.write_bytes(canonical(config))
        done = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key), str(payload)], capture_output=True, timeout=10)
    if done.returncode != 0:
        raise ValueError("Die Schulkonfiguration konnte nicht signiert werden")
    return {"config": config, "signature": base64.b64encode(done.stdout).decode(), "signature_algorithm": "ecdsa-sha256", "signer": "agent-ca"}


def verify_school_config(document, at=None):
    """Prüfung wie auf dem Client (dieselbe Datei client/schullinux_school.py): beweist Unversehrtheit, nicht Herkunft (docs/ONBOARDING.md)."""
    return school.verify(document, at)


def personal_package(raw, document, code, stamp):
    """Das Installationspaket mit den Angaben dieses Servers und dem Registrierungscode: Die Installation richtet den Computer ohne weitere Eingaben ein.
    Ergänzt wird nur die Datei /etc/schullinux/autosetup.json (nur root lesbar); die Version erhält einen Zusatz, damit sich ein neu geladenes
    Paket über ein bereits installiertes installieren lässt. ValueError, wenn das Paket die automatische Einrichtung nicht kann."""
    members, offset = [], 8
    while offset + 60 <= len(raw):
        name, size = raw[offset:offset + 16].decode().strip().rstrip("/"), int(raw[offset + 48:offset + 58])
        members.append((name, raw[offset + 60:offset + 60 + size]))
        offset += 60 + size + size % 2
    parts = dict(members)

    def rewrite(data, change, extra=()):
        out = io.BytesIO()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as source, tarfile.open(fileobj=out, mode="w:gz", format=tarfile.GNU_FORMAT) as target:
            for info in source.getmembers():
                content = source.extractfile(info).read() if info.isfile() else None
                if content is not None:
                    content = change(info.name, content)
                    info.size = len(content)
                target.addfile(info, None if content is None else io.BytesIO(content))
            for info, content in extra:
                target.addfile(info, None if content is None else io.BytesIO(content))
        return out.getvalue()

    def entry(name, content, mode):
        info = tarfile.TarInfo(name)
        info.type, info.size, info.mode = (tarfile.DIRTYPE if content is None else tarfile.REGTYPE), len(content or b""), mode
        info.uname = info.gname = "root"
        return info, content

    with tarfile.open(fileobj=io.BytesIO(parts["control.tar.gz"]), mode="r:gz") as control:
        if "./postinst" not in control.getnames():
            raise ValueError("Das Installationspaket auf dem Server ist veraltet und kann sich nicht selbst einrichten: Paket neu bauen")
    control = rewrite(parts["control.tar.gz"], lambda name, content: re.sub(rb"(?m)^(Version: [^\n]+)$", rb"\1+setup%d" % stamp, content) if name == "./control" else content)
    settings = json.dumps({"config": document, "code": code}).encode()
    data = rewrite(parts["data.tar.gz"], lambda name, content: content,
                   [entry("./etc", None, 0o755), entry("./etc/schullinux", None, 0o755), entry("./etc/schullinux/autosetup.json", settings, 0o600)])
    out = b"!<arch>\n"
    for name, content in (("debian-binary", parts["debian-binary"]), ("control.tar.gz", control), ("data.tar.gz", data)):
        out += f"{name + '/':<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(content):<10}`\n".encode() + content + (b"\n" if len(content) % 2 else b"")
    return out


def public_info(ctx):
    """Alles, was die öffentliche Seite /setup zeigen darf: Version, Paket, Server, Prüfhinweise. Keine Gerätelisten, Codes, Schlüssel oder Benutzer."""
    pkg = ctx.get("package")
    names = (ctx.get("agent_cfg") or {}).get("server_names") or []
    return {"version": ctx["version"], "server": names[0] if names else "", "https_port": ctx["https_port"],
            "package": None if not pkg else {"file": pkg["file"], "url": pkg["url"], "size": pkg["size"], "sha256": pkg["sha256"],
                                             "signature": pkg.get("signature"), "version": (re.search(r"_(\d+\.\d+\.\d+)_", pkg["file"]) or [None, ""])[1]},
            "requirements": {"os": "Xubuntu 22.04 oder neuer (auch Ubuntu, Debian 12, Linux Mint 21, Zorin 16), X11-Sitzung", "disk": "mindestens 200 MB frei unter /var", "ram": "4 GB empfohlen"},
            "school_config": "/setup/school-config.json", "trust_hint": "docs/ONBOARDING.md"}
