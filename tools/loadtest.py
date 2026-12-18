#!/usr/bin/env python3
"""Simulierter Lasttest für Agent-Aufträge (0.12.0). Kein TLS, kein Netz, kein Veyon, keine echten Clients.

Simulierte Agenten (je ein Thread) melden sich per `agent_server.heartbeat` mit Long-Poll, führen zugestellte Aufträge
nach kurzer Verzögerung aus und melden das Ergebnis. Lehrkräfte rufen über die WSGI-Anwendung `POST /api/action`
und fragen `GET /api/jobs` ab. Gemessen wird im selben Prozess; die Werte ersetzen keine Messung auf Raspberry Pi 5.

  python3 tools/loadtest.py [--seconds 20] [--only Klassenraum] [--json ausgabe.json]
"""
import argparse, io, json, os, resource, statistics, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = tempfile.TemporaryDirectory()
os.environ["SCHULLINUX_DATA_DIR"] = TMP.name
os.environ["SCHULLINUX_DB"] = str(Path(TMP.name) / "db.sqlite")
os.environ["SCHULLINUX_INITIAL_PASSWORD"] = "SicheresTestpasswort!"
import agent_server  # noqa: E402
import app  # noqa: E402

# Agent-Funktion einschalten, ohne /etc zu berühren.
CFG = Path(TMP.name) / "agent.json"
CFG.write_text(json.dumps({"enabled": True, "bind": "127.0.0.1", "port": 8444, "server_names": ["127.0.0.1"]}))
agent_server.CFG = CFG

CAPS = ["heartbeat", "screen-lock", "input-lock", "message", "launch", "open-url", "user-info", "logout", "reboot", "shutdown"]
AGENT_WAIT = 2  # Sekunden Long-Poll; tools/loadtest_scale.py setzt 25 wie client/schullinux-agent
SCENARIOS = [("Einzeltest", 1, 1), ("Kleingruppe", 10, 1), ("Klassenraum", 25, 1), ("Vollauslastung", 50, 1),
             ("Parallelbetrieb", 50, 2), ("Mehrbenutzerbetrieb", 50, 4)]


def call(path, method="GET", data=None, headers=None):
    headers = headers or {}
    raw = json.dumps(data if data is not None else {}).encode()
    result, (path, _, query) = [], path.partition("?")
    env = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query, "CONTENT_LENGTH": str(len(raw)),
           "wsgi.input": io.BytesIO(raw), "HTTP_COOKIE": headers.get("Cookie", ""), "HTTP_X_CSRF_TOKEN": headers.get("X-CSRF-Token", "")}
    out = b"".join(app.application(env, lambda status, h: result.extend([status, dict(h)])))
    return result[0], result[1], json.loads(out)


def login(user, password):
    _, h, d = call("/api/login", "POST", {"username": user, "password": password})
    return {"Cookie": h["Set-Cookie"], "X-CSRF-Token": d["csrf"]}


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.latency, self.errors, self.beats, self.db_errors = [], 0, 0, 0
        self.queue_max, self.done_times, self.failed_jobs, self.sessions_max = 0, [], 0, 0

    def add(self, name, value):
        with self.lock:
            setattr(self, name, getattr(self, name) + value)


def agent(device, stop, stats, ready):
    fp, result = f"fp{device}", None
    while not stop.is_set():
        data = {"protocol": 1, "version": "0.6.0", "capabilities": CAPS, "wait": AGENT_WAIT, "result": result,
                "report": {"user": "schueler", "graphical": True, "hostname": f"pc{device}", "screen_lock": False, "input_lock": False, "apps": []}}
        result = None
        started = time.monotonic()
        try:
            status, answer = agent_server.heartbeat(app.con, fp, data)
        except Exception:  # noqa: BLE001 - jeder Fehler zählt als Datenbankfehler des Szenarios
            stats.add("db_errors", 1)
            time.sleep(0.2)
            continue
        stats.add("beats", 1)
        if status == 200 and answer.get("commands"):
            command = answer["commands"][0]
            time.sleep(0.02)  # Ausführung auf dem Client
            result = {"id": command["id"], "ok": True}
        with stats.lock:
            stats.latency.append(("beat", time.monotonic() - started))


def teacher(name, devices, stop, stats, rounds_done):
    head = login(name, "LehrerPasswort123")
    while not stop.is_set():
        t0 = time.monotonic()
        try:
            status, _, data = call("/api/action", "POST", {"action": "nachricht", "text": "Lasttest", "device_ids": devices}, head)
            with stats.lock:
                stats.latency.append(("action", time.monotonic() - t0))
            if status != "200 OK":
                stats.add("errors", 1)
                time.sleep(1)
                continue
            batch = data["batch"]
            while not stop.is_set():
                t1 = time.monotonic()
                _, _, jobs = call(f"/api/jobs?batch={batch}", headers=head)
                with stats.lock:
                    stats.latency.append(("jobs", time.monotonic() - t1))
                    stats.queue_max = max(stats.queue_max, sum(jobs["summary"][k] for k in ("pending", "delivered", "running")))
                if jobs["done"]:
                    with stats.lock:
                        stats.done_times.append(time.monotonic() - t0)
                        stats.failed_jobs += sum(jobs["summary"][k] for k in ("failed", "expired", "unknown"))
                    break
                time.sleep(0.5)
        except Exception:  # noqa: BLE001
            stats.add("errors", 1)
            time.sleep(0.5)
        rounds_done.append(1)


def percentile(values, p):
    return round(sorted(values)[min(len(values) - 1, int(len(values) * p))] * 1000, 1) if values else None


def run(name, devices, teachers, seconds):
    with app.con() as c:
        c.execute("DELETE FROM agent_jobs"); c.execute("DELETE FROM agents"); c.execute("DELETE FROM devices")
        for i in range(1, devices + 1):
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(?,?,?,1)", (i, f"PC-{i}", f"pc{i}"))
            c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(?,?,?,?,?,?)",
                      (i, f"fp{i}", 1, int(time.time()), "0.6.0", json.dumps(CAPS)))
    app.ACTION_RATE.clear()
    stats, stop, rounds = Stats(), threading.Event(), []
    threads, ready = [], threading.Event()
    cpu0, wall0, net0 = time.process_time(), time.monotonic(), 0
    for i in range(1, devices + 1):
        threads.append(threading.Thread(target=agent, args=(i, stop, stats, ready), daemon=True))
    for t in range(teachers):
        threads.append(threading.Thread(target=teacher, args=(f"lehrer{t}", list(range(1, devices + 1)), stop, stats, rounds), daemon=True))
    for t in threads:
        t.start()
    time.sleep(seconds)
    stop.set()
    for t in threads:
        t.join(timeout=15)
    wall, cpu = time.monotonic() - wall0, time.process_time() - cpu0
    with app.con() as c:
        counts = {r[0]: r[1] for r in c.execute("SELECT status,COUNT(*) FROM agent_jobs GROUP BY status")}
    by = lambda kind: [v for k, v in stats.latency if k == kind]
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_mb = round(rss / (1024 * 1024) if sys.platform == "darwin" else rss / 1024, 1)
    return {"Szenario": name, "Geräte": devices, "Lehrkräfte": teachers, "Dauer_s": round(wall, 1),
            "CPU_Prozent_eines_Kerns": round(100 * cpu / wall, 1), "Spitzen_RSS_MB": rss_mb,
            "Heartbeats": stats.beats, "Heartbeat_p95_ms": percentile(by("beat"), 0.95),
            "Aktion_p50_ms": percentile(by("action"), 0.5), "Aktion_p95_ms": percentile(by("action"), 0.95),
            "Jobabfrage_p95_ms": percentile(by("jobs"), 0.95), "Sammelaktionen_abgeschlossen": len(stats.done_times),
            "Zeit_bis_vollstaendig_s_Median": round(statistics.median(stats.done_times), 2) if stats.done_times else None,
            "Zeit_bis_vollstaendig_s_max": round(max(stats.done_times), 2) if stats.done_times else None,
            "Warteschlange_max": stats.queue_max, "Jobs_fehlgeschlagen_abgelaufen_unklar": stats.failed_jobs,
            "Jobs_nach_Status": counts, "Anfragefehler": stats.errors, "Datenbankfehler": stats.db_errors,
            "Aktive_Sitzungen_Agenten": devices, "Netzwerkdurchsatz": "nicht gemessen (kein Netz in der Simulation)"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--only")
    parser.add_argument("--json")
    args = parser.parse_args()
    app.init_db()
    with app.con() as c:
        c.execute("DELETE FROM users WHERE username LIKE 'lehrer%'")
    admin = login("admin", "SicheresTestpasswort!")
    for t in range(4):
        call("/api/users", "POST", {"username": f"lehrer{t}", "password": "LehrerPasswort123", "role": "lehrkraft"}, admin)
    results = []
    for name, devices, teachers in SCENARIOS:
        if args.only and args.only != name:
            continue
        result = run(name, devices, teachers, args.seconds)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
