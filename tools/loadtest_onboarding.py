#!/usr/bin/env python3
"""Simulierter Lasttest der Geräteeinrichtung (0.14.0). Kein TLS, kein Netz, keine echten Clients.

Je Szenario (1, 10, 25, 50 Clients): Der Administrator legt die Geräte per Namensschema an und erzeugt die Codes; jeder simulierte Client
registriert sich (`POST /api/agents/enroll` mit echtem Zertifikatsantrag, openssl), meldet den ersten Herzschlag und danach Einrichtungsschritte
und Prüfergebnisse (`onboarding.store_report`). Gleichzeitig fragt ein Dashboard-Thread jede Sekunde die Übersicht und ein Gerät ab.
Gemessen wird im selben Prozess mit SQLite; die Werte ersetzen keine Messung auf Raspberry Pi 5 und keine echten Netzwerkbedingungen.

  python3 tools/loadtest_onboarding.py [--json ausgabe.json] [--sizes 1,10,25,50]
"""
import argparse, io, json, os, resource, statistics, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = tempfile.TemporaryDirectory()
os.environ["SCHULLINUX_DATA_DIR"] = TMP.name
os.environ["SCHULLINUX_DB"] = str(Path(TMP.name) / "db.sqlite")
os.environ["SCHULLINUX_INITIAL_PASSWORD"] = "SicheresTestpasswort!"
import agent_server  # noqa: E402
import app  # noqa: E402
import onboarding  # noqa: E402

CFG = Path(TMP.name) / "agent.json"
CFG.write_text(json.dumps({"enabled": True, "bind": "127.0.0.1", "port": 8444, "server_names": ["10.1.1.26"]}))
agent_server.CFG = CFG
CHECKS = [("device_cert", "system", "ok", "functional"), ("agent_service", "system", "ok", "functional"), ("screen_share", "teaching", "needs", "installed"),
          ("sftp", "files", "ok", "reachable"), ("lesson_dir", "files", "ok", "configured"), ("maintenance", "admin", "ok", "configured")]


def call(path, method="GET", data=None, headers=None):
    headers = headers or {}
    raw = json.dumps(data if data is not None else {}).encode()
    result, (path, _, query) = [], path.partition("?")
    env = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query, "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw),
           "HTTP_COOKIE": headers.get("Cookie", ""), "HTTP_X_CSRF_TOKEN": headers.get("X-CSRF-Token", ""), "REMOTE_ADDR": "10.1.1.9"}
    out = b"".join(app.application(env, lambda status, h: result.extend([status, dict(h)])))
    return result[0], result[1], json.loads(out)


def csr(index):
    key, out = Path(TMP.name) / f"k{index}", Path(TMP.name) / f"r{index}"
    agent_server.openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(key))
    agent_server.openssl("req", "-new", "-key", str(key), "-subj", "/CN=t", "-out", str(out))
    return out.read_text()


def percentile(values, p):
    if not values:
        return 0
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * p))]


def run(size, round_no):
    _, h, d = call("/api/login", "POST", {"username": "admin", "password": "SicheresTestpasswort!"})
    admin = {"Cookie": h["Set-Cookie"], "X-CSRF-Token": d["csrf"]}
    wall0, cpu0 = time.monotonic(), time.process_time()
    status, _, made = call("/api/onboarding/prepare", "POST", {"pattern": f"L{round_no}-{{nummer}}", "start": 1, "count": size, "digits": 2, "new_room": f"Raum {round_no}", "features": {}}, admin)
    assert status == "201 Created", made
    ids = [x["device_id"] for x in made["devices"]]
    status, _, issued = call("/api/onboarding/code", "POST", {"device_ids": ids}, admin)
    assert status == "201 Created", issued
    codes = {c["device_id"]: c["code"] for c in issued["codes"]}
    csrs = {i: csr(f"{round_no}-{i}") for i in ids}
    stop, polls, errors = threading.Event(), [], []

    def dashboard():
        while not stop.is_set():
            t = time.monotonic()
            s1, _, _ = call("/api/onboarding/overview", headers=admin)
            s2, _, _ = call(f"/api/onboarding/device?id={ids[0]}", headers=admin)
            polls.append(time.monotonic() - t)
            if s1 != "200 OK" or s2 != "200 OK":
                errors.append(("poll", s1, s2))
            stop.wait(1)
    thread = threading.Thread(target=dashboard, daemon=True)
    thread.start()
    durations = []

    def client(i):
        t = time.monotonic()
        status, _, enrolled = call("/api/agents/enroll", "POST", {"code": codes[i], "csr": csrs[i], "hostname": f"pc{i}"})
        if status != "201 Created":
            errors.append(("enroll", status, enrolled))
            return
        with app.con() as c:
            fp = c.execute("SELECT certificate_fingerprint FROM agents WHERE device_id=?", (i,)).fetchone()[0]
        agent_server.heartbeat(app.con, fp, {"protocol": agent_server.PROTOCOL, "version": "0.7.2", "capabilities": ["heartbeat"], "wait": 0}, peer=f"10.2.{round_no}.{i % 250 + 1}")
        code, answer = onboarding.store_report(app.con, fp, {"steps": [{"id": "agent", "state": "ok"}, {"id": "verify", "state": "ok"}],
                                                             "checks": [{"id": c[0], "group": c[1], "state": c[2], "level": c[3], "detail": ""} for c in CHECKS]})
        if code != 200:
            errors.append(("report", code, answer))
        durations.append(time.monotonic() - t)
    with ThreadPoolExecutor(max_workers=min(size, 25)) as pool:
        list(pool.map(client, ids))
    stop.set(); thread.join(timeout=5)
    _, _, overview = call("/api/onboarding/overview", headers=admin)
    done = sum(1 for x in overview["devices"] if x["device_id"] in ids and x["state"] == "eingerichtet")
    wall, cpu = time.monotonic() - wall0, time.process_time() - cpu0
    return {"Clients": size, "Eingerichtet": done, "Fehler": len(errors), "Fehlerbeispiele": [str(e)[:120] for e in errors[:3]],
            "Gesamtdauer_s": round(wall, 2), "Registrierung_Median_s": round(statistics.median(durations), 3) if durations else None,
            "Registrierung_P95_s": round(percentile(durations, 0.95), 3), "Dashboard_Abfrage_Median_s": round(statistics.median(polls), 3) if polls else None,
            "Dashboard_Abfrage_Max_s": round(max(polls), 3) if polls else None, "CPU_Prozent_eines_Kerns": round(100 * cpu / wall, 1),
            "Spitzen_RSS_MB": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json")
    parser.add_argument("--sizes", default="1,10,25,50")
    args = parser.parse_args()
    app.init_db()
    results = []
    for n, size in enumerate(int(x) for x in args.sizes.split(",")):
        result = run(size, n + 1)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps({"hinweis": "Simulation im selben Prozess, ohne TLS und Netz, auf dem Entwicklungsrechner. Keine Messung auf Raspberry Pi 5.", "ergebnisse": results}, ensure_ascii=False, indent=1))
    return 0 if all(r["Fehler"] == 0 and r["Eingerichtet"] == r["Clients"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
