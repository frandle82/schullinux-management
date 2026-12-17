#!/usr/bin/env python3
"""Simulierter Lasttest der gestaffelten Agent-Aktualisierung (0.13.0). Kein TLS, kein Netz, keine echten Clients.

Simulierte Agenten (je ein Thread) melden sich per `agent_server.heartbeat` mit Long-Poll, übernehmen den Auftrag
`agent-update`, melden nach einer künstlichen Installationsdauer Erfolg oder Fehler und danach die neue Version. Der
echte Planer (`agent_update.watch`) und die echte API verteilen. Gemessen werden Dauer, höchste Gleichzeitigkeit und
Ergebnis. Die Werte beweisen die Staffelung, nicht die Dauer auf echten Clients oder dem Raspberry Pi 5.

  python3 tools/loadtest_update.py [--clients 50] [--install-seconds 1.0] [--json ausgabe.json]
"""
import argparse, json, sys, tempfile, threading, time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_agent_update import make_package  # noqa: E402  (setzt die Umgebung für eine temporäre Datenbank)
import agent_server, agent_update, app  # noqa: E402

CAPS = ["heartbeat", "agent-update", "agent-restore", "screen-lock", "message", "user-info", "logout", "reboot", "shutdown"]


def call(path, method="GET", data=None, headers=None):
    import io
    headers = headers or {}
    raw = json.dumps(data if data is not None else {}).encode()
    result = []
    env = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": "", "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw),
           "HTTP_COOKIE": headers.get("Cookie", ""), "HTTP_X_CSRF_TOKEN": headers.get("X-CSRF-Token", "")}
    out = b"".join(app.application(env, lambda s, h: result.extend([s, dict(h)])))
    return result[0], json.loads(out), result[1]


class Sim:
    def __init__(self, install_seconds, failing):
        self.lock = threading.Lock()
        self.inflight = self.peak = 0
        self.install, self.failing, self.done = install_seconds, set(failing), 0
        self.stop = threading.Event()
        self.version = {}

    def agent(self, device):
        fp, update = f"fp{device}", None
        self.version[device] = "0.6.0"
        while not self.stop.is_set():
            data = {"protocol": 1, "version": self.version[device], "capabilities": CAPS, "wait": 1, "result": None,
                    "report": {"user": "schueler", "graphical": True, "hostname": f"pc{device}", "screen_lock": False, "input_lock": False, "apps": []}}
            if update:
                data["update"] = update
            try:
                status, answer = agent_server.heartbeat(app.con, fp, data)
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
                continue
            for command in (answer.get("commands") or []) if status == 200 else []:
                if command.get("action") != "agent-update":
                    continue
                with self.lock:
                    self.inflight += 1
                    self.peak = max(self.peak, self.inflight)
                job, target = command["id"], command["version"]
                time.sleep(self.install)
                with self.lock:
                    self.inflight -= 1
                if device in self.failing:
                    update = {"job": job, "state": "failed", "version": target, "error": "simuliert", "code": "failed"}
                else:
                    self.version[device] = target
                    update = {"job": job, "state": "success", "version": target, "error": "", "code": ""}
                    with self.lock:
                        self.done += 1


def scenario(name, clients, install, failing, pilot):
    with tempfile.TemporaryDirectory() as work:
        base = Path(work)
        make_package(base, {})
        cfg = base / "agent.json"
        cfg.write_text(json.dumps({"enabled": True, "bind": "127.0.0.1", "port": 8444, "server_names": ["127.0.0.1"]}))
        patches = [patch.object(app, "DATA", base), patch.object(app, "DB", base / "db.sqlite"), patch.object(agent_server, "CFG", cfg),
                   patch.object(agent_update, "PACKAGES", base / "packages"), patch.object(agent_update, "TRUST_DIRS", [base / "trust"])]
        for p in patches:
            p.start()
        try:
            app.init_db()
            with app.con() as c:
                for n in range(1, clients + 1):
                    c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(?,?,?,1)", (n, f"PC-{n}", f"pc{n}"))
                    c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(?,?,?,?,?,?)",
                              (n, f"fp{n}", 1, int(time.time()), "0.6.0", json.dumps(CAPS)))
            _, login, hdr = call("/api/login", "POST", {"username": "admin", "password": "SicheresTestpasswort!"})
            admin = {"Cookie": hdr["Set-Cookie"], "X-CSRF-Token": login["csrf"]}
            sim = Sim(install, failing)
            threads = [threading.Thread(target=sim.agent, args=(n,), daemon=True) for n in range(1, clients + 1)]
            for t in threads:
                t.start()
            time.sleep(1.5)
            planner = agent_update.watch(app.con, app.VERSION, interval=0.3)
            call("/api/agent-updates/rescan", "POST", {}, admin)
            call("/api/agent-updates/approve", "POST", {"version": "0.7.0"}, admin)
            started = time.monotonic()
            status, answer, _ = call("/api/agent-updates/start", "POST", {"all_outdated": True, "pilot": pilot, "max_parallel": 4}, admin)
            assert status == "200 OK", answer
            deadline = started + 180
            summary = {}
            while time.monotonic() < deadline:
                _, data, _ = call("/api/agent-updates", "GET", None, admin)
                summary, runs = data["summary"], data["runs"]
                if runs and runs[0]["state"] in ("done", "stopped") and not summary["running"]:
                    break
                if pilot and runs and runs[0]["state"] == "pilot_ok":
                    call("/api/agent-updates/release", "POST", {"run_id": runs[0]["id"]}, admin)
                time.sleep(0.3)
            duration = time.monotonic() - started
            _, data, _ = call("/api/agent-updates", "GET", None, admin)
            sim.stop.set()
            planner.set()
            time.sleep(0.8)
            return {"scenario": name, "clients": clients, "install_seconds": install, "pilot": pilot, "failing_clients": len(failing), "run_state": data["runs"][0]["state"],
                    "duration_seconds": round(duration, 1), "peak_simultaneous_installs": sim.peak, "updated": sim.done, "summary": summary}
        finally:
            for p in patches:
                p.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clients", type=int, default=50)
    parser.add_argument("--install-seconds", type=float, default=1.0)
    parser.add_argument("--json")
    args = parser.parse_args()
    results = [scenario("50 Clients, gestaffelt, mit Pilotgerät", args.clients, args.install_seconds, [], True),
               scenario("50 Clients, die ersten 5 fehlerhaft (Fehlerstopp erwartet)", args.clients, args.install_seconds, range(1, 6), False)]
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    if args.json:
        Path(args.json).write_text(json.dumps({"hinweis": "SIMULIERT: Python-Threads gegen die echte Planung im selben Prozess, ohne TLS, Netz oder echte Clients.", "szenarien": results}, ensure_ascii=False, indent=1))
    ok = results[0]["updated"] == args.clients and results[0]["peak_simultaneous_installs"] <= 4 and results[1]["run_state"] == "stopped"
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
