"""Systemzustand des Servers für den Dashboard-Bereich „Systemzustand“ (docs/SERVER_MONITORING.md).

Liest ausschließlich vorhandene Linux-Quellen (/proc, statvfs, `systemctl is-active`) und die eigene Datenbank; kein zusätzlicher
Dienst, keine Abtastung im Hintergrund. Raten (CPU, Netz) entstehen aus dem Abstand zweier Abrufe. Fehlt eine Quelle (z. B. /proc auf
macOS in der Entwicklung), meldet das Feld `null`, nie einen erfundenen Wert.
"""
import contextlib, json, os, platform, shutil, sqlite3, subprocess, sys, threading, time
from pathlib import Path

PROC = Path(os.getenv("SCHULLINUX_PROC", "/proc"))
SERVICES = ("schullinux", "nginx")  # weitere Dienste nur, wenn sie eingerichtet sind (siehe extra_services)
LOCK = threading.Lock()
LAST = {"cpu": None, "net": None}
SERVICE_CACHE = {"at": 0.0, "value": {}}
SERVICE_TTL = 15
ACTIVITY, ACTIVITY_LOCK = {}, threading.Lock()  # laufende Vorgänge: "upload", "download", "zip", "verteilen", "anfragen"
MIN_RATE_WINDOW = 1.0  # kürzere Abstände liefern keine verlässliche Rate; dann gilt der vorige Wert


@contextlib.contextmanager
def activity(kind):
    """Zählt einen laufenden Vorgang (Upload, Download, ZIP-Erstellung, Verteilung) für die Anzeige."""
    with ACTIVITY_LOCK:
        ACTIVITY[kind] = ACTIVITY.get(kind, 0) + 1
    try:
        yield
    finally:
        with ACTIVITY_LOCK:
            ACTIVITY[kind] -= 1


def activity_counts():
    with ACTIVITY_LOCK:
        return dict(ACTIVITY)


def _read(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def cpu_times():
    text = _read(PROC / "stat")
    if not text or not text.startswith("cpu "):
        return None
    values = [int(x) for x in text.splitlines()[0].split()[1:9]]
    idle = values[3] + values[4]  # idle + iowait
    return sum(values), idle


def cpu_state(now):
    cores = os.cpu_count()
    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        load = None
    with LOCK:
        first = LAST["cpu"] is None
    if first and cpu_times():
        # Erster Abruf seit dem Start: kurz zweimal messen, damit sofort ein Wert erscheint.
        with LOCK:
            LAST["cpu"] = (*cpu_times(), now - 1)
        time.sleep(0.25)
        now += 0.25
    sample, percent = cpu_times(), None
    with LOCK:
        previous = LAST["cpu"]
        if sample is None:
            pass
        elif previous is None:
            LAST["cpu"] = (*sample, now)
        elif now - previous[2] >= MIN_RATE_WINDOW or first:
            if sample[0] > previous[0]:
                percent = round(100 * (1 - (sample[1] - previous[1]) / (sample[0] - previous[0])), 1)
            LAST["cpu"], LAST["cpu_percent"] = (*sample, now), percent
        else:
            percent = LAST.get("cpu_percent")
    return {"percent": percent, "cores": cores, "load": load}


def memory_state():
    text = _read(PROC / "meminfo")
    if not text:
        return {"total": None, "available": None, "used": None, "percent": None, "swap_total": None, "swap_used": None}
    kib = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts:
            kib[key] = int(parts[0]) * 1024
    total, available = kib.get("MemTotal"), kib.get("MemAvailable")
    used = total - available if total is not None and available is not None else None
    swap_total, swap_free = kib.get("SwapTotal"), kib.get("SwapFree")
    return {"total": total, "available": available, "used": used,
            "percent": round(100 * used / total, 1) if used is not None and total else None,
            "swap_total": swap_total, "swap_used": swap_total - swap_free if swap_total is not None and swap_free is not None else None}


def process_state():
    status = _read(PROC / "self" / "status") or ""
    rss = threads = None
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            rss = int(line.split()[1]) * 1024
        elif line.startswith("Threads:"):
            threads = int(line.split()[1])
    try:
        files = len(os.listdir(PROC / "self" / "fd"))
    except OSError:
        files = None
    return {"rss": rss, "threads": threads if threads is not None else threading.active_count(), "open_files": files}


def disk_entry(path):
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return {"path": str(path), "total": usage.total, "used": usage.used, "free": usage.free,
            "percent": round(100 * usage.used / usage.total, 1) if usage.total else None}


def tree_size(path, limit=20000):
    """Größe eines Verzeichnisses (Uploads, Sicherungen); bricht nach `limit` Einträgen ab, damit ein Abruf nie lange dauert."""
    total, seen = 0, 0
    try:
        stack = [str(path)]
        while stack:
            with os.scandir(stack.pop()) as it:
                for entry in it:
                    seen += 1
                    if seen > limit:
                        return None
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
    except OSError:
        return None if not total else total
    return total


def disk_state(data_dir, db_path):
    def size(p):
        try:
            return os.stat(p).st_size
        except OSError:
            return None
    db = Path(db_path)
    return {"data": disk_entry(data_dir), "root": disk_entry("/"),
            "database": {"file": size(db), "wal": size(str(db) + "-wal"), "uploads": tree_size(Path(data_dir) / "uploads")}}


def network_state(now):
    text = _read(PROC / "net" / "dev")
    if not text:
        return {"rx_bytes": None, "tx_bytes": None, "rx_rate": None, "tx_rate": None, "interfaces": []}
    interfaces, rx_total, tx_total = [], 0, 0
    for line in text.splitlines()[2:]:
        name, _, rest = line.partition(":")
        name, fields = name.strip(), rest.split()
        if not name or name == "lo" or len(fields) < 9:
            continue
        rx, tx = int(fields[0]), int(fields[8])
        interfaces.append({"name": name, "rx_bytes": rx, "tx_bytes": tx})
        rx_total, tx_total = rx_total + rx, tx_total + tx
    rx_rate = tx_rate = None
    with LOCK:
        previous = LAST["net"]
        if previous is None or now - previous[2] >= MIN_RATE_WINDOW:
            if previous is not None and rx_total >= previous[0] and tx_total >= previous[1]:
                span = now - previous[2]
                rx_rate, tx_rate = int((rx_total - previous[0]) / span), int((tx_total - previous[1]) / span)
                LAST["net_rate"] = (rx_rate, tx_rate)
            LAST["net"] = (rx_total, tx_total, now)
        elif LAST.get("net_rate"):
            rx_rate, tx_rate = LAST["net_rate"]
    return {"rx_bytes": rx_total, "tx_bytes": tx_total, "rx_rate": rx_rate, "tx_rate": tx_rate, "interfaces": interfaces}


def service_active(name):
    try:
        done = subprocess.run(["systemctl", "is-active", name], capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unbekannt"
    answer = done.stdout.strip()
    return answer if answer in ("active", "inactive", "failed", "activating", "deactivating") else "unbekannt"


def service_state(extra=()):
    """Zustand der Dienste, höchstens alle SERVICE_TTL Sekunden neu abgefragt."""
    now = time.monotonic()
    names = list(SERVICES) + [x for x in extra if x not in SERVICES]
    with LOCK:
        cached = SERVICE_CACHE["value"]
        if now - SERVICE_CACHE["at"] < SERVICE_TTL and set(cached) == set(names):
            return dict(cached)
    value = {name: service_active(name) for name in names}
    with LOCK:
        SERVICE_CACHE.update(at=now, value=value)
    return dict(value)


def uptime_seconds():
    text = _read(PROC / "uptime")
    try:
        return int(float(text.split()[0])) if text else None
    except (ValueError, IndexError):
        return None


def os_name():
    for line in (_read("/etc/os-release") or "").splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.partition("=")[2].strip().strip('"')
    return platform.platform()


def database_state(c):
    journal = c.execute("PRAGMA journal_mode").fetchone()[0]
    return {"journal_mode": journal, "pages": c.execute("PRAGMA page_count").fetchone()[0], "page_size": c.execute("PRAGMA page_size").fetchone()[0]}


def agent_state(c, agent_server, now):
    counts = {"verbunden": 0, "getrennt": 0, "gesperrt": 0}
    versions = {}
    newest = None
    for item in agent_server.list_agents(c):
        counts[item["state"]] = counts.get(item["state"], 0) + 1
        versions[item["version"] or "unbekannt"] = versions.get(item["version"] or "unbekannt", 0) + 1
        if item["last_seen_at"]:
            newest = max(newest or 0, item["last_seen_at"])
    channels = len(agent_server.CHANNEL_DEVICES)
    # 0.17.0: persistent = offener WebSocket-Kanal; Langabfrage = verbundene Agenten ohne Kanal; Verbindungsfehler = getrennte Geräte mit Agent.
    return {**counts, "gesamt": sum(counts.values()), "versionen": versions, "kanaele": channels, "persistent": channels,
            "langabfrage": max(0, counts["verbunden"] - channels), "verbindungsfehler": counts["getrennt"],
            "letzte_meldung_vor_s": None if newest is None else max(0, int(now - newest))}


def job_state(c, now):
    queue = {r[0]: r[1] for r in c.execute("SELECT status,COUNT(*) FROM agent_jobs WHERE status IN ('pending','delivered','running') GROUP BY status")}
    oldest = c.execute("SELECT MIN(created_at) FROM agent_jobs WHERE status IN ('pending','delivered','running')").fetchone()[0]
    recent = {r[0]: r[1] for r in c.execute("SELECT status,COUNT(*) FROM agent_jobs WHERE finished_at>? GROUP BY status", (int(now) - 3600,))}
    updates = c.execute("SELECT COUNT(*) FROM agent_update_jobs WHERE state IN ('scheduled','waiting','running','installing')").fetchone()[0]
    return {"offen": {k: queue.get(k, 0) for k in ("pending", "delivered", "running")}, "offen_gesamt": sum(queue.values()),
            "aeltester_offener_s": None if oldest is None else max(0, int(now) - oldest),
            "letzte_stunde": recent, "agent_updates_offen": updates}


def live_state(c, now):
    rows = c.execute("SELECT mode,COUNT(*) FROM live_sessions WHERE ended_at IS NULL AND renewed_at>? GROUP BY mode", (int(now) - 60,)).fetchall()
    modes = {r[0]: r[1] for r in rows}
    return {"ansehen": modes.get("ansehen", 0), "vorschau": modes.get("vorschau", 0), "steuern": modes.get("steuern", 0), "gesamt": sum(modes.values())}


def snapshot(connect, agent_server, data_dir, db_path, version, extra_services=()):
    """Gesamtzustand für /api/system. `connect` liefert eine Datenbankverbindung (Kontextmanager)."""
    now, wall = time.monotonic(), time.time()
    with connect() as c:
        agents, jobs, live, database = agent_state(c, agent_server, wall), job_state(c, wall), live_state(c, wall), database_state(c)
        transfers = c.execute("SELECT COUNT(*) FROM transfers WHERE created_at>?", (time.strftime("%Y-%m-%d", time.gmtime(wall - 86400)),)).fetchone()[0]
    counts = activity_counts()
    return {
        "zeit": int(wall), "cpu": cpu_state(now), "arbeitsspeicher": memory_state(), "prozess": process_state(),
        "speicherplatz": disk_state(data_dir, db_path), "netzwerk": network_state(now),
        "agenten": agents, "auftraege": jobs, "live": live,
        "dateiuebertragungen": {"aktiv": {k: counts.get(k, 0) for k in ("upload", "download", "zip", "verteilen")}, "letzte_24h": transfers},
        "anfragen_aktiv": counts.get("anfragen", 0), "datenbank": database,
        "dienste": service_state(extra_services),
        "version": {"server": version, "python": platform.python_version(), "sqlite": sqlite3.sqlite_version, "system": os_name(),
                    "kernel": platform.release(), "architektur": platform.machine(), "laufzeit_s": uptime_seconds()},
    }
