"""Lebenszyklus der Agentenzertifikate 0.17.0 (Architekturvertrag 8.2, 8.3, 8.5). Nur Standardbibliothek, importiert kein Projektmodul.

Einziger Ort mit SQL auf agents.certificate_fingerprint (außer Registrierung und Migration): alle Prüfungen laufen über authenticate().
Zustände: pending -> active (nur durch Bestätigung über eine neue TLS-Verbindung), active -> retiring (Nachfolger bestätigt),
active|retiring -> revoked, pending -> revoked (24 h, Widerruf, neuer Antrag), retiring -> revoked (7 Tage).
"Abgelaufen" ist kein Zustand, sondern not_after < jetzt. Invariante: agents.certificate_fingerprint = aktiver Fingerabdruck.
Aufrufer öffnen die Verbindung (with connect() as c) und beenden sie; Funktionen, die schreiben, nutzen eine kurze BEGIN-IMMEDIATE-Transaktion."""
import json, secrets, ssl, time

DAYS_LEAF = 825
DAY = 86400
RENEW_WINDOW = 60 * DAY
PENDING_TTL = DAY
RETIRE_TTL = 7 * DAY
RENEW_INTERVAL = DAY
CAPABILITY = "cert-renew/1"
PURPOSES = ("agent", "renew", "confirm")

DDL = (
    "CREATE TABLE IF NOT EXISTS agent_certs(fingerprint TEXT PRIMARY KEY,device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,"
    "state TEXT NOT NULL CHECK(state IN ('active','pending','retiring','revoked')),serial TEXT NOT NULL DEFAULT '',"
    "not_before INTEGER,not_after INTEGER,not_after_source TEXT NOT NULL DEFAULT 'estimated' CHECK(not_after_source IN ('signed','peer','estimated')),"
    "renewed_from TEXT REFERENCES agent_certs(fingerprint),renewal_id TEXT UNIQUE,created_at INTEGER NOT NULL,activated_at INTEGER,"
    "retire_until INTEGER,revoked_at INTEGER,revoke_reason TEXT NOT NULL DEFAULT '',key_id TEXT NOT NULL DEFAULT '',certificate TEXT NOT NULL DEFAULT '')",
    "CREATE UNIQUE INDEX IF NOT EXISTS agent_certs_one_active ON agent_certs(device_id) WHERE state='active'",
    "CREATE UNIQUE INDEX IF NOT EXISTS agent_certs_one_pending ON agent_certs(device_id) WHERE state='pending'",
    "CREATE INDEX IF NOT EXISTS agent_certs_device ON agent_certs(device_id,state)",
)


class Refused(Exception):
    """Abgelehnt. status 403 (nicht zugelassen) oder 409 (abgelöst: retiring bzw. nicht fällig) beziehungsweise 429 (zu häufig)."""

    def __init__(self, status, code, message=""):
        super().__init__(message or code)
        self.status, self.code, self.message = status, code, message or code


def now_s():
    return int(time.time())


def _table(c, name):
    return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def migrate(c):
    """Idempotent. Füllt aus agents nach (Quelle 'estimated'; der nächste TLS-Handschlag überschreibt mit 'peer')."""
    c.execute(DDL[0])
    if _table(c, "agents") and _table(c, "devices"):
        # Invariante agents.certificate_fingerprint = aktives Zertifikat: die in agents referenzierte Zeile gewinnt, weitere aktive Zeilen
        # des Geräts werden mit Grund widerrufen (vor dem Anlegen des Eindeutigkeitsindex, damit eine zweite aktive Zeile nicht still bleibt).
        for device_id, fp in c.execute("SELECT a.device_id,a.certificate_fingerprint FROM agents a WHERE a.status='active' AND a.certificate_fingerprint IS NOT NULL "
                                       "AND EXISTS(SELECT 1 FROM devices d WHERE d.id=a.device_id)").fetchall():
            own = c.execute("SELECT state FROM agent_certs WHERE fingerprint=?", (fp,)).fetchone()
            if own is None or own[0] == "active":
                c.execute("UPDATE agent_certs SET state='revoked',revoked_at=?,revoke_reason='migration-superseded' WHERE device_id=? AND state='active' AND fingerprint<>?",
                          (now_s(), device_id, fp))
    for statement in DDL[1:]:
        c.execute(statement)
    if _table(c, "agents") and _table(c, "devices"):
        c.execute("INSERT OR IGNORE INTO agent_certs(fingerprint,device_id,state,not_before,not_after,not_after_source,created_at,activated_at,"
                  "revoked_at,revoke_reason) SELECT a.certificate_fingerprint,a.device_id,CASE a.status WHEN 'active' THEN 'active' ELSE 'revoked' END,"
                  "a.enrolled_at,a.enrolled_at+?,'estimated',a.enrolled_at,a.enrolled_at,CASE a.status WHEN 'active' THEN NULL ELSE a.enrolled_at END,"
                  "CASE a.status WHEN 'active' THEN '' ELSE 'migration' END FROM agents a WHERE EXISTS(SELECT 1 FROM devices d WHERE d.id=a.device_id)",
                  (DAYS_LEAF * DAY,))
    c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
    c.execute("INSERT OR IGNORE INTO schema_migrations(version,applied_at) VALUES('0.17.0-certs',?)", (str(now_s()),))


def not_after_of(peercert):
    """notAfter aus ssl.SSLSocket.getpeercert() (Wörterbuch) als Sekunden, sonst None."""
    try:
        return int(ssl.cert_time_to_seconds(peercert["notAfter"]))
    except (KeyError, TypeError, ValueError):
        return None


def _revoke(c, where, args, reason, now):
    return c.execute(f"UPDATE agent_certs SET state='revoked',revoked_at=?,revoke_reason=? WHERE state<>'revoked' AND {where}", (now, reason, *args)).rowcount


def _adopt(c, fp, now):
    """Zertifikat steht nur in agents (Rückfall auf 0.16.0 und erneutes Upgrade, oder Zeile ohne Migration): Eintrag nachziehen.
    Der Eintrag in agents ist dann maßgeblich; sonstige Zertifikate des Geräts werden dabei widerrufen."""
    if not _table(c, "agents") or not _table(c, "devices"):
        return None
    row = c.execute("SELECT a.device_id,a.status,a.enrolled_at FROM agents a JOIN devices d ON d.id=a.device_id WHERE a.certificate_fingerprint=?", (fp,)).fetchone()
    if not row:
        return None
    device_id, status, enrolled = row[0], row[1], row[2] or now
    if status == "active":
        _revoke(c, "device_id=?", (device_id,), "superseded", now)
    c.execute("INSERT OR IGNORE INTO agent_certs(fingerprint,device_id,state,not_before,not_after,not_after_source,created_at,activated_at,revoked_at,revoke_reason) "
              "VALUES(?,?,?,?,?,'estimated',?,?,?,?)",
              (fp, device_id, "active" if status == "active" else "revoked", enrolled, enrolled + DAYS_LEAF * DAY, enrolled, enrolled,
               None if status == "active" else now, "" if status == "active" else "migration"))
    return True


def _load(c, fp):
    return c.execute("SELECT ac.device_id,ac.state,ac.not_after,ac.not_after_source,ac.renewed_from,a.status,d.enabled,a.certificate_fingerprint "
                     "FROM agent_certs ac LEFT JOIN agents a ON a.device_id=ac.device_id LEFT JOIN devices d ON d.id=ac.device_id "
                     "WHERE ac.fingerprint=?", (fp,)).fetchone()


def authenticate(c, fp, purpose, peer_not_after=None, now=None):
    """Geräte-ID zu einem Fingerabdruck oder Refused. purpose: 'agent' und 'renew' nur für active, 'confirm' nur für pending
    (und active mit renewed_from, damit eine wiederholte Bestätigung idempotent bleibt). retiring -> 409, sonst 403.
    peer_not_after (Sekunden, aus dem TLS-Zertifikat) aktualisiert not_after mit Quelle 'peer'. Ein geschätztes Ablaufdatum
    ('estimated') lehnt nie ab: der TLS-Handschlag hat die Gültigkeit bereits geprüft."""
    if purpose not in PURPOSES:
        raise ValueError("purpose")
    now = int(time.time()) if now is None else int(now)
    row = _load(c, fp)
    if row is None and _adopt(c, fp, now):
        row = _load(c, fp)
    if row is None:
        raise Refused(403, "unknown", "Zertifikat ist nicht (mehr) zugelassen")
    device_id, state, not_after, source, renewed_from, agent_status, enabled, agent_fp = row
    if peer_not_after is not None and state != "revoked" and (not_after != peer_not_after or source != "peer"):
        c.execute("UPDATE agent_certs SET not_after=?,not_after_source='peer' WHERE fingerprint=?", (int(peer_not_after), fp))
        not_after, source = int(peer_not_after), "peer"
    if state == "revoked" or agent_status != "active":
        raise Refused(403, "revoked", "Zertifikat ist nicht (mehr) zugelassen")
    if state == "retiring":
        raise Refused(409, "superseded", "Zertifikat wurde durch ein neueres abgelöst")
    if purpose != "confirm" and state == "active" and agent_fp != fp:
        raise Refused(403, "state", "Zertifikat ist nicht (mehr) zugelassen")  # agents verweist auf ein anderes Zertifikat
    wanted = ("pending",) if purpose == "confirm" else ("active",)
    if not (state in wanted or (purpose == "confirm" and state == "active" and renewed_from)):
        raise Refused(403, "state", "Zertifikat ist nicht (mehr) zugelassen")
    if purpose != "agent" and not enabled:
        raise Refused(403, "disabled", "Gerät ist nicht aktiv")
    if source != "estimated" and not_after is not None and not_after <= now:
        raise Refused(403, "expired", "Zertifikat ist abgelaufen")
    return device_id


def check(c, fp, purpose="agent", peer_not_after=None, now=None):
    """Wie authenticate, aber ohne Ausnahme: (Geräte-ID, 200) oder (None, 403|409)."""
    try:
        return authenticate(c, fp, purpose, peer_not_after, now), 200
    except Refused as refused:
        return None, refused.status


def state_of(c, fp):
    """Zustand für den Kanal: 'active', 'retiring' (-> 4409), sonst 'revoked' (-> 4403). Ohne Ausnahme."""
    row = _load(c, fp)
    if row is None:
        return "revoked"
    if row[1] == "retiring":
        return "retiring"
    return "active" if row[1] == "active" and row[5] == "active" and row[7] == fp else "revoked"


def revoke_all(c, device_id, reason="revoked", now=None):
    """Alle Zertifikate des Geräts (auch pending und retiring) widerrufen; gehört in die Transaktion des Widerrufs."""
    return _revoke(c, "device_id=?", (device_id,), reason, now if now is not None else now_s())


def forget(c, device_id):
    c.execute("DELETE FROM agent_certs WHERE device_id=?", (device_id,))


def reenroll(c, device_id, fp, now=None, not_after=None):
    """Neue Registrierung desselben Geräts (Code gebunden an die Geräte-ID): alle alten Zertifikate widerrufen, neues active.
    Läuft in der Transaktion von enroll(); Geräte-ID und Raum bleiben, agents.certificate_fingerprint setzt der Aufrufer."""
    now = now if now is not None else now_s()
    _revoke(c, "device_id=?", (device_id,), "reenroll", now)
    c.execute("INSERT INTO agent_certs(fingerprint,device_id,state,not_before,not_after,not_after_source,created_at,activated_at) "
              "VALUES(?,?,'active',?,?,'signed',?,?) ON CONFLICT(fingerprint) DO UPDATE SET device_id=excluded.device_id,state='active',"
              "not_before=excluded.not_before,not_after=excluded.not_after,not_after_source='signed',activated_at=excluded.activated_at,"
              "revoked_at=NULL,revoke_reason='',renewed_from=NULL,renewal_id=NULL",
              (fp, device_id, now, not_after if not_after is not None else now + DAYS_LEAF * DAY, now, now))


def sweep(c, now=None):
    """pending älter als 24 h -> revoked; retiring nach 7 Tagen -> revoked."""
    now = now if now is not None else now_s()
    pending = _revoke(c, "state='pending' AND created_at<=?", (now - PENDING_TTL,), "expired", now)
    retiring = _revoke(c, "state='retiring' AND retire_until<=?", (now,), "retired", now)
    return {"pending": pending, "retiring": retiring}


def _response(row, ca):
    return {"renewal_id": row[0], "certificate": row[1], "ca": ca, "not_after": row[2], "fingerprint": row[3]}


def begin_renewal(c, device_id, fp, csr, key_id, sign, ca, now=None, window=RENEW_WINDOW):
    """Antrag auf ein Nachfolgezertifikat. fp: aktives Zertifikat der TLS-Verbindung (zuvor authenticate(..., 'renew')).
    key_id: Hash des öffentlichen Schlüssels des Antrags (der Aufrufer prüft das Format: EC P-256).
    sign(csr) -> (Zertifikat-PEM, Fingerabdruck, CA-PEM) ist agent_server.sign_client (certlife importiert agent_server nicht);
    ca ist nur der Rückgabewert für wiederholte Anträge. Wirft Refused(409 'not_due'|429 'rate'|403). Gibt
    {renewal_id, certificate, ca, not_after, fingerprint} zurück. Gleicher Schlüssel -> dasselbe pending (idempotent);
    anderer Schlüssel ersetzt es (das alte wird revoked). Ein Ersatz zählt als der eine Antrag der letzten 24 h (danach 429)."""
    now = int(time.time()) if now is None else int(now)
    if c.in_transaction:
        c.commit()  # z. B. Peer-Ablaufdatum aus authenticate

    def prepare():
        c.execute("BEGIN IMMEDIATE")
        sweep(c, now)
        cur = c.execute("SELECT state,not_after,not_after_source,device_id FROM agent_certs WHERE fingerprint=?", (fp,)).fetchone()
        if not cur or cur[0] != "active" or cur[3] != device_id:
            raise Refused(403, "state", "Zertifikat ist nicht (mehr) zugelassen")
        if cur[1] is not None and cur[2] != "estimated" and cur[1] <= now:
            raise Refused(403, "expired", "Zertifikat ist abgelaufen")
        pending = c.execute("SELECT renewal_id,certificate,not_after,fingerprint,key_id FROM agent_certs WHERE device_id=? AND state='pending'", (device_id,)).fetchone()
        if pending and pending[4] == key_id:
            return _response(pending, ca)
        if cur[1] is not None and cur[1] - now > window:
            raise Refused(409, "not_due", "Erneuerung noch nicht fällig")
        recent = c.execute("SELECT COUNT(*) FROM agent_certs WHERE device_id=? AND renewal_id IS NOT NULL AND created_at>? AND state<>'pending'",
                           (device_id, now - RENEW_INTERVAL)).fetchone()[0]
        if recent:
            raise Refused(429, "rate", "Zu viele Anträge; bitte später erneut versuchen")
        return None

    try:
        done = prepare()
        c.commit()
    except BaseException:
        c.rollback()
        raise
    if done:
        return done
    certificate, new_fp, ca_pem = sign(csr)  # openssl außerhalb der Transaktion
    renewal_id = secrets.token_hex(16)
    try:
        c.execute("BEGIN IMMEDIATE")
        again = prepare_second(c, device_id, fp, key_id, now, ca_pem)
        if again:
            c.commit()
            return again
        c.execute("UPDATE agent_certs SET state='revoked',revoked_at=?,revoke_reason='replaced' WHERE device_id=? AND state='pending'", (now, device_id))
        not_after = now + DAYS_LEAF * DAY
        c.execute("INSERT INTO agent_certs(fingerprint,device_id,state,not_before,not_after,not_after_source,renewed_from,renewal_id,created_at,key_id,certificate) "
                  "VALUES(?,?,'pending',?,?,'signed',?,?,?,?,?)", (new_fp, device_id, now, not_after, fp, renewal_id, now, key_id, certificate))
        c.commit()
    except BaseException:
        c.rollback()
        raise
    return {"renewal_id": renewal_id, "certificate": certificate, "ca": ca_pem, "not_after": not_after, "fingerprint": new_fp}


def prepare_second(c, device_id, fp, key_id, now, ca):
    """Zweite Prüfung unter Sperre (nach dem Signieren): inzwischen widerrufen, ersetzt oder bereits gleiches pending?"""
    cur = c.execute("SELECT state FROM agent_certs WHERE fingerprint=?", (fp,)).fetchone()
    if not cur or cur[0] != "active":
        raise Refused(403, "state", "Zertifikat ist nicht (mehr) zugelassen")
    if not c.execute("SELECT 1 FROM agents a JOIN devices d ON d.id=a.device_id WHERE a.device_id=? AND a.status='active' AND d.enabled=1 AND a.certificate_fingerprint=?",
                     (device_id, fp)).fetchone():
        raise Refused(403, "revoked", "Zertifikat ist nicht (mehr) zugelassen")
    pending = c.execute("SELECT renewal_id,certificate,not_after,fingerprint,key_id FROM agent_certs WHERE device_id=? AND state='pending'", (device_id,)).fetchone()
    if pending and pending[4] == key_id:
        return _response(pending, ca)
    recent = c.execute("SELECT COUNT(*) FROM agent_certs WHERE device_id=? AND renewal_id IS NOT NULL AND created_at>? AND state<>'pending'",
                       (device_id, now - RENEW_INTERVAL)).fetchone()[0]
    if recent:
        raise Refused(429, "rate", "Zu viele Anträge; bitte später erneut versuchen")
    return None


def confirm_renewal(c, fp, renewal_id, previous_fingerprint, now=None, peer_not_after=None):
    """Bestätigung über die neue TLS-Verbindung (fp = Zertifikat dieser Verbindung, zuvor authenticate(..., 'confirm')).
    In einer Transaktion: pending -> active, bisheriges active -> retiring (7 Tage), agents.certificate_fingerprint neu.
    Wiederholung ist idempotent. Gibt {device_id, not_after, changed} zurück; Refused(403) bei falscher ID oder falschem Vorgänger."""
    now = int(time.time()) if now is None else int(now)
    if not isinstance(renewal_id, str) or not isinstance(previous_fingerprint, str):
        raise Refused(403, "request", "Bestätigung ungültig")
    if c.in_transaction:
        c.commit()
    try:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT device_id,state,renewal_id,renewed_from,created_at,not_after FROM agent_certs WHERE fingerprint=?", (fp,)).fetchone()
        if not row or not secrets.compare_digest(str(row[2] or ""), renewal_id) or row[3] != previous_fingerprint:
            raise Refused(403, "request", "Bestätigung ungültig")
        device_id, state = row[0], row[1]
        if not c.execute("SELECT 1 FROM agents a JOIN devices d ON d.id=a.device_id WHERE a.device_id=? AND a.status='active' AND d.enabled=1 AND (a.certificate_fingerprint=? OR a.certificate_fingerprint=?)", (device_id, previous_fingerprint, fp)).fetchone():
            raise Refused(403, "revoked", "Gerät ist nicht aktiv oder Zertifikat widerrufen")  # unter der Transaktion erneut geprüft
        if state == "active":
            c.commit()
            return {"device_id": device_id, "not_after": row[5], "changed": False}
        if state != "pending" or row[4] <= now - PENDING_TTL:
            raise Refused(403, "state", "Zertifikat ist nicht (mehr) zugelassen")
        old = c.execute("SELECT state FROM agent_certs WHERE fingerprint=? AND device_id=?", (previous_fingerprint, device_id)).fetchone()
        if not old or old[0] != "active":
            raise Refused(403, "previous", "Bestätigung ungültig")
        c.execute("UPDATE agent_certs SET state='retiring',retire_until=? WHERE fingerprint=?", (now + RETIRE_TTL, previous_fingerprint))
        c.execute("UPDATE agent_certs SET state='active',activated_at=? WHERE fingerprint=?", (now, fp))
        c.execute("UPDATE agents SET certificate_fingerprint=? WHERE device_id=?", (fp, device_id))
        c.commit()
    except BaseException:
        c.rollback()
        raise
    return {"device_id": device_id, "not_after": row[5], "changed": True}


def status(c, device_id, now=None, supports=None, window=RENEW_WINDOW):
    """Anzeige in der Geräteverwaltung: state ok|bald|abgelaufen|ausstehend|nicht unterstützt, not_after, last_renewal, error, warn.
    supports=None: aus agents.capabilities ('cert-renew/1') ermitteln."""
    now = int(time.time()) if now is None else int(now)
    active = c.execute("SELECT not_after,not_after_source,activated_at,renewed_from FROM agent_certs WHERE device_id=? AND state='active'", (device_id,)).fetchone()
    if not active:
        return {"state": "abgelaufen", "not_after": None, "not_after_source": "", "last_renewal": None, "error": "Kein gültiges Zertifikat", "warn": True}
    if supports is None:
        caps = c.execute("SELECT capabilities FROM agents WHERE device_id=?", (device_id,)).fetchone()
        try:
            supports = CAPABILITY in json.loads(caps[0]) if caps else False
        except (TypeError, ValueError):
            supports = False
    not_after = active[0]
    last = c.execute("SELECT MAX(activated_at) FROM agent_certs WHERE device_id=? AND renewed_from IS NOT NULL AND state IN ('active','retiring','revoked') "
                     "AND activated_at IS NOT NULL", (device_id,)).fetchone()[0]
    failed = c.execute("SELECT revoke_reason,created_at FROM agent_certs WHERE device_id=? AND renewal_id IS NOT NULL AND state='revoked' AND activated_at IS NULL "
                       "ORDER BY created_at DESC LIMIT 1", (device_id,)).fetchone()
    pending = c.execute("SELECT 1 FROM agent_certs WHERE device_id=? AND state='pending'", (device_id,)).fetchone()
    remaining_ok = not_after is None or not_after - now > window
    if not_after is not None and not_after <= now:
        state = "abgelaufen"
    elif pending:
        state = "ausstehend"
    elif not supports:
        state = "nicht unterstützt"
    else:
        state = "ok" if remaining_ok else "bald"
    error = ""
    # Nur ein Fehlschlag nach der Aktivierung des jetzigen Zertifikats zählt; ältere Anträge sind erledigt (C17-023).
    if failed and active[2] is not None and failed[1] >= active[2] and not remaining_ok:
        error = {"expired": "Erneuerung nicht bestätigt", "replaced": "Antrag ersetzt", "revoked": "Antrag widerrufen"}.get(failed[0], "Erneuerung fehlgeschlagen")
    return {"state": state, "not_after": not_after, "not_after_source": active[1], "last_renewal": last, "error": error, "warn": not remaining_ok}
