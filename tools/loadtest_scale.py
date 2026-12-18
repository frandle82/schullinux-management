#!/usr/bin/env python3
"""Reproduzierbare Skalierungsmessung des Servers (0.15.0). SIMULATION im selben Prozess, ohne TLS, Netz und echte Clients.

Gemessen werden je Szenario Prozess-CPU, Spitzen-RSS, Threads sowie SQLite-Verbindungen, Anweisungen und Schreibanweisungen
je Sekunde. Simulierte Agenten (ein Thread je Gerät) halten die Long-Poll-Meldung offen wie `client/schullinux-agent`.
Leerlauf: keine Lehrkraft. Betrieb: drei Lehrkräfte lösen Sammelaktionen aus und fragen den Auftragsstand ab.

  python3 tools/loadtest_scale.py [--clients 10,25,50,100,200] [--seconds 20] [--teachers 3] [--json datei.json]

Die Werte gelten nur für diesen Rechner und Python-Stand (siehe Ausgabefeld "Plattform"); sie ersetzen keine Messung auf
x86-64-Serverhardware oder Raspberry Pi 5 (docs/LASTTEST_0.15.0.md). Vor/Nachher-Vergleiche nur auf demselben Gerät.
"""
import argparse, json, platform, resource, sqlite3, statistics, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import loadtest as lt  # noqa: E402  (richtet die temporäre Datenbank ein; importiert app und agent_server)

lt.AGENT_WAIT = 25  # wie client/schullinux-agent (step: wait=25)
app, agent_server = lt.app, lt.agent_server
LOCK = threading.Lock()
COUNT = {"opens": 0, "statements": 0, "writes": 0}
WRITE = ("INSERT", "UPDATE", "DELETE", "REPLACE")


def trace(statement):
    with LOCK:
        COUNT["statements"] += 1
        if statement.lstrip()[:7].upper().startswith(WRITE):
            COUNT["writes"] += 1


_ORIGINAL = app.con


def counted():
    c = _ORIGINAL()
    with LOCK:
        COUNT["opens"] += 1
    c.set_trace_callback(trace)
    return c


app.con = counted


THINK = 4.0  # Sekunden zwischen zwei Sammelaktionen einer Lehrkraft (zulässig sind 30 je Minute; 4 s entspricht regem Unterricht)
CLASS = 50  # Geräte je Aktion: eine Klasse (die Oberfläche erlaubt höchstens 50 je Anfrage)


def teacher(name, devices, stop, stats, rounds_done):
    """Wie loadtest.teacher, aber mit Denkpause und klassengroßer Auswahl statt Dauerfeuer auf alle Geräte."""
    head = lt.login(name, "LehrerPasswort123")
    while not stop.is_set():
        t0 = time.monotonic()
        try:
            status, _, data = lt.call("/api/action", "POST", {"action": "nachricht", "text": "Lasttest", "device_ids": devices}, head)
            with stats.lock:
                stats.latency.append(("action", time.monotonic() - t0))
            if status != "200 OK":
                stats.add("errors", 1)
                time.sleep(1)
                continue
            while not stop.is_set():
                t1 = time.monotonic()
                _, _, jobs = lt.call(f"/api/jobs?batch={data['batch']}", headers=head)
                with stats.lock:
                    stats.latency.append(("jobs", time.monotonic() - t1))
                if jobs["done"]:
                    with stats.lock:
                        stats.done_times.append(time.monotonic() - t0)
                        stats.failed_jobs += sum(jobs["summary"][k] for k in ("failed", "expired", "unknown"))
                    break
                time.sleep(0.5)
        except Exception:  # noqa: BLE001
            stats.add("errors", 1)
            time.sleep(0.5)
        stop.wait(max(0.0, THINK - (time.monotonic() - t0)))


def run_scenario(clients, teachers, seconds):
    for key in COUNT:
        COUNT[key] = 0
    stats, stop, rounds, threads = lt.Stats(), threading.Event(), [], []
    with _ORIGINAL() as c:
        c.execute("DELETE FROM agent_jobs"); c.execute("DELETE FROM agents"); c.execute("DELETE FROM devices")
        for i in range(1, clients + 1):
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(?,?,?,1)", (i, f"PC-{i}", f"pc{i}"))
            c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(?,?,?,?,?,?)",
                      (i, f"fp{i}", 1, int(time.time()), "0.6.0", json.dumps(lt.CAPS)))
    app.ACTION_RATE.clear()
    for i in range(1, clients + 1):
        threads.append(threading.Thread(target=lt.agent, args=(i, stop, stats, None), daemon=True))
    for t in range(teachers):
        first = (t * CLASS) % max(1, clients - CLASS + 1) if clients > CLASS else 0
        threads.append(threading.Thread(target=teacher, args=(f"lehrer{t}", list(range(1 + first, 1 + min(clients, first + CLASS))), stop, stats, rounds), daemon=True))
    cpu0, wall0 = time.process_time(), time.monotonic()
    for t in threads:
        t.start()
    peak_threads = 0
    end = wall0 + seconds
    while time.monotonic() < end:
        time.sleep(0.5)
        peak_threads = max(peak_threads, threading.active_count())
    with LOCK:
        counts = dict(COUNT)
    wall, cpu = time.monotonic() - wall0, time.process_time() - cpu0
    stop.set()
    for t in threads:
        t.join(timeout=30)
    by = lambda kind: [v for k, v in stats.latency if k == kind]
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"Clients": clients, "Lehrkräfte": teachers, "Dauer_s": round(wall, 1),
            "CPU_Prozent_eines_Kerns": round(100 * cpu / wall, 1), "Spitzen_RSS_MB": round(rss / (1024 * 1024) if sys.platform == "darwin" else rss / 1024, 1),
            "Threads_max": peak_threads, "DB_Verbindungen_je_s": round(counts["opens"] / wall, 1),
            "DB_Anweisungen_je_s": round(counts["statements"] / wall, 1), "DB_Schreibanweisungen_je_s": round(counts["writes"] / wall, 1),
            "Heartbeats_je_s": round(stats.beats / wall, 2), "Heartbeat_p95_ms": lt.percentile(by("beat"), 0.95),
            "Aktion_p95_ms": lt.percentile(by("action"), 0.95), "Jobabfrage_p95_ms": lt.percentile(by("jobs"), 0.95),
            "Sammelaktionen": len(stats.done_times),
            "Zeit_bis_vollstaendig_s_Median": round(statistics.median(stats.done_times), 2) if stats.done_times else None,
            "Zeit_bis_vollstaendig_s_max": round(max(stats.done_times), 2) if stats.done_times else None,
            "Jobs_fehlgeschlagen_abgelaufen_unklar": stats.failed_jobs, "Anfragefehler": stats.errors, "Datenbankfehler": stats.db_errors}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clients", default="10,25,50,100,200")
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--teachers", type=int, default=3)
    parser.add_argument("--json")
    args = parser.parse_args()
    app.init_db()
    with _ORIGINAL() as c:
        c.execute("DELETE FROM users WHERE username LIKE 'lehrer%'")
    admin = lt.login("admin", "SicheresTestpasswort!")
    for t in range(args.teachers):
        lt.call("/api/users", "POST", {"username": f"lehrer{t}", "password": "LehrerPasswort123", "role": "lehrkraft"}, admin)
    meta = {"Plattform": f"{platform.system()} {platform.machine()} Python {platform.python_version()} SQLite {sqlite3.sqlite_version}",
            "Art": "Simulation im Prozess, ohne TLS und Netz"}
    results = []
    for clients in [int(x) for x in args.clients.split(",")]:
        for label, teachers in (("Leerlauf", 0), ("Betrieb", args.teachers)):
            result = {"Szenario": label, **run_scenario(clients, teachers, args.seconds)}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps({"Meta": meta, "Ergebnisse": results}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
