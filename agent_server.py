"""SchulLinux-Agent: Zertifikate, Registrierung und mTLS-Empfang (Protokoll 1, docs/AGENT_PROTOCOL.md).

Ohne agent.json mit "enabled": true ist alles abgeschaltet: kein Port, keine Registrierung.
Die Identität eines Clients ist allein der Fingerabdruck seines Zertifikats in der Tabelle agents;
Angaben aus dem Zertifikatsantrag oder aus Meldungen ordnen nie ein Gerät zu.
"""
import agent_update, certlife, onboarding
import hashlib, ipaddress, json, logging, os, re, secrets, select, socket, ssl, subprocess, sys, tempfile, threading, time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOG = logging.getLogger("schullinux.agent")
SERVER_VERSION = "0.0.0"  # setzt app.py; maßgeblich für die Kompatibilitätsprüfung der Agent-Pakete
CFG = Path(os.getenv("SCHULLINUX_AGENT_CONFIG", "/etc/schullinux/agent.json"))
CERT_CAPABILITY = certlife.CAPABILITY
PROTOCOL, INTERVAL, ONLINE_AFTER, TOKEN_TTL = 1, 30, 90, 15 * 60  # Registrierungscodes gelten 15 Minuten
OFFLINE_AFTER = 600  # Sekunden ohne Meldung, ab denen ein Gerät als offline gilt (Benutzeranzeige)
LONG_POLL, COMMAND_TTL = 25, 120  # Sekunden: Warten auf Aufträge, Gültigkeit eines Auftrags
CHANGED = threading.Condition()  # neuer Auftrag oder neue Rückmeldung (wartende Lehrkraft-Anfragen)
WAKE, WAKE_LOCK = {}, threading.Lock()  # Gerät -> Ereignis, auf das die offene Meldung dieses Geräts wartet
WAKE_HOOKS = []  # Weckrufe für die asynchrone Ereignisschleife (agent_async)
POLL_FALLBACK = 5  # Sekunden: Sicherheitsabfrage für rein zeitgesteuerte Änderungen; alles andere weckt über notify()
MAX_BODY, MAX_CONNECTIONS, DAYS_CA, DAYS_LEAF = 32768, 256, 3650, 825
LIVE_LEASE, LIVE_MAX, LIVE_ANSWER, LIVE_PER_DEVICE, MAX_SDP = 45, 600, 20, 2, 20000  # Sekunden; Größe in Zeichen
LIVE_MODES, PREVIEWS_PER_USER = ("ansehen", "vorschau", "steuern"), 4
# LIVE_PER_DEVICE: Vorschauen für sich, Einzelansichten und Steuerungen zusammen.
CONTROL_LEASE, CONTROL_MAX, CONTROL_RENEW = 20, 300, 5  # Fernsteuerung (docs/REMOTE_CONTROL.md)
DEADLINE, PER_ADDRESS = 15, 4  # Sekunden je Verbindung insgesamt, gleichzeitige Verbindungen je Client
# DER-Anfang eines öffentlichen EC-P-256-Schlüssels (SubjectPublicKeyInfo).
P256 = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
SERVER_NAME = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
CAPABILITY = re.compile(r"[a-z][a-z0-9-]{0,39}(/[0-9]{1,2})?")  # 0.17.0: Versionssuffix (cert-renew/1, exam-close/1)
PKI_LOCK = threading.Lock()
# Aufträge (docs/AGENT_JOBS.md)
DELIVER_TIMEOUT, RUNNING_TIMEOUT, JOB_TTL, KEEP_FINISHED = 90, 600, 120, 7 * 86400
MAX_OPEN_DEVICE, MAX_OPEN_TOTAL, OUTAGE_GAP, COMPLETION_WINDOW = 5, 2000, 60, 600
OPEN = ("pending", "delivered", "running")
STATUSES = ("pending", "delivered", "running", "success", "failed", "expired", "cancelled", "unknown")
CONTROL_MODES = ("agent-first", "agent-only", "legacy")
DEFAULT_APPS = [("firefox", "Firefox"), ("libreoffice-writer", "LibreOffice Writer"), ("libreoffice-calc", "LibreOffice Calc"),
                ("libreoffice-impress", "LibreOffice Impress"), ("thunar", "Dateimanager (Thunar)"), ("geany", "Geany")]
# Aktion -> (Fähigkeit des Agenten, Klasse)
JOB_ACTIONS = {"screen-lock": ("screen-lock", "screen"), "screen-unlock": ("screen-lock", "screen"),
               "input-lock": ("input-lock", "input"), "input-unlock": ("input-lock", "input"),
               "message": ("message", None), "launch": ("launch", None), "open-url": ("open-url", None),
               "user-info": ("user-info", None), "logout": ("logout", "power"), "reboot": ("reboot", "power"),
               "shutdown": ("shutdown", "power"), "screenshot": ("screenshot", None),
               "abgabe-abschluss": ("exam-close/1", None),  # 0.17.0: Abschluss-ID der Prüfung (exams_close)
               "abgabe-beginn": ("exam-start/1", None)}  # alte Abgaben vor einer Prüfung wegsichern (C17-026)
APP_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
CODE = re.compile(r"[a-z][a-z0-9-]{0,39}")
USER_NAME = re.compile(r"[A-Za-z0-9_.-]{1,32}")
HOST_NAME = re.compile(r"[A-Za-z0-9.-]{1,63}")


def clock():
    return time.time()


# Registrierungscode: 12 Zeichen aus 31 (ohne 0, 1, I, L, O): rund 59 Bit, kryptografisch zufällig, nur als SHA-256 gespeichert.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_FORMAT = re.compile(r"[A-HJKMNP-Z2-9]{4}-?[A-HJKMNP-Z2-9]{4}-?[A-HJKMNP-Z2-9]{4}")
ENROLL_LIMIT, ENROLL_WINDOW, ENROLL_LOCK = 60, 600, 60  # Erraten bleibt aussichtslos (59 Bit); die kurze Sperre begrenzt nur Verfügbarkeitsangriffe
ENROLL_FAILS, ENROLL_LOCKED = [], [0.0]
ENROLL_GUARD = threading.Lock()
# 0.15.1: Begrenzung je Adresse (nur wenn Nginx sie als X-Real-IP weiterreicht), gleichzeitiges Signieren, Protokollflut
ENROLL_ADDR_LIMIT, ENROLL_ADDR_LOCK, ENROLL_ADDR_MAX = 10, 300, 2048
ENROLL_ANY_LIMIT = 600  # Fehlversuche je ENROLL_WINDOW über alle Adressen: fängt Angreifer ab, die den Adressheader wechseln (Nginx ohne X-Real-IP) oder viele Adressen nutzen
ENROLL_ADDR = {}  # Adresse -> [Zeiten fehlgeschlagener Versuche]
ENROLL_SIGNING = threading.BoundedSemaphore(2)  # openssl-Prozesse gleichzeitig
ENROLL_AUDIT = [0.0, 0]  # Zeitpunkt des letzten Eintrags, Versuche seit dem
FEATURES = ("screen", "control", "files", "internet", "maintenance", "auto_update")
HOSTKEY = re.compile(r"(ssh-ed25519|ecdsa-sha2-nistp256|ssh-rsa) [A-Za-z0-9+/=]{20,800}")


class EnrollLocked(Exception):
    def __init__(self, wait):
        super().__init__("Zu viele fehlgeschlagene Registrierungsversuche")
        self.wait = wait


def new_code():
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))


def display_code(code):
    return f"{code[:4]}-{code[4:8]}-{code[8:]}"


def normalize_token(value):
    """Codes werden ohne Bindestriche und in Großbuchstaben verglichen; ältere Token (43 Zeichen) bleiben, wie sie sind."""
    if not isinstance(value, str):
        raise PermissionError("Registrierungscode ungültig")
    compact = re.sub(r"\s+", "-", value.strip().upper())
    if CODE_FORMAT.fullmatch(compact):
        return compact.replace("-", "")
    if not 20 <= len(value) <= 100:
        raise PermissionError("Registrierungscode ungültig")
    return value


def enroll_failed(address=None):
    with ENROLL_GUARD:
        now = time.monotonic()
        if address:
            # Mit bekannter Adresse sperrt zuerst die Adresse; die gemeinsame Grenze ist höher, sonst genügten wenige Geräte, um die Registrierung für alle zu sperren.
            if len(ENROLL_ADDR) >= ENROLL_ADDR_MAX and address not in ENROLL_ADDR:
                ENROLL_ADDR.pop(next(iter(ENROLL_ADDR)))  # Speicher begrenzen
            ENROLL_ADDR[address] = [x for x in ENROLL_ADDR.get(address, []) if x > now - ENROLL_ADDR_LOCK] + [now]
        ENROLL_FAILS[:] = [x for x in ENROLL_FAILS if x > now - ENROLL_WINDOW] + [now]
        if len(ENROLL_FAILS) >= (ENROLL_ANY_LIMIT if address else ENROLL_LIMIT):
            ENROLL_FAILS.clear()
            ENROLL_LOCKED[0] = now + ENROLL_LOCK


def enroll_wait(address=None):
    with ENROLL_GUARD:
        now = time.monotonic()
        left = ENROLL_LOCKED[0] - now
        if address and len(ENROLL_ADDR.get(address, [])) >= ENROLL_ADDR_LIMIT:
            left = max(left, ENROLL_ADDR[address][-1] + ENROLL_ADDR_LOCK - now)  # Eine Adresse sperrt nur sich selbst, nicht alle
        return int(left) + 1 if left > 0 else 0


def enroll_audit_due():
    """Fehlgeschlagene Versuche höchstens einmal je Sekunde ins Sicherheitsprotokoll (eine Flut füllt sonst die Datenbank).
    Rückgabe: Zahl der Versuche seit dem letzten Eintrag (mindestens 1) oder 0, wenn jetzt nicht protokolliert wird; unterdrückte Versuche gehen nicht verloren."""
    with ENROLL_GUARD:
        now = time.monotonic()
        ENROLL_AUDIT[1] += 1
        if now - ENROLL_AUDIT[0] < 1:
            return 0
        ENROLL_AUDIT[0], count, ENROLL_AUDIT[1] = now, ENROLL_AUDIT[1], 0
        return count


class JobRefused(Exception):
    """Auftrag wurde nicht angelegt; code und Meldung gehen ans Dashboard."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def config():
    """Geprüfte Konfiguration oder None (abgeschaltet)."""
    try:
        data = json.loads(CFG.read_text())
        names = data["server_names"]
        port = int(data.get("port", 8444))
        bind = str(data.get("bind", "0.0.0.0"))
        if data.get("enabled") is not True:
            return None
        if not (isinstance(names, list) and names and all(isinstance(n, str) and SERVER_NAME.fullmatch(n) for n in names)):
            raise ValueError("server_names")
        if not 1 <= port <= 65535:
            raise ValueError("port")
        ipaddress.ip_address(bind)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        LOG.warning("Agent-Konfiguration %s ungültig, Agent bleibt abgeschaltet: %s", CFG, error)
        return None
    engine = data.get("engine", "threads")
    if engine not in ("threads", "async"):
        LOG.warning("Agent-Konfiguration: engine %r unbekannt, es gilt threads", engine)
        engine = "threads"
    if engine == "async" and sys.version_info < (3, 11):
        LOG.warning("Agent-Konfiguration: engine async braucht Python 3.11 oder neuer, es gilt threads")
        engine = "threads"
    limits = {}
    for key, low, high in (("max_connections", 8, 4000), ("per_address", 1, 1000)):
        if key in data:
            if type(data[key]) is not int or not low <= data[key] <= high:
                LOG.warning("Agent-Konfiguration: %s muss eine ganze Zahl von %d bis %d sein; es gilt der Standard", key, low, high)
            else:
                limits[key] = data[key]
    for key in ("channel", "keepalive"):  # channel: persistenter Kanal (Standard an, nur engine async); keepalive: HTTP/1.1-Messvariante (Standard aus)
        if key in data:
            if type(data[key]) is not bool:
                LOG.warning("Agent-Konfiguration: %s muss true oder false sein; es gilt der Standard", key)
            else:
                limits[key] = data[key]
    return {"bind": bind, "port": port, "server_names": names, "engine": engine, **limits}


def openssl(*args, data=None):
    done = subprocess.run(["openssl", *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    if done.returncode != 0:
        raise RuntimeError("openssl fehlgeschlagen: " + done.stderr.decode(errors="replace")[-200:])
    return done.stdout


def new_key(path):
    openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(path))
    os.chmod(path, 0o600)


def extensions(path, lines):
    path.write_text("[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=unused\n[v3]\n" + "\n".join(lines) + "\n")


def sign(directory, csr, out, lines):
    with tempfile.TemporaryDirectory(dir=directory) as work:
        ext = Path(work) / "ext.cnf"
        extensions(ext, ["basicConstraints=critical,CA:FALSE", "keyUsage=critical,digitalSignature",
                         "subjectKeyIdentifier=hash", "authorityKeyIdentifier=keyid", *lines])
        openssl("x509", "-req", "-sha256", "-days", str(DAYS_LEAF), "-in", str(csr), "-CA", str(directory / "ca.crt"),
                "-CAkey", str(directory / "ca.key"), "-set_serial", str(secrets.randbits(63) + 1),
                "-extfile", str(ext), "-extensions", "v3", "-out", str(out))


def ensure_pki(data_dir, names):
    """CA einmalig anlegen; das Serverzertifikat neu ausstellen, wenn Namen oder Restlaufzeit nicht passen."""
    directory = Path(data_dir) / "agent-pki"
    with PKI_LOCK:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not (directory / "ca.crt").is_file():
            new_key(directory / "ca.key")
            cnf = directory / "ca.cnf"
            extensions(cnf, ["basicConstraints=critical,CA:TRUE", "keyUsage=critical,keyCertSign,cRLSign",
                             "subjectKeyIdentifier=hash"])
            openssl("req", "-x509", "-new", "-sha256", "-days", str(DAYS_CA), "-key", str(directory / "ca.key"),
                    "-subj", "/CN=SchulLinux Agent CA", "-config", str(cnf), "-extensions", "v3",
                    "-out", str(directory / "ca.crt.new"))
            (directory / "ca.crt.new").replace(directory / "ca.crt")
        marker, crt = directory / "server.names", directory / "server.crt"
        wanted = json.dumps(names)
        current = crt.is_file() and marker.is_file() and marker.read_text() == wanted
        if current:
            try:
                openssl("x509", "-in", str(crt), "-noout", "-checkend", str(30 * 86400))
            except RuntimeError:
                current = False
        if not current:
            san = []
            for name in names:
                try:
                    san.append(f"IP:{ipaddress.ip_address(name)}")
                except ValueError:
                    san.append(f"DNS:{name}")
            # Schlüssel und Zertifikat erst nach vollständigem Erfolg an ihre Stelle setzen: Scheitert openssl mittendrin, bleibt das
            # bisherige, zueinander passende Paar bestehen (sonst startet der Agentenport nach einem Neustart nicht mehr).
            new_key(directory / "server.key.new")
            openssl("req", "-new", "-key", str(directory / "server.key.new"), "-subj", "/CN=schullinux-agent-server",
                    "-out", str(directory / "server.csr"))
            sign(directory, directory / "server.csr", directory / "server.crt.new",
                 ["extendedKeyUsage=serverAuth", "subjectAltName=" + ",".join(san)])
            (directory / "server.key.new").replace(directory / "server.key")
            (directory / "server.crt.new").replace(crt)
            marker.write_text(wanted)
    return directory


def fingerprint(der):
    return hashlib.sha256(der).hexdigest()


def sign_client(data_dir, names, csr):
    """Zertifikat zu einem Antrag; nur EC-P-256-Schlüssel, Erweiterungen des Antrags werden nicht übernommen."""
    if not isinstance(csr, str) or len(csr) > 4000 or not csr.startswith("-----BEGIN CERTIFICATE REQUEST-----"):
        raise ValueError("Zertifikatsantrag ungültig")
    directory = ensure_pki(data_dir, names)
    with tempfile.TemporaryDirectory(dir=directory) as work:
        request, out = Path(work) / "client.csr", Path(work) / "client.crt"
        request.write_text(csr)
        try:
            openssl("req", "-in", str(request), "-noout", "-verify")
            public = openssl("req", "-in", str(request), "-noout", "-pubkey")
            der = openssl("pkey", "-pubin", "-outform", "DER", data=public)
        except RuntimeError:
            raise ValueError("Zertifikatsantrag ungültig")
        # Nur der Schlüssel selbst zählt; Textausgaben enthielten auch den frei wählbaren Antragsnamen.
        if not der.startswith(P256):
            raise ValueError("Zertifikatsantrag ungültig (erwartet EC P-256)")
        sign(directory, request, out, ["extendedKeyUsage=clientAuth"])
        certificate = out.read_text()
    return certificate, fingerprint(ssl.PEM_cert_to_DER_cert(certificate)), (directory / "ca.crt").read_text()


def migrate(c):
    c.execute("CREATE TABLE IF NOT EXISTS agents(device_id INTEGER PRIMARY KEY,certificate_fingerprint TEXT UNIQUE NOT NULL,"
              "enrolled_at INTEGER NOT NULL,last_seen_at INTEGER,version TEXT NOT NULL DEFAULT '',"
              "capabilities TEXT NOT NULL DEFAULT '[]',status TEXT NOT NULL DEFAULT 'active',report TEXT NOT NULL DEFAULT '{}')")
    if "report" not in {r[1] for r in c.execute("PRAGMA table_info(agents)")}:
        c.execute("ALTER TABLE agents ADD COLUMN report TEXT NOT NULL DEFAULT '{}'")
    c.execute("CREATE TABLE IF NOT EXISTS enrollment_tokens(token_hash TEXT PRIMARY KEY,device_id INTEGER NOT NULL,"
              "created_by TEXT NOT NULL,expires_at INTEGER NOT NULL,used_at INTEGER)")
    for table, column, definition in (("enrollment_tokens", "features", "TEXT NOT NULL DEFAULT '{}'"), ("enrollment_tokens", "created_at", "INTEGER"),
                                      ("agents", "features", "TEXT NOT NULL DEFAULT '{}'"), ("agents", "last_ip", "TEXT"), ("agents", "prev_ip", "TEXT"),
                                      ("agents", "ip_changed_at", "INTEGER"), ("agents", "duplicate_at", "INTEGER"), ("agents", "hostname", "TEXT")):
        if column not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    certlife.migrate(c)
    c.execute("CREATE TABLE IF NOT EXISTS device_hostkeys(device_id INTEGER NOT NULL,key TEXT NOT NULL,PRIMARY KEY(device_id,key))")
    # locked: zuletzt angeforderter Zustand, reported_*: vom Client gemeldet, command_*: noch offener Auftrag.
    c.execute("CREATE TABLE IF NOT EXISTS internet_lock_states(device_id INTEGER PRIMARY KEY,locked INTEGER,changed_at INTEGER,"
              "changed_by TEXT,reported_locked INTEGER,filter_running INTEGER,reported_at INTEGER,error TEXT NOT NULL DEFAULT '',"
              "command_id TEXT,command_domains TEXT,command_expires INTEGER)")
    # offer und answer (SDP, enthält Adressen) stehen nur bis zum Ende der Aushandlung bzw. der Sitzung drin.
    c.execute("CREATE TABLE IF NOT EXISTS live_sessions(id TEXT PRIMARY KEY,username TEXT NOT NULL,device_id INTEGER NOT NULL,"
              "mode TEXT NOT NULL,created_at INTEGER NOT NULL,renewed_at INTEGER NOT NULL,ended_at INTEGER,offer TEXT,"
              "answer TEXT,error TEXT NOT NULL DEFAULT '')")
    c.execute("CREATE TABLE IF NOT EXISTS agent_jobs(id TEXT PRIMARY KEY,batch_id TEXT NOT NULL,device_id INTEGER NOT NULL,"
              "action TEXT NOT NULL,params TEXT NOT NULL DEFAULT '{}',requested_by TEXT NOT NULL,created_at INTEGER NOT NULL,"
              "expires_at INTEGER NOT NULL,status TEXT NOT NULL,result TEXT NOT NULL DEFAULT '{}',error_code TEXT NOT NULL DEFAULT '',"
              "error TEXT NOT NULL DEFAULT '',delivered_at INTEGER,finished_at INTEGER,ack_at INTEGER,dispatched_at INTEGER)")
    if "dispatched_at" not in [r[1] for r in c.execute("PRAGMA table_info(agent_jobs)").fetchall()]:
        c.execute("ALTER TABLE agent_jobs ADD COLUMN dispatched_at INTEGER")
    c.execute("CREATE INDEX IF NOT EXISTS agent_jobs_device ON agent_jobs(device_id,status)")
    c.execute("CREATE INDEX IF NOT EXISTS agent_jobs_batch ON agent_jobs(batch_id)")
    c.execute("CREATE INDEX IF NOT EXISTS agent_jobs_state ON agent_jobs(status,finished_at)")
    agent_update.migrate(c)
    onboarding.ensure_schema(c)
    c.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL,updated_at INTEGER,updated_by TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS app_catalog(id TEXT PRIMARY KEY,name TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1)")
    c.executemany("INSERT OR IGNORE INTO app_catalog(id,name,enabled) VALUES(?,?,1)", DEFAULT_APPS)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_token(c, device_id, username, features=None):
    """Neuer Registrierungscode für ein Gerät; er ersetzt alle älteren dieses Geräts. Rückgabe: (Anzeigeform, Ablauf)."""
    code, now = new_code(), int(time.time())
    c.execute("DELETE FROM enrollment_tokens WHERE device_id=? OR expires_at<?", (device_id, now))
    c.execute("INSERT INTO enrollment_tokens(token_hash,device_id,created_by,expires_at,used_at,features,created_at) VALUES(?,?,?,?,NULL,?,?)",
              (token_hash(code), device_id, username, now + TOKEN_TTL, json.dumps(clean_features(features)), now))
    return display_code(code), now + TOKEN_TTL


def peek_code(connect, token, address=None):
    """Prüft einen Registrierungscode, ohne ihn zu verbrauchen (Download des Setup-Pakets). Rückgabe: Anzeigeform. Fehlversuche zählen wie bei der Registrierung."""
    wait = enroll_wait(address)
    if wait:
        raise EnrollLocked(wait)
    try:
        token = normalize_token(token)
    except PermissionError:
        enroll_failed(address)
        raise
    with connect() as c:
        row = c.execute("SELECT 1 FROM enrollment_tokens WHERE token_hash=? AND used_at IS NULL AND expires_at>?", (token_hash(token), int(time.time()))).fetchone()
    if not row:
        enroll_failed(address)
        raise PermissionError("Registrierungscode ungültig, abgelaufen oder bereits verwendet")
    return display_code(token)


def clean_features(value):
    """Gewählte Funktionen des Geräts; unbekannte Schlüssel fallen weg, fehlende gelten als aktiviert (außer Fernsteuerung)."""
    value = value if isinstance(value, dict) else {}
    return {k: (value[k] if type(value.get(k)) is bool else k != "control") for k in FEATURES}


def clean_hostkeys(value):
    return [k for k in (value if isinstance(value, list) else [])[:4] if isinstance(k, str) and HOSTKEY.fullmatch(k)]


def enroll(connect, data_dir, names, token, csr, hostname=None, hostkeys=None, address=None):
    """(device_id, Zertifikat, CA-Zertifikat). Der Code gilt genau einmal, höchstens 15 Minuten und nur für das vorgesehene Gerät."""
    wait = enroll_wait(address)
    if wait:
        raise EnrollLocked(wait)
    try:
        token = normalize_token(token)
    except PermissionError:
        enroll_failed(address)
        raise
    digest, now = token_hash(token), int(time.time())
    with connect() as c:
        claimed = c.execute("UPDATE enrollment_tokens SET used_at=? WHERE token_hash=? AND used_at IS NULL AND expires_at>?",
                            (now, digest, now)).rowcount
        row = c.execute("SELECT device_id,features FROM enrollment_tokens WHERE token_hash=?", (digest,)).fetchone()
    if not claimed:
        enroll_failed(address)
        raise PermissionError("Registrierungscode ungültig, abgelaufen oder bereits verwendet")
    try:
        with ENROLL_SIGNING:
            certificate, print_, ca = sign_client(data_dir, names, csr)
    except BaseException:
        with connect() as c:
            c.execute("UPDATE enrollment_tokens SET used_at=NULL WHERE token_hash=?", (digest,))
        raise
    device_id = row["device_id"]
    with connect() as c:
        # Während des Signierens kann das Gerät gelöscht oder der Code widerrufen worden sein.
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM enrollment_tokens WHERE token_hash=?", (digest,)).fetchone() \
                or not c.execute("SELECT 1 FROM devices WHERE id=? AND enabled=1", (device_id,)).fetchone():
            raise PermissionError("Registrierungscode ungültig, abgelaufen oder bereits verwendet")
        c.execute("INSERT OR REPLACE INTO agents(device_id,certificate_fingerprint,enrolled_at,features,hostname) VALUES(?,?,?,?,?)",
                  (device_id, print_, now, row["features"], hostname if isinstance(hostname, str) and HOST_NAME.fullmatch(hostname) else None))
        c.execute("DELETE FROM device_hostkeys WHERE device_id=?", (device_id,))
        c.executemany("INSERT OR IGNORE INTO device_hostkeys(device_id,key) VALUES(?,?)", [(device_id, k) for k in clean_hostkeys(hostkeys)])
        certlife.reenroll(c, device_id, print_, now)  # alle früheren Zertifikate des Geräts widerrufen; ID und Raum bleiben
    notify([device_id])  # offene Kanäle mit dem alten Zertifikat schließen
    return device_id, certificate, ca


def live_audit(c, username, action, device_id, mode, at=None):
    c.execute("INSERT INTO audit(at,username,action,targets,result) VALUES(?,?,?,?,?)",
              (datetime.fromtimestamp(at or time.time(), timezone.utc).isoformat(), username, action, json.dumps([device_id]), json.dumps({"mode": mode})))


def live_log(c, username, action, device_id, mode, at=None):
    """Einzelansicht und Fernsteuerung: Beginn und Ende. Vorschauen entstehen beim Scrollen von selbst und würden das Protokoll
    verdrängen: je Lehrkraft, Gerät und LIVE_MAX ein Eintrag "live_vorschau"."""
    if mode != "vorschau":
        return live_audit(c, username, action, device_id, mode, at)
    since = datetime.fromtimestamp(time.time() - LIVE_MAX, timezone.utc).isoformat()
    if action == "live_start" and not c.execute("SELECT 1 FROM audit WHERE action='live_vorschau' AND username=? AND "
                                                "targets=? AND at>?", (username, json.dumps([device_id]), since)).fetchone():
        live_audit(c, username, "live_vorschau", device_id, mode)


def limits(mode):
    """(Frist ohne Verlängerung, Höchstdauer) in Sekunden."""
    return (CONTROL_LEASE, CONTROL_MAX) if mode == "steuern" else (LIVE_LEASE, LIVE_MAX)


def renew_after(mode):
    return CONTROL_RENEW if mode == "steuern" else LIVE_LEASE // 3


def earliest(now):
    """Werte für DEADLINE_SQL: älteste noch gültige Verlängerung und ältester Beginn je Modus."""
    (lease, longest), (other_lease, other_longest) = limits("steuern"), limits("ansehen")
    return now - lease, now - other_lease, now - longest, now - other_longest


RENEWED_SQL = "renewed_at>=CASE mode WHEN 'steuern' THEN ? ELSE ? END"
CREATED_SQL = "created_at>=CASE mode WHEN 'steuern' THEN ? ELSE ? END"


def live_end(c, where, values):
    """Offene Sitzungen beenden; where ist stets ein fester Ausdruck aus diesem Modul."""
    for row in c.execute("SELECT * FROM live_sessions WHERE ended_at IS NULL AND " + where, values).fetchall():
        # Bei abgelaufenen Sitzungen gilt der Ablauf, nicht der Zeitpunkt des Aufräumens.
        lease, longest = limits(row["mode"])
        ended = min(int(time.time()), row["renewed_at"] + lease, row["created_at"] + longest)
        # Ein anderer Thread kann die Sitzung seit dem SELECT beendet haben: nur einmal protokollieren.
        if not c.execute("UPDATE live_sessions SET ended_at=?,offer=NULL,answer=NULL WHERE id=? AND ended_at IS NULL",
                         (ended, row["id"])).rowcount:
            continue
        live_log(c, row["username"], "live_ende", row["device_id"], row["mode"], ended)


def live_expire(c):
    live_end(c, f"NOT ({RENEWED_SQL} AND {CREATED_SQL})", earliest(int(time.time())))


def live_create(c, username, device_id, offer, mode="ansehen"):
    """Grenzen je Lehrkraft und Gerät (docs/LIVE_VIEW.md). Bei Ablehnung verwirft der Rollback auch das Ersetzen."""
    if mode not in LIVE_MODES:
        raise ValueError("Unbekannter Ansichtsmodus")
    c.execute("BEGIN IMMEDIATE")  # Zählen und Anlegen als ein Schritt
    live_expire(c)
    if mode != "vorschau":
        live_end(c, "username=? AND mode IN ('ansehen','steuern')", (username,))
        controlled = live_active(c, device_id, "steuern")
        if mode == "steuern" and controlled:
            raise ValueError("Dieses Gerät wird bereits von anderen gesteuert")
        taken = len(controlled) + len(live_active(c, device_id, "ansehen"))
    else:
        live_end(c, "username=? AND mode='vorschau' AND device_id=?", (username, device_id))
        if live_active(c, device_id, "ansehen"):
            raise ValueError("An diesem Gerät läuft eine Einzelansicht")
        if live_active(c, device_id, "steuern"):
            raise ValueError("An diesem Gerät läuft eine Fernsteuerung")
        if c.execute("SELECT COUNT(*) FROM live_sessions WHERE username=? AND mode='vorschau' AND ended_at IS NULL",
                     (username,)).fetchone()[0] >= PREVIEWS_PER_USER:
            raise ValueError(f"Höchstens {PREVIEWS_PER_USER} Live-Vorschauen gleichzeitig")
        taken = len(live_active(c, device_id, mode))
    if taken >= LIVE_PER_DEVICE:
        raise ValueError("Dieses Gerät wird bereits von anderen angesehen")
    if mode != "vorschau":
        live_end(c, "device_id=? AND mode='vorschau'", (device_id,))  # Vorrang vor Vorschauen
    session, now = secrets.token_hex(16), int(time.time())
    c.execute("INSERT INTO live_sessions(id,username,device_id,mode,created_at,renewed_at,offer) VALUES(?,?,?,?,?,?,?)",
              (session, username, device_id, mode, now, now, offer))
    live_log(c, username, "live_start", device_id, mode)
    return session


def live_renew(c, session, username):
    live_expire(c)
    return c.execute("UPDATE live_sessions SET renewed_at=? WHERE id=? AND username=? AND ended_at IS NULL "
                     "AND device_id IN (SELECT id FROM devices WHERE enabled=1)",
                     (int(time.time()), session, username)).rowcount


def live_active(c, device_id, mode=None):
    return [r[0] for r in c.execute(
        "SELECT s.id FROM live_sessions s JOIN devices d ON d.id=s.device_id AND d.enabled=1 "
        f"WHERE s.device_id=? AND s.ended_at IS NULL AND s.{RENEWED_SQL} AND s.{CREATED_SQL} AND (? IS NULL OR s.mode=?)",
        (device_id, *earliest(int(time.time())), mode, mode))]


def live_wait(connect, session, timeout):
    """(Antwort-SDP, Fehler); beides leer, wenn der Client nicht rechtzeitig geantwortet hat."""
    deadline = time.monotonic() + timeout
    while True:
        with connect() as c:
            row = c.execute("SELECT answer,error,ended_at FROM live_sessions WHERE id=?", (session,)).fetchone()
        if not row or row["ended_at"]:
            return None, "Sitzung wurde beendet"
        left = deadline - time.monotonic()
        if row["answer"] or row["error"] or left <= 0:
            return row["answer"], row["error"]
        with CHANGED:
            CHANGED.wait(min(left, 0.5))


def revoke(c, device_id):
    live_end(c, "device_id=?", (device_id,))
    cancel_device_jobs(c, device_id, "revoked")
    c.execute("DELETE FROM enrollment_tokens WHERE device_id=?", (device_id,))
    c.execute("UPDATE internet_lock_states SET command_id=NULL WHERE device_id=?", (device_id,))
    c.execute("UPDATE agent_update_jobs SET state='cancelled',error_code='revoked',error='Agent gesperrt',finished_at=? WHERE device_id=? AND state IN ('scheduled','waiting')", (int(clock()), device_id))
    certlife.revoke_all(c, device_id, "revoked")  # auch pending und retiring
    return c.execute("UPDATE agents SET status='revoked' WHERE device_id=?", (device_id,)).rowcount


def forget(c, device_id):
    """Beim Löschen eines Geräts: SQLite vergibt dessen ID später neu."""
    live_end(c, "device_id=?", (device_id,))
    cancel_device_jobs(c, device_id, "device-removed")
    c.execute("DELETE FROM agent_jobs WHERE device_id=? AND status<>'cancelled'", (device_id,))
    c.execute("DELETE FROM live_sessions WHERE device_id=?", (device_id,))
    c.execute("DELETE FROM agent_update_jobs WHERE device_id=?", (device_id,))
    c.execute("DELETE FROM device_hostkeys WHERE device_id=?", (device_id,))
    c.execute("DELETE FROM enrollment_tokens WHERE device_id=?", (device_id,))
    certlife.forget(c, device_id)
    c.execute("DELETE FROM agents WHERE device_id=?", (device_id,))
    c.execute("DELETE FROM internet_lock_states WHERE device_id=?", (device_id,))
    for table in ("onboarding_steps", "onboarding_checks", "onboarding_devices"):
        c.execute(f"DELETE FROM {table} WHERE device_id=?", (device_id,))


def list_agents(c, admin=False):
    now, result = clock(), []
    for row in c.execute("SELECT * FROM agents"):
        state = "gesperrt" if row["status"] != "active" else \
            "verbunden" if row["last_seen_at"] and now - row["last_seen_at"] < ONLINE_AFTER else "getrennt"
        item = {"device_id": row["device_id"], "state": state, "version": row["version"],
                "capabilities": json.loads(row["capabilities"]), "enrolled_at": row["enrolled_at"],
                "last_seen_at": row["last_seen_at"], "report": json.loads(row["report"] or "{}"),
                "channel": row["device_id"] in CHANNEL_DEVICES}
        item["features"] = json.loads(row["features"] or "{}")
        item["certificate"] = certlife.status(c, row["device_id"], now, supports=CERT_CAPABILITY in item["capabilities"])
        if admin:
            item["certificate_fingerprint"] = row["certificate_fingerprint"]
            item["duplicate_suspected"] = bool(row["duplicate_at"])
            item["hostname"] = row["hostname"]
        result.append(item)
    return result


def user_state(agent):
    """Anzeige des angemeldeten Benutzers aus der letzten Meldung (docs/AGENT_MANAGEMENT.md). Keine Raten: ohne frische Meldung "unknown"."""
    if not agent:
        return {"ok": False, "state": "unregistered", "login": "", "error": "Nicht registriert"}
    if agent["state"] == "gesperrt":
        return {"ok": False, "state": "unregistered", "login": "", "error": "Nicht registriert"}
    if agent["state"] != "verbunden":
        # Kurz getrennt: Der Zustand ist offen. Länger nichts gehört: das Gerät gilt als ausgeschaltet oder nicht im Netz.
        gone = not agent.get("last_seen_at") or clock() - agent["last_seen_at"] > OFFLINE_AFTER
        return {"ok": False, "state": "offline" if gone else "unknown", "login": "", "error": "Offline" if gone else "Status unbekannt"}
    report = agent.get("report") or {}
    if type(report.get("graphical")) is not bool:
        return {"ok": False, "state": "update-required", "login": "", "error": "Agent-Update erforderlich"}
    user = report.get("user")
    if report["graphical"] and isinstance(user, str) and user:
        return {"ok": True, "state": "user", "login": user}
    return {"ok": True, "state": "nobody", "login": ""}


def wake_event(device_id):
    with WAKE_LOCK:
        return WAKE.setdefault(device_id, threading.Event())


def notify(devices=None):
    """Weckt wartende Anfragen. devices=None: alle offenen Meldungen; eine Liste: nur die Meldungen dieser Geräte;
    eine leere Liste: nur wartende Lehrkraft-Anfragen (Ergebnis eines Agenten)."""
    with CHANGED:
        CHANGED.notify_all()
    with WAKE_LOCK:
        events = list(WAKE.values()) if devices is None else [WAKE[d] for d in devices if d in WAKE]
    for event in events:
        event.set()
    for hook in list(WAKE_HOOKS):
        hook(devices)


CHANNEL_DEVICES = set()  # Geräte mit offenem persistentem Kanal (pflegt agent_channel.Registry, nur Anzeige)
GENERATION, GENERATION_LOCK = {}, threading.Lock()  # je Gerät: Nummer der jüngsten offenen Meldung (0.15.1)


def new_generation(device_id):
    """Jede geprüfte Meldung eines Geräts erhält eine höhere Nummer; nur die jüngste darf Aufträge zustellen. Ältere offene Meldungen
    desselben Geräts (WLAN-Wechsel, Neustart des Agenten) stammen von einer toten oder abgelösten Verbindung und würden den Auftrag verlieren."""
    with GENERATION_LOCK:
        GENERATION[device_id] = GENERATION.get(device_id, 0) + 1
        return GENERATION[device_id]


def is_current(device_id, generation):
    with GENERATION_LOCK:
        return GENERATION.get(device_id) == generation


def is_active(connect, print_):
    with connect() as c:
        return certlife.check(c, print_)[0] is not None


def channel_state(connect, print_):
    """Für den Kanal: 'active', 'retiring' (Close 4409) oder 'revoked' (Close 4403)."""
    with connect() as c:
        return certlife.state_of(c, print_)


def apply_ack(connect, device_id, ids):
    """Empfangsbestätigung des Agenten (persistenter Kanal): nur für eigene, zugestellte oder laufende Aufträge, nur einmal."""
    if not ids:
        return 0
    with connect() as c:
        return c.execute("UPDATE agent_jobs SET ack_at=? WHERE device_id=? AND ack_at IS NULL AND status IN ('delivered','running') AND id IN (%s)"
                         % ",".join("?" * len(ids)), (int(clock()), device_id, *ids)).rowcount


def requeue_undelivered(connect, commands):
    """Zugestellt, aber die Verbindung war schon geschlossen, bevor irgendein Byte gesendet wurde: der Client hat den Auftrag nie gesehen.
    Zurück auf 'pending' (nur genau diese Aufträge, nur aus 'delivered'); die Gültigkeit des Auftrags läuft unverändert weiter."""
    ids = [x["id"] for x in commands if isinstance(x, dict) and x.get("id")]
    if not ids:
        return 0
    with connect() as c:
        return c.execute("UPDATE agent_jobs SET status='pending',delivered_at=NULL,dispatched_at=NULL WHERE status='delivered' AND id IN (%s)" % ",".join("?" * len(ids)),
                         ids).rowcount


def reachable(c, capability):
    """Geräte, deren Agent verbunden ist und diese Fähigkeit meldet."""
    return {a["device_id"] for a in list_agents(c) if a["state"] == "verbunden" and capability in a["capabilities"]}


def state_row(c, device_id):
    c.execute("INSERT OR IGNORE INTO internet_lock_states(device_id) VALUES(?)", (device_id,))


def refresh_locks(c, domains):
    """Noch nicht abgeholte Sperraufträge bekommen den neuen Stand."""
    c.execute("UPDATE internet_lock_states SET command_domains=? WHERE locked=1 AND command_id IS NOT NULL",
              (json.dumps(domains),))


def request_lock(c, device_id, locked, domains, username):
    """Offenen Auftrag setzen; ein neuer ersetzt den alten (Freigeben muss ein Sperren überholen können)."""
    command, now = secrets.token_hex(16), int(time.time())
    state_row(c, device_id)
    c.execute("UPDATE internet_lock_states SET locked=?,changed_at=?,changed_by=?,error='',command_id=?,command_domains=?,"
              "command_expires=? WHERE device_id=?",
              (int(locked), now, username, command, json.dumps(domains) if locked else None, now + COMMAND_TTL, device_id))
    return command


def cancel(c, device_ids):
    """Offene Aufträge verwerfen: Die neue Absicht gilt, auch wenn sie nicht zugestellt werden kann."""
    c.executemany("UPDATE internet_lock_states SET command_id=NULL WHERE device_id=?", [(x,) for x in device_ids])


def record(c, device_id, locked, username, blocked, filter_running):
    """Ergebnis über den Wartungskanal festhalten; ein noch offener Agent-Auftrag ist damit überholt."""
    now = int(time.time())
    state_row(c, device_id)
    if locked is not None:
        c.execute("UPDATE internet_lock_states SET locked=?,changed_at=?,changed_by=?,command_id=NULL WHERE device_id=?",
                  (int(locked), now, username, device_id))
    c.execute("UPDATE internet_lock_states SET reported_locked=?,filter_running=?,reported_at=?,error='' WHERE device_id=?",
              (None if blocked is None else int(bool(blocked)), None if filter_running is None else int(bool(filter_running)),
               now, device_id))


def lock_states(c):
    now, result = int(time.time()), []
    for r in c.execute("SELECT * FROM internet_lock_states"):
        pending = bool(r["command_id"]) and r["command_expires"] > now
        error = "Gerät nicht erreicht" if r["command_id"] and not pending else r["error"]
        result.append({"device_id": r["device_id"], "locked": None if r["locked"] is None else bool(r["locked"]),
                       "blocked": None if r["reported_locked"] is None else bool(r["reported_locked"]),
                       "filter_running": None if r["filter_running"] is None else bool(r["filter_running"]),
                       "reported_at": r["reported_at"], "pending": pending, "error": error})
    return result


def wait_results(connect, commands, timeout):
    """Wartet, bis die Aufträge {device_id: command_id} beantwortet sind; liefert die Zustände je Gerät."""
    deadline = time.monotonic() + timeout
    while True:
        with connect() as c:
            open_ = {r[0] for r in c.execute("SELECT command_id FROM internet_lock_states WHERE command_id IS NOT NULL")}
            states = {s["device_id"]: s for s in lock_states(c)}
        left = deadline - time.monotonic()
        if not open_ & set(commands.values()) or left <= 0:
            return {d: {**states.get(d, {}), "answered": command not in open_} for d, command in commands.items()}
        with CHANGED:
            CHANGED.wait(min(left, 0.5))


def valid_result(result):
    """Rückmeldung zu einem Auftrag oder einer Live-Sitzung; harte Typ- und Größengrenzen."""
    if not (isinstance(result, dict) and isinstance(result.get("id"), str) and len(result["id"]) <= 64
            and type(result.get("ok")) is bool and isinstance(result.get("error", ""), str)):
        return False
    answer, code, data = result.get("answer", ""), result.get("code"), result.get("data")
    if not (isinstance(answer, str) and len(answer) <= MAX_SDP):
        return False
    if code is not None and not (isinstance(code, str) and CODE.fullmatch(code)):
        return False
    if any(result.get(k) is not None and type(result[k]) is not bool for k in ("executed", "running")):
        return False
    if data is not None:
        if not isinstance(data, dict):
            return False
        try:
            if len(json.dumps(data, ensure_ascii=False)) > 1024:
                return False
        except (TypeError, ValueError, RecursionError):
            return False
    return True


def clean_report(value):
    """Angaben des Agenten über das Gerät; ungültige oder unbekannte Felder fallen weg, nie ein Fehler."""
    if not isinstance(value, dict):
        return None
    user, host, apps = value.get("user"), value.get("hostname"), value.get("apps")
    return {"user": user if isinstance(user, str) and USER_NAME.fullmatch(user) else None,
            "graphical": value.get("graphical") if type(value.get("graphical")) is bool else None,
            "hostname": host if isinstance(host, str) and HOST_NAME.fullmatch(host) else None,
            "screen_lock": value.get("screen_lock") if type(value.get("screen_lock")) is bool else None,
            "input_lock": value.get("input_lock") if type(value.get("input_lock")) is bool else None,
            "lock_interrupted": value.get("lock_interrupted") is True,
            "apps": [x for x in apps[:32] if isinstance(x, str) and APP_ID.fullmatch(x)] if isinstance(apps, list) else []}


def clean_events(value):
    return [{"id": e["id"], "event": e["event"]} for e in value
            if isinstance(e, dict) and isinstance(e.get("id"), str) and len(e["id"]) <= 64
            and e.get("event") in ("shown", "acknowledged")]


def valid_report(data):
    version, capabilities = data.get("version"), data.get("capabilities")
    internet, result, wait = data.get("internet"), data.get("result"), data.get("wait", 0)
    events = data.get("events", [])
    return (isinstance(version, str) and len(version) <= 20 and isinstance(capabilities, list) and len(capabilities) <= 20
            and all(isinstance(x, str) and CAPABILITY.fullmatch(x) for x in capabilities)
            and type(wait) is int and 0 <= wait <= 3600
            and (internet is None or isinstance(internet, dict)
                 and all(type(internet.get(k)) is bool for k in ("blocked", "filter_running")))
            and isinstance(data.get("streams", []), list) and len(data.get("streams", [])) <= 8
            and all(isinstance(x, str) and len(x) <= 64 for x in data.get("streams", []))
            and isinstance(events, list) and len(events) <= 8
            and (data.get("update") is None or agent_update.clean_update_report(data["update"]) is not None)
            and (result is None or valid_result(result)))


# Aufträge

def get_setting(c, key, default):
    row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def control_mode(c):
    mode = get_setting(c, "control_mode", "agent-first")
    return mode if mode in CONTROL_MODES else "agent-first"


def set_setting(c, key, value, username):
    c.execute("INSERT OR REPLACE INTO settings(key,value,updated_at,updated_by) VALUES(?,?,?,?)",
              (key, value, int(clock()), username))


def result_of(row):
    try:
        value = json.loads(row["result"] or "{}")
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def finish(c, job_id, status, result, code="", error="", **extra):
    """Übergang in einen Endzustand; nur aus offenen oder unklaren Zuständen."""
    now = int(clock())
    return c.execute("UPDATE agent_jobs SET status=?,result=?,error_code=?,error=?,finished_at=?,ack_at=COALESCE(?,ack_at) "
                     "WHERE id=? AND status IN ('pending','delivered','running','unknown')",
                     (status, json.dumps(result), code, error[:300], now, extra.get("ack"), job_id)).rowcount


def sweep(c):
    """Zeitabläufe: pending -> expired, delivered/running ohne Ergebnis -> unknown, Beobachtung von Neustarts, Aufräumen."""
    now = int(clock())
    c.execute("UPDATE agent_jobs SET status='expired',error_code='expired',error='Der Auftrag wurde nicht rechtzeitig abgeholt',"
              "finished_at=? WHERE status='pending' AND expires_at<=?", (now, now))
    c.execute("UPDATE agent_jobs SET status='unknown',error_code='unknown',error='Kein eindeutiges Ergebnis',finished_at=? "
              "WHERE status='delivered' AND delivered_at<=?", (now, now - DELIVER_TIMEOUT))
    for row in c.execute("SELECT id,action,result,delivered_at FROM agent_jobs WHERE status='running'").fetchall():
        stored = result_of(row)
        started = stored.get("running_at", row["delivered_at"] or now)
        if started <= now - RUNNING_TIMEOUT:
            if row["action"] == "message" and stored.get("ok") and (stored.get("shown") or stored.get("executed")):
                # C17-039: Das Fenster wurde angezeigt, nur die Bestätigung fehlt. Das ist kein unklares Ergebnis, sondern „angezeigt, nicht bestätigt“.
                finish(c, row["id"], "success", {**stored, "running": False, "unconfirmed": True})
            else:
                c.execute("UPDATE agent_jobs SET status='unknown',error_code='unknown',error='Kein eindeutiges Ergebnis',finished_at=? "
                          "WHERE id=? AND status='running'", (now, row["id"]))
    c.execute("UPDATE agent_jobs SET params='{}' WHERE action='abgabe-abschluss' AND status NOT IN ('pending','delivered','running') AND params<>'{}'")
    rows = c.execute("SELECT j.id,j.result,a.last_seen_at FROM agent_jobs j JOIN agents a ON a.device_id=j.device_id "
                     "WHERE j.status='success' AND j.action IN ('reboot','shutdown') AND j.finished_at>?",
                     (now - COMPLETION_WINDOW,)).fetchall()
    for row in rows:
        result = result_of(row)
        if "offline_at" not in result and row["last_seen_at"] is not None and now - row["last_seen_at"] >= ONLINE_AFTER:
            result["offline_at"] = row["last_seen_at"]
            c.execute("UPDATE agent_jobs SET result=? WHERE id=?", (json.dumps(result), row["id"]))
    c.execute("DELETE FROM agent_jobs WHERE status NOT IN ('pending','delivered','running') AND finished_at<?",
              (now - KEEP_FINISHED,))


def sweep_needed(c, now=None):
    """Lesend prüfen, ob sweep() etwas ändern würde (C17-037): Lesepfade (Auftragsliste, Statusabfrage) nehmen die Schreibsperre sonst bei
    jedem Abruf, obwohl nichts abgelaufen ist. Deckt die Bedingungen von sweep() ab; im Zweifel True."""
    now = int(clock() if now is None else now)
    queries = (
        ("SELECT 1 FROM agent_jobs WHERE status='pending' AND expires_at<=? LIMIT 1", (now,)),
        ("SELECT 1 FROM agent_jobs WHERE status='delivered' AND delivered_at<=? LIMIT 1", (now - DELIVER_TIMEOUT,)),
        ("SELECT 1 FROM agent_jobs WHERE action='abgabe-abschluss' AND status NOT IN ('pending','delivered','running') AND params<>'{}' LIMIT 1", ()),
        ("SELECT 1 FROM agent_jobs j JOIN agents a ON a.device_id=j.device_id WHERE j.status='success' AND j.action IN ('reboot','shutdown') "
         "AND j.finished_at>? AND a.last_seen_at IS NOT NULL AND a.last_seen_at<=? AND j.result NOT LIKE '%offline_at%' LIMIT 1", (now - COMPLETION_WINDOW, now - ONLINE_AFTER)),
        ("SELECT 1 FROM agent_jobs WHERE status NOT IN ('pending','delivered','running') AND finished_at<? LIMIT 1", (now - KEEP_FINISHED,)),
    )
    if any(c.execute(sql, args).fetchone() for sql, args in queries):
        return True
    for row in c.execute("SELECT result,delivered_at FROM agent_jobs WHERE status='running'").fetchall():
        if result_of(row).get("running_at", row["delivered_at"] or now) <= now - RUNNING_TIMEOUT:
            return True
    return False


def sweep_if_needed(c):
    if sweep_needed(c):
        sweep(c)


SWEEP_EVERY, SWEEP_LAST, SWEEP_LOCK = 2, [None], threading.Lock()


def sweep_due(c):
    """Aufräumen im Takt statt bei jeder Meldung: höchstens alle SWEEP_EVERY Sekunden und nur von einer Meldung."""
    now = clock()
    with SWEEP_LOCK:
        if SWEEP_LAST[0] is not None and 0 <= now - SWEEP_LAST[0] < SWEEP_EVERY:
            return
        SWEEP_LAST[0] = now
    sweep(c)


def recover(c):
    """Nach einem Neustart: zugestellt ohne Ergebnis ist nicht mehr eindeutig und wird nie wiederholt."""
    c.execute("UPDATE agent_jobs SET status='unknown',error_code='unknown',error='Server wurde neu gestartet',finished_at=? "
              "WHERE status='delivered'", (int(clock()),))


def note_return(c, device_id, previous, now):
    """Ein Lebenszeichen nach Ausfall schließt Neustart-Aufträge ab (completion)."""
    rows = c.execute("SELECT id,result FROM agent_jobs WHERE device_id=? AND status='success' AND action IN ('reboot','shutdown') "
                     "AND finished_at>?", (device_id, now - COMPLETION_WINDOW)).fetchall()
    for row in rows:
        result = result_of(row)
        if "back_at" in result:
            continue
        if "offline_at" not in result and not (previous is not None and now - previous > OUTAGE_GAP):
            continue
        result.setdefault("offline_at", previous if previous is not None else now)
        result["back_at"] = now
        c.execute("UPDATE agent_jobs SET result=? WHERE id=?", (json.dumps(result), row["id"]))


def completion(row, result, now):
    """Abschluss von reboot/shutdown anhand des Lebenszeichens des Agenten (nur nach success)."""
    if row["status"] != "success" or row["action"] not in ("reboot", "shutdown"):
        return None
    late = now - (row["finished_at"] or now) > COMPLETION_WINDOW
    if row["action"] == "shutdown":
        return "abgeschaltet" if "offline_at" in result else "unknown" if late else None
    if "back_at" in result:
        return "wieder erreichbar"
    if "offline_at" in result:
        return "unknown" if late else "offline"
    return "unknown" if late else None


def open_jobs(c, device_id=None):
    if device_id is None:
        return c.execute("SELECT COUNT(*) FROM agent_jobs WHERE status IN ('pending','delivered','running')").fetchone()[0]
    return c.execute("SELECT COUNT(*) FROM agent_jobs WHERE device_id=? AND status IN ('pending','delivered','running')",
                     (device_id,)).fetchone()[0]


def create_job(c, username, batch, device_id, action, params):
    """Auftrag anlegen (Aufrufer hat BEGIN IMMEDIATE und sweep ausgeführt). Wirft JobRefused."""
    capability, kind = JOB_ACTIONS[action]
    now = int(clock())
    group = [a for a, v in JOB_ACTIONS.items() if kind in ("screen", "input") and v[1] == kind]
    same = [r[0] for r in c.execute("SELECT id FROM agent_jobs WHERE device_id=? AND status='pending' AND action IN (%s)" %
                                    ",".join("?" * len(group)), (device_id, *group))] if group else []
    if open_jobs(c) >= MAX_OPEN_TOTAL or open_jobs(c, device_id) - len(same) >= MAX_OPEN_DEVICE:
        raise JobRefused("limit", "Zu viele offene Aufträge")
    if kind == "power" and c.execute("SELECT 1 FROM agent_jobs WHERE device_id=? AND status IN ('pending','delivered','running') "
                                     "AND action IN ('logout','reboot','shutdown')", (device_id,)).fetchone():
        raise JobRefused("busy", "Für dieses Gerät ist bereits eine Abmelde-, Neustart- oder Ausschalt-Aktion offen")
    if action == "input-lock" and live_active(c, device_id, "steuern"):
        raise JobRefused("busy", "Das Gerät wird gerade ferngesteuert; die Eingabesperre ist nicht möglich")
    for old in same:
        c.execute("UPDATE agent_jobs SET status='cancelled',error_code='superseded',error='Durch einen neueren Auftrag ersetzt',"
                  "finished_at=? WHERE id=? AND status='pending'", (now, old))
    job = secrets.token_hex(16)
    c.execute("INSERT INTO agent_jobs(id,batch_id,device_id,action,params,requested_by,created_at,expires_at,status) "
              "VALUES(?,?,?,?,?,?,?,?, 'pending')",
              (job, batch, device_id, action, json.dumps(params, ensure_ascii=False), username, now, now + COMMAND_TTL))
    return job


def cancel_job(c, job_id, username, admin):
    """True, wenn verworfen; None, wenn unbekannt oder fremd; False, wenn nicht mehr pending."""
    sweep(c)
    row = c.execute("SELECT requested_by FROM agent_jobs WHERE id=?", (job_id,)).fetchone()
    if not row or (not admin and row["requested_by"] != username):
        return None
    return bool(c.execute("UPDATE agent_jobs SET status='cancelled',error_code='cancelled',error='Von der Lehrkraft verworfen',"
                          "finished_at=? WHERE id=? AND status='pending'", (int(clock()), job_id)).rowcount)


def cancel_device_jobs(c, device_id, code):
    c.execute("UPDATE agent_jobs SET status='cancelled',error_code=?,error='Gerät nicht mehr verfügbar',finished_at=? "
              "WHERE device_id=? AND status='pending'", (code, int(clock()), device_id))


def cancel_user_jobs(c, username):
    c.execute("UPDATE agent_jobs SET status='cancelled',error_code='user-removed',error='Benutzer wurde gelöscht',finished_at=? "
              "WHERE requested_by=? AND status='pending'", (int(clock()), username))


def job_view(row, now, names=None):
    result = result_of(row)
    return {"id": row["id"], "batch": row["batch_id"], "device_id": row["device_id"], "name": (names or {}).get(row["device_id"], ""),
            "action": row["action"], "status": row["status"], "error_code": row["error_code"], "error": row["error"],
            "data": result.get("data"), "executed": result.get("executed"), "unconfirmed": bool(result.get("unconfirmed")), "requested_by": row["requested_by"],
            "created_at": row["created_at"], "expires_at": row["expires_at"],
            # Über den persistenten Kanal gilt ein Auftrag erst mit der Empfangsbestätigung als zugestellt (C17-007): der Versand
            # in einen noch offenen, aber toten Socket ist kein Empfang. Poll-Aufträge (v0.16) bleiben unverändert.
            "dispatched_at": row["dispatched_at"],
            "delivered_at": (row["ack_at"] or (row["finished_at"] if row["status"] != "delivered" else None)) if row["dispatched_at"] else row["delivered_at"],
            "finished_at": row["finished_at"], "ack_at": row["ack_at"], "completion": completion(row, result, now)}


def list_jobs(c, username, admin, batch=None):
    sweep_if_needed(c)
    sql, args = "SELECT * FROM agent_jobs", []
    where = []
    if batch:
        where.append("batch_id=?")
        args.append(batch)
    if not admin:
        where.append("requested_by=?")
        args.append(username)
    sql += (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY created_at,rowid LIMIT 500"
    names = {r[0]: r[1] for r in c.execute("SELECT id,name FROM devices")}
    now = int(clock())
    jobs = [job_view(r, now, names) for r in c.execute(sql, args)]
    summary = {k: 0 for k in STATUSES}
    for j in jobs:
        summary[j["status"]] += 1
    return {"jobs": jobs, "summary": summary, "done": not any(j["status"] in OPEN for j in jobs)}


def apply_result(c, device_id, result):
    """Ergebnis nur für eine zugestellte Auftrags-ID dieses Geräts; alles andere (Replay, fremde ID) wird verworfen."""
    row = c.execute("SELECT * FROM agent_jobs WHERE id=? AND device_id=? AND delivered_at IS NOT NULL "
                    "AND status IN ('delivered','running','unknown')", (result["id"], device_id)).fetchone()
    if not row:
        return
    now = int(clock())
    stored = {"ok": result["ok"], "code": result.get("code"), "executed": result.get("executed"),
              "running": result.get("running"), "data": result.get("data")}
    if result["ok"] and result.get("running"):
        stored["running_at"] = result_of(row).get("running_at", now)
        stored["shown"] = result_of(row).get("shown")
        c.execute("UPDATE agent_jobs SET status='running',result=?,error_code='',error='',finished_at=NULL "
                  "WHERE id=? AND status IN ('delivered','running','unknown')", (json.dumps(stored), row["id"]))
    elif result["ok"]:
        finish(c, row["id"], "success", stored)
    else:
        finish(c, row["id"], "failed", stored, result.get("code") or "failed", result.get("error") or "Fehlgeschlagen")


def apply_event(c, device_id, event):
    row = c.execute("SELECT * FROM agent_jobs WHERE id=? AND device_id=? AND delivered_at IS NOT NULL AND action='message' "
                    "AND (status IN ('delivered','running','unknown') OR (status='success' AND result LIKE '%\"unconfirmed\": true%'))",
                    (event["id"], device_id)).fetchone()
    if not row:
        return
    result = result_of(row)
    if row["status"] == "success":  # nach Ablauf der Frist als „nicht bestätigt“ abgeschlossen; ein später Klick zählt noch
        if event["event"] == "acknowledged":
            result.update({"unconfirmed": False})
            c.execute("UPDATE agent_jobs SET result=?,ack_at=? WHERE id=?", (json.dumps(result), int(clock()), row["id"]))
        return
    if event["event"] == "acknowledged":
        result.update({"ok": True, "running": False})
        finish(c, row["id"], "success", result, ack=int(clock()))
    else:
        result.update({"ok": True, "running": True, "shown": True})
        result.setdefault("running_at", int(clock()))
        c.execute("UPDATE agent_jobs SET status='running',result=?,error_code='',error='',finished_at=NULL WHERE id=?",
                  (json.dumps(result), row["id"]))


def deliver_job(c, device_id, capabilities, channel=False):
    """Genau ein Auftrag je Meldung, jede ID höchstens einmal; Aufträge ohne gemeldete Fähigkeit bleiben liegen."""
    if not c.execute("SELECT 1 FROM agent_jobs WHERE device_id=? AND status='pending'", (device_id,)).fetchone():
        return []
    c.execute("BEGIN IMMEDIATE")
    sweep(c)
    now = int(clock())
    rows = c.execute("SELECT j.* FROM agent_jobs j JOIN devices d ON d.id=j.device_id AND d.enabled=1 "
                     "WHERE j.device_id=? AND j.status='pending' AND j.expires_at>? ORDER BY j.created_at,j.rowid",
                     (device_id, now)).fetchall()
    for row in rows:
        if JOB_ACTIONS.get(row["action"], ("",))[0] not in capabilities:
            continue
        if c.execute("UPDATE agent_jobs SET status='delivered',delivered_at=?,dispatched_at=? WHERE id=? AND status='pending'",
                     (now, now if channel else None, row["id"])).rowcount:
            return [{"id": row["id"], "action": row["action"], "params": json.loads(row["params"]),
                     "ttl": max(1, row["expires_at"] - now)}]
    return []


def pending_commands(c, device_id):
    """Live-Aufträge zuerst, dann die Internetsperre; der Client führt je Meldung nur einen Auftrag aus."""
    live = c.execute("SELECT id,offer,mode FROM live_sessions WHERE device_id=? AND ended_at IS NULL AND offer IS NOT NULL "
                     "AND created_at>=? ORDER BY mode='vorschau',created_at,rowid LIMIT 1", (device_id, int(time.time()) - LIVE_ANSWER)).fetchone()
    if live:
        return [{"id": live["id"], "action": "live-start", "offer": live["offer"], "mode": live["mode"]}]
    update = agent_update.pending_command(c, device_id, SERVER_VERSION, int(clock()))
    if update:
        return update
    r = c.execute("SELECT * FROM internet_lock_states WHERE device_id=? AND command_id IS NOT NULL AND command_expires>?",
                  (device_id, int(time.time()))).fetchone()
    if not r:
        return []
    command = {"id": r["command_id"], "action": "internet-lock" if r["locked"] else "internet-unlock"}
    if r["locked"]:
        command["domains"] = json.loads(r["command_domains"])
    return [command]


ADDRESS_HOOK = None  # setzt app.py: Gerät nimmt die beobachtete Adresse an (known_hosts)
EXTRAS_HOOK = None  # setzt app.py: nicht geheime Einrichtungsangaben eines Geräts (öffentliche SSH-Schlüssel, Funktionen, Schulnetze)


def note_address(c, device_id, peer, previous_seen, now):
    """Beobachtete Adresse des Agenten. Wechselt sie hin und zurück (A, B, A), laufen zwei Geräte mit derselben Identität."""
    row = c.execute("SELECT last_ip,prev_ip,ip_changed_at,duplicate_at FROM agents WHERE device_id=?", (device_id,)).fetchone()
    if not peer or row["last_ip"] == peer:
        return
    duplicate = row["prev_ip"] == peer and row["ip_changed_at"] and now - row["ip_changed_at"] < 300
    c.execute("UPDATE agents SET prev_ip=last_ip,last_ip=?,ip_changed_at=?,duplicate_at=COALESCE(?,duplicate_at) WHERE device_id=?",
              (peer, now, now if duplicate else None, device_id))
    if duplicate and not row["duplicate_at"]:
        c.execute("INSERT INTO audit(at,username,action,targets,result) VALUES(?,?,?,?,?)",
                  (datetime.fromtimestamp(now, timezone.utc).isoformat(), "agent", "agent_doppelte_identitaet", json.dumps([device_id]), json.dumps({"devices": 1, "errors": 1})))
    if ADDRESS_HOOK:
        ADDRESS_HOOK(c, device_id, peer)


REFUSED = 403, {"error": "Zertifikat ist nicht (mehr) zugelassen"}
SUPERSEDED = 409, {"error": "Zertifikat wurde durch ein neueres abgelöst"}


def refusal(status):
    return SUPERSEDED if status == 409 else REFUSED


def device_for(c, print_, purpose="agent", peer_not_after=None):
    """Geräte-ID zum Fingerabdruck der TLS-Verbindung oder None; einzige Prüfstelle (certlife.authenticate)."""
    return certlife.check(c, print_, purpose, peer_not_after)[0]


def peer_not_after(tls):
    try:
        return certlife.not_after_of(tls.getpeercert())
    except (AttributeError, ValueError, OSError):
        return None


def heartbeat_begin(connect, print_, data, peer=None, peer_not_after=None):
    """Erster Teil jeder Meldung: prüfen und speichern. (Antwort, Geräte-ID): Antwort ist bei abgelehnter Meldung gesetzt, sonst None."""
    if not isinstance(data, dict) or data.get("protocol") != PROTOCOL:
        return (400, {"error": "Protokollversion nicht unterstützt"}), None
    data.pop("_channel", None)  # interner Schlüssel, nur der Kanal setzt ihn
    data.pop("_generation", None)  # interner Schlüssel: ein Client darf sich keine Generation vorgeben
    if not valid_report(data):
        return (400, {"error": "Meldung ungültig"}), None
    with connect() as c:
        device_id, status = certlife.check(c, print_, "agent", peer_not_after)
        if device_id is None:
            return refusal(status), None
        internet, result = data.get("internet"), data.get("result")
        stored = c.execute("SELECT last_seen_at,version,capabilities,report FROM agents WHERE device_id=?", (device_id,)).fetchone()
        previous = stored[0]
        report = clean_report(data.get("report"))
        if report and report["lock_interrupted"] and not json.loads(stored["report"] or "{}").get("lock_interrupted"):
            c.execute("INSERT INTO audit(at,username,action,targets,result) VALUES(?,?,?,?,?)",
                      (datetime.now(timezone.utc).isoformat(), "agent", "sperre_unterbrochen", json.dumps([device_id]), json.dumps({"devices": 1, "errors": 1})))
        capabilities, report_json = json.dumps(data["capabilities"]), None if report is None else json.dumps(report)
        if (stored["version"], stored["capabilities"]) == (data["version"], capabilities) and (report_json is None or report_json == stored["report"]):
            # Unverändert (der Normalfall): nur das Lebenszeichen schreiben, nicht die gleichen Texte erneut.
            c.execute("UPDATE agents SET last_seen_at=? WHERE device_id=?", (int(clock()), device_id))
        else:
            c.execute("UPDATE agents SET last_seen_at=?,version=?,capabilities=?,report=COALESCE(?,report) WHERE device_id=?",
                      (int(clock()), data["version"], capabilities, report_json, device_id))
        note_return(c, device_id, previous, int(clock()))
        onboarding.note_heartbeat(c, device_id)
        note_address(c, device_id, peer, previous, int(clock()))
        sweep_due(c)
        if result:
            apply_result(c, device_id, result)
        if data.get("update"):
            agent_update.apply_report(c, device_id, agent_update.clean_update_report(data["update"]), data["version"], int(clock()))
        for event in clean_events(data.get("events", [])):
            apply_event(c, device_id, event)
        if internet:
            state_row(c, device_id)
            c.execute("UPDATE internet_lock_states SET reported_locked=?,filter_running=?,reported_at=? WHERE device_id=?",
                      (int(internet["blocked"]), int(internet["filter_running"]), int(time.time()), device_id))
        if result:
            c.execute("UPDATE internet_lock_states SET command_id=NULL,error=? WHERE device_id=? AND command_id=?",
                      ("" if result["ok"] else result.get("error", "")[:300] or "Fehlgeschlagen", device_id, result["id"]))
            error = "" if result["ok"] and result.get("answer") else result.get("error", "")[:300] or "Fehlgeschlagen"
            # Die kurze Frist der Steuerung beginnt erst mit der Antwort, nicht mit dem Warten darauf.
            c.execute("UPDATE live_sessions SET offer=NULL,answer=?,error=?,"
                      "renewed_at=CASE mode WHEN 'steuern' THEN ? ELSE renewed_at END "
                      "WHERE id=? AND device_id=? AND ended_at IS NULL AND offer IS NOT NULL",
                      (None if error else result["answer"], error, int(time.time()), result["id"], device_id))
        # Nach dem Speichern der Antwort: Der Client nennt eine gestartete Sitzung schon in derselben Meldung.
        # Fehlt eine beantwortete Steuerung, läuft sie nicht mehr (Schüler abgemeldet, Sitzungs-Agent beendet).
        streams = data.get("streams", [])
        live_end(c, "device_id=? AND mode='steuern' AND answer IS NOT NULL AND id NOT IN (%s)" % ",".join("?" * len(streams)),
                 (device_id, *streams))
    data["_generation"] = new_generation(device_id)  # intern; nie aus der Meldung des Clients übernommen (siehe unten)
    notify([device_id])  # ältere offene Meldung dieses Geräts beenden sich sofort
    return None, device_id


def heartbeat_poll(connect, print_, data, device_id, first, deadline):
    """Ein Durchlauf der Auftragsprüfung. (Antwort, first): Antwort None heißt weiter warten (bis die Frist endet)."""
    with connect() as c:  # eine Verbindung je Durchlauf
        found, status = certlife.check(c, print_)
        if found is None:
            return refusal(status), first
        if not is_current(device_id, data.get("_generation")):
            # Abgelöst durch eine jüngere Meldung desselben Geräts: nichts zustellen, sofort beenden.
            return (200, {"protocol": PROTOCOL, "interval": INTERVAL, "commands": [], "live": [], "superseded": True}), first
        commands = pending_commands(c, device_id)
        live_expire(c)
        live = live_active(c, device_id)
        c.commit()  # deliver_job beginnt eine eigene Schreibtransaktion
        if not commands:
            commands = deliver_job(c, device_id, data["capabilities"], bool(data.get("_channel")))
    first = set(live) if first is None else first
    # Läuft beim Client ein Bild ohne gültige Sitzung, erfährt er das sofort.
    if commands or deadline - time.monotonic() <= 0 or (first | set(data.get("streams", []))) - set(live):
        return (200, {"protocol": PROTOCOL, "interval": 1 if data.get("wait") else INTERVAL, "commands": commands, "live": live}), first
    return None, first


def heartbeat_deadline(data):
    return time.monotonic() + min(data.get("wait", 0), LONG_POLL)


def settle(connect, response, alive):
    """Ist die Verbindung vor dem Senden bereits geschlossen, bekommt der Client keine Aufträge: sie gehen zurück in die Warteschlange."""
    status, value = response
    if status == 200 and value.get("commands") and not alive():
        requeue_undelivered(connect, value["commands"])
        return 200, {**value, "commands": []}
    return response


def heartbeat(connect, print_, data, authenticated=lambda: None, peer=None, alive=lambda: True, peer_not_after=None):
    """(HTTP-Status, Antwort). Hält die Anfrage bis zu "wait" Sekunden offen, solange kein Auftrag vorliegt."""
    early, device_id = heartbeat_begin(connect, print_, data, peer, peer_not_after)
    if early:
        return early
    authenticated()
    if data.get("result"):
        notify([])  # nur wartende Lehrkraft-Anfragen; die übrigen offenen Meldungen haben nichts zu tun
    deadline, first, wake = heartbeat_deadline(data), None, wake_event(device_id)
    while True:
        wake.clear()  # vor der Prüfung: ein Weckruf währenddessen bleibt gesetzt und geht nicht verloren
        response, first = heartbeat_poll(connect, print_, data, device_id, first, deadline)
        if response:
            return settle(connect, response, alive)
        wake.wait(max(0.0, min(deadline - time.monotonic(), POLL_FALLBACK)))


def csr_key_id(data_dir, names, csr):
    """SHA-256 über den öffentlichen Schlüssel (DER) des Antrags; nur EC P-256 (wie sign_client). ValueError bei ungültigem Antrag."""
    if not isinstance(csr, str) or len(csr) > 4000 or not csr.startswith("-----BEGIN CERTIFICATE REQUEST-----"):
        raise ValueError("Zertifikatsantrag ungültig")
    with tempfile.TemporaryDirectory(dir=ensure_pki(data_dir, names)) as work:
        request = Path(work) / "r.csr"
        request.write_text(csr)
        try:
            openssl("req", "-in", str(request), "-noout", "-verify")
            der = openssl("pkey", "-pubin", "-outform", "DER", data=openssl("req", "-in", str(request), "-noout", "-pubkey"))
        except RuntimeError:
            raise ValueError("Zertifikatsantrag ungültig")
    if not der.startswith(P256):
        raise ValueError("Zertifikatsantrag ungültig (erwartet EC P-256)")
    return hashlib.sha256(der).hexdigest()


def renew(connect, data_dir, names, print_, data, peer_after=None):
    """POST /v1/renew (mTLS mit aktivem Zertifikat): (Status, Antwort). 200, 400, 403, 409 (not_due/superseded), 429."""
    if not isinstance(data, dict) or data.get("protocol") != PROTOCOL:
        return 400, {"error": "Protokollversion nicht unterstützt"}
    csr = data.get("csr")
    try:
        with connect() as c:
            device_id = certlife.authenticate(c, print_, "renew", peer_after)
            c.commit()
            try:
                key_id = csr_key_id(data_dir, names, csr)
            except ValueError as error:
                return 400, {"error": str(error)}

            def sign(request):
                with ENROLL_SIGNING:
                    return sign_client(data_dir, names, request)
            result = certlife.begin_renewal(c, device_id, print_, csr, key_id, sign, (ensure_pki(data_dir, names) / "ca.crt").read_text(),
                                       window=certlife.RENEW_WINDOW)
    except certlife.Refused as refused:
        return refused.status, {"error": refused.message, "code": refused.code}
    return 200, {"protocol": PROTOCOL, "renewal_id": result["renewal_id"], "certificate": result["certificate"], "ca": result["ca"],
                 "not_after": result["not_after"]}


def renew_confirm(connect, print_, data, peer_after=None):
    """POST /v1/renew/confirm über eine NEUE TLS-Verbindung mit dem pending-Zertifikat. 200 (auch bei Wiederholung), 400, 403."""
    if not isinstance(data, dict) or data.get("protocol") != PROTOCOL:
        return 400, {"error": "Protokollversion nicht unterstützt"}
    try:
        with connect() as c:
            certlife.authenticate(c, print_, "confirm", peer_after)
            c.commit()
            done = certlife.confirm_renewal(c, print_, data.get("renewal_id"), data.get("previous_fingerprint"))
    except certlife.Refused as refused:
        return refused.status, {"error": refused.message, "code": refused.code}
    if done["changed"]:
        notify([done["device_id"]])  # der Kanal des alten Zertifikats schließt (4409)
    return 200, {"protocol": PROTOCOL, "ok": True, "not_after": done["not_after"]}


# Bilder, die Agenten auf Auftrag hochgeladen haben: Auftrag -> (Gerät, Bytes, Format, Zeit). Nur im Speicher, kurz, begrenzt.
SHOTS, SHOTS_LOCK = {}, threading.Lock()
SHOT_MAX, SHOT_KEEP, SHOT_TTL = 2 * 1024 * 1024, 64, 120
SHOT_MAGIC = {"jpeg": b"\xff\xd8\xff", "png": b"\x89PNG\r\n\x1a\n"}


def store_shot(connect, print_, job, raw, content_type):
    """True, wenn das Bild zu einem offenen Bildauftrag genau dieses Geräts gehört und wirklich ein Bild ist."""
    fmt = {"image/jpeg": "jpeg", "image/png": "png"}.get(content_type)
    if not fmt or not raw or len(raw) > SHOT_MAX or not raw.startswith(SHOT_MAGIC[fmt]):
        return False
    with connect() as c:
        device_id = device_for(c, print_)
        row = device_id is not None and c.execute("SELECT 1 FROM agent_jobs WHERE id=? AND device_id=? AND action='screenshot' "
                                                  "AND status IN ('delivered','running')", (job, device_id)).fetchone()
    if not row:
        return False
    now = time.monotonic()
    with SHOTS_LOCK:
        for key in [k for k, v in SHOTS.items() if now - v[3] > SHOT_TTL]:
            del SHOTS[key]
        while len(SHOTS) >= SHOT_KEEP:
            del SHOTS[min(SHOTS, key=lambda k: SHOTS[k][3])]
        SHOTS[job] = (device_id, raw, fmt, now)
    return True


def take_shot(job):
    with SHOTS_LOCK:
        return SHOTS.pop(job, None)


class Handler(BaseHTTPRequestHandler):
    def handle(self):
        # Das Socket-Timeout beginnt mit jedem Byte neu; die Frist begrenzt die ganze Verbindung.
        self.timer = timer = threading.Timer(DEADLINE, self.abort)
        timer.daemon = True
        timer.start()
        try:
            self.connection.do_handshake()
            super().handle()
        except (OSError, ValueError) as error:
            LOG.info("Agent-Verbindung von %s abgebrochen: %s", self.client_address[0], error)
        finally:
            timer.cancel()

    def peer_open(self):
        """Der Client sendet nach seiner Meldung nichts mehr: lesbar heißt geschlossen (EOF) oder gestört."""
        try:
            return not select.select([self.connection], [], [], 0)[0]
        except (OSError, ValueError):
            return False

    def abort(self):
        try:
            # Am TLS-Objekt vorbei, das gerade im Anfrage-Thread benutzt wird.
            socket.socket.shutdown(self.connection, socket.SHUT_RDWR)
        except OSError:
            pass

    def do_POST(self):
        shot = re.fullmatch(r"/v1/screenshot/([0-9a-f]{32})", self.path)
        if shot:
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self.answer(400, {"error": "Anfrage ungültig"})
            if not 0 < length <= SHOT_MAX:
                return self.answer(413, {"error": "Bild zu groß"})
            print_ = fingerprint(self.connection.getpeercert(binary_form=True))
            with self.server.connect_db() as c:  # erst berechtigen, dann lesen
                device_id = device_for(c, print_)
                allowed = device_id is not None and c.execute("SELECT 1 FROM agent_jobs WHERE id=? AND device_id=? AND action='screenshot' "
                                                              "AND status IN ('delivered','running')", (shot.group(1), device_id)).fetchone()
            if not allowed:
                return self.answer(403, {"ok": False})
            raw = self.rfile.read(length)
            ok = store_shot(self.server.connect_db, print_, shot.group(1), raw,
                            (self.headers.get("Content-Type") or "").split(";")[0].strip())
            return self.answer(200 if ok else 403, {"ok": ok})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if self.path in ("/v1/renew", "/v1/renew/confirm") and 0 < length <= MAX_BODY:
                data = json.loads(self.rfile.read(length))
                print_ = fingerprint(self.connection.getpeercert(binary_form=True))
                if self.path == "/v1/renew":
                    return self.answer(*renew(self.server.connect_db, self.server.data_dir, self.server.names, print_, data, peer_not_after(self.connection)))
                return self.answer(*renew_confirm(self.server.connect_db, print_, data, peer_not_after(self.connection)))
            if self.path == "/v1/setup-report" and 0 < length <= MAX_BODY:
                data = json.loads(self.rfile.read(length))
                return self.answer(*onboarding.store_report(self.server.connect_db, fingerprint(self.connection.getpeercert(binary_form=True)), data))
            if self.path != "/v1/heartbeat" or not 0 < length <= MAX_BODY:
                return self.answer(404, {"error": "Nicht gefunden"})
            data = json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):
            return self.answer(400, {"error": "Meldung ungültig"})
        print_ = fingerprint(self.connection.getpeercert(binary_form=True))
        # Die Frist gilt bis zur geprüften Meldung, nicht für das anschließende Warten auf Aufträge.
        self.answer(*heartbeat(self.server.connect_db, print_, data, self.timer.cancel, self.client_address[0], self.peer_open, peer_not_after(self.connection)))

    def do_GET(self):
        """Update-Paket für genau den Agenten, dem ein Auftrag für diese Version zugestellt wurde (mTLS, Port 8444); /v1/setup-extras für Reparaturen."""
        if self.path == "/v1/setup-extras":
            print_ = fingerprint(self.connection.getpeercert(binary_form=True))
            with self.server.connect_db() as c:
                device_id = device_for(c, print_)
            if device_id is None or not EXTRAS_HOOK:
                return self.answer(403, {"error": "Zertifikat ist nicht (mehr) zugelassen"})
            return self.answer(200, EXTRAS_HOOK(device_id))
        match = re.fullmatch(r"/v1/update/([0-9.]{5,20})/(manifest\.json|manifest\.sig|package\.tar\.gz)", self.path)
        if not match:
            return self.answer(404, {"error": "Nicht gefunden"})
        print_ = fingerprint(self.connection.getpeercert(binary_form=True))
        version, name = match.groups()
        with self.server.connect_db() as c:
            device_id = device_for(c, print_)
            if device_id is None:
                return self.answer(403, {"error": "Zertifikat ist nicht (mehr) zugelassen"})
            job = c.execute("SELECT 1 FROM agent_update_jobs WHERE device_id=? AND kind='update' AND target_version=? AND delivered_at IS NOT NULL "
                            "AND state IN ('downloading','verifying')", (device_id, version)).fetchone()
            path = agent_update.package_file(c, version, name) if job else None
        if not path:
            return self.answer(404, {"error": "Nicht gefunden"})
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def answer(self, status, value):
        raw = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, address, context, connect_db, limits=None):
        self.context, self.connect_db = context, connect_db
        self.data_dir, self.names = (limits or {}).get("data_dir"), (limits or {}).get("server_names", [])
        # Hinter NAT teilen sich alle Clients eine Adresse: per_address dann in agent.json erhöhen (docs/HARDWARE_REQUIREMENTS.md).
        self.max_connections = (limits or {}).get("max_connections", MAX_CONNECTIONS)
        self.per_address = (limits or {}).get("per_address", PER_ADDRESS)
        self.lock, self.active = threading.Lock(), {}
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)

    def get_request(self):
        sock, address = self.socket.accept()
        sock.settimeout(DEADLINE)
        # Handschlag erst im Anfrage-Thread, sonst blockiert ein stummer Client die Annahme.
        return self.context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), address

    def process_request(self, request, client_address):
        address = client_address[0]
        with self.lock:
            full = sum(self.active.values()) >= self.max_connections or self.active.get(address, 0) >= self.per_address
            if not full:
                self.active[address] = self.active.get(address, 0) + 1
        if full:
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.release(address)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.release(client_address[0])

    def release(self, address):
        with self.lock:
            self.active[address] -= 1
            if not self.active[address]:
                del self.active[address]


def make_server(settings, data_dir, connect_db):
    if settings.get("engine") == "async":
        import agent_async  # eigenes Modul: Ereignisschleife statt eines Threads je Verbindung (docs/PERFORMANCE_OPTIMIZATION.md)
        return agent_async.make_server(settings, data_dir, connect_db)
    directory = ensure_pki(data_dir, settings["server_names"])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_cert_chain(directory / "server.crt", directory / "server.key")
    context.load_verify_locations(directory / "ca.crt")
    return Server((settings["bind"], settings["port"]), context, connect_db, {**settings, "data_dir": data_dir})


def start(data_dir, connect_db):
    """Empfang im Hintergrund starten, falls eingerichtet. Ein Fehler hält die Weboberfläche nicht auf."""
    settings = config()
    if not settings:
        return None
    try:
        server = make_server(settings, data_dir, connect_db)
    except (OSError, RuntimeError, ssl.SSLError, subprocess.SubprocessError) as error:
        LOG.error("Agent-Empfang nicht gestartet: %s", error)
        return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    LOG.info("Agent-Empfang auf Port %s", settings["port"])
    return server
