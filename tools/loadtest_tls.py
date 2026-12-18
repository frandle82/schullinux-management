#!/usr/bin/env python3
"""Lasttest des Agentenservers über ECHTES mTLS in einem eigenen Prozess (0.15.0): Thread-Server gegen asynchronen Server.

Startet `manage.py serve` mit einer temporären Datenbank (kein Produktionsbestand, keine Veyon-Anbindung), erzeugt je simuliertem Gerät ein
eigenes Client-Zertifikat und hält N Long-Poll-Meldungen (wait=25) offen. Gemessen werden CPU, RSS und Threads des Serverprozesses sowie die
Zustellzeit einer Sammelaktion über die echte Weboberflächen-API. Der Lasterzeuger ist ein einziger asyncio-Prozess; er verfälscht die Serverwerte nicht.
Läuft auf Linux (/proc) und macOS (ps). SIMULATION: kein Netz außer Loopback, keine echten Clients (docs/LASTTEST_0.15.0.md).

  python3 tools/loadtest_tls.py [--engine threads|async|beide] [--clients 10,50,100,200] [--seconds 40] [--json datei.json]
"""
import argparse, asyncio, http.client, json, os, platform, socket, ssl, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PASSWORD = "SicheresTestpasswort!"
BODY = {"protocol": 1, "version": "0.14.1", "capabilities": ["heartbeat", "message"], "wait": 25,
        "report": {"user": "schueler", "graphical": True, "hostname": "pc", "screen_lock": False, "input_lock": False, "apps": []}}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def proc_stats(pid):
    """(RSS in MB, Threads, CPU-Sekunden) des Serverprozesses."""
    status = Path(f"/proc/{pid}/status")
    if status.exists():
        text = status.read_text()
        rss = int(next(l for l in text.splitlines() if l.startswith("VmRSS:")).split()[1]) / 1024
        threads = int(next(l for l in text.splitlines() if l.startswith("Threads:")).split()[1])
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return rss, threads, (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    out = subprocess.run(["ps", "-o", "rss=,cputime=", "-p", str(pid)], capture_output=True, text=True).stdout.split()
    parts = [float(x) for x in out[1].replace("-", ":").split(":")]
    cpu = sum(v * m for v, m in zip(reversed(parts), (1, 60, 3600, 86400)))
    threads = len(subprocess.run(["ps", "-M", "-p", str(pid)], capture_output=True, text=True).stdout.strip().splitlines()) - 1
    return int(out[0]) / 1024, threads, cpu


def prepare(base, clients, agent_port, engine):
    """Datenbank, Zertifizierungsstelle, Geräte, Agenten und Client-Zertifikate vorbereiten (im Lasterzeuger, vor dem Serverstart)."""
    os.environ.update(SCHULLINUX_DATA_DIR=str(base), SCHULLINUX_DB=str(base / "db.sqlite"), SCHULLINUX_INITIAL_PASSWORD=PASSWORD)
    import agent_server, app
    cfg = base / "agent.json"
    cfg.write_text(json.dumps({"enabled": True, "bind": "127.0.0.1", "port": agent_port, "server_names": ["127.0.0.1"], "engine": engine,
                          "per_address": 1000, "max_connections": 4000}))  # alle simulierten Clients teilen die Adresse 127.0.0.1
    agent_server.CFG = cfg
    app.init_db()
    directory = agent_server.ensure_pki(base, ["127.0.0.1"])
    certs = base / "clients"
    certs.mkdir()
    with app.con() as c:
        for i in range(1, clients + 1):
            key, csr, crt = certs / f"{i}.key", certs / f"{i}.csr", certs / f"{i}.crt"
            agent_server.new_key(key)
            agent_server.openssl("req", "-new", "-key", str(key), "-subj", f"/CN=pc{i}", "-out", str(csr))
            agent_server.sign(directory, csr, crt, ["extendedKeyUsage=clientAuth"])
            fp = agent_server.fingerprint(ssl.PEM_cert_to_DER_cert(crt.read_text()))
            c.execute("INSERT INTO devices(id,name,host,enabled) VALUES(?,?,?,1)", (i, f"PC-{i}", f"pc{i}"))
            c.execute("INSERT INTO agents(device_id,certificate_fingerprint,enrolled_at,last_seen_at,version,capabilities) VALUES(?,?,?,?,?,?)",
                      (i, fp, 1, int(time.time()), "0.14.1", json.dumps(BODY["capabilities"])))
    return directory, certs, cfg


class Agent:
    def __init__(self, i, directory, certs, port, stats):
        self.i, self.port, self.stats, self.result = i, port, stats, None
        self.context = ssl.create_default_context(cafile=str(directory / "ca.crt"))
        self.context.load_cert_chain(certs / f"{i}.crt", certs / f"{i}.key")

    async def run(self, stop):
        while not stop.is_set():
            body = json.dumps({**BODY, "result": self.result}).encode()
            self.result = None
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", self.port, ssl=self.context)
                writer.write(b"POST /v1/heartbeat HTTP/1.0\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                await writer.drain()
                raw = await asyncio.wait_for(reader.read(), 40)
                writer.close()
                head, _, payload = raw.partition(b"\r\n\r\n")
                if not head.startswith(b"HTTP/1.0 200"):
                    self.stats["errors"] += 1
                    await asyncio.sleep(0.5)
                    continue
                self.stats["beats"] += 1
                commands = json.loads(payload).get("commands", [])
                if commands:
                    self.stats["received"].append((time.monotonic(), self.i))
                    self.result = {"id": commands[0]["id"], "ok": True}
            except (OSError, asyncio.TimeoutError, ssl.SSLError, ValueError) as error:
                self.stats["errors"] += 1
                self.stats["last_error"] = repr(error)
                await asyncio.sleep(0.5)


def web(port, method, path, data=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request(method, path, json.dumps(data) if data is not None else None, {"Content-Type": "application/json", **(headers or {})})
    response = conn.getresponse()
    return response.status, dict(response.getheaders()), json.loads(response.read() or b"{}")


async def scenario(engine, clients, seconds, teachers=3):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        web_port, agent_port = free_port(), free_port()
        directory, certs, cfg = prepare(base, clients, agent_port, engine)
        env = {**os.environ, "SCHULLINUX_AGENT_CONFIG": str(cfg), "SCHULLINUX_CONFIG": str(base / "veyon.json"), "PYTHONUNBUFFERED": "1"}
        server = subprocess.Popen([sys.executable, str(ROOT / "manage.py"), "serve", "--bind", "127.0.0.1", "--port", str(web_port)], env=env,
                                  stdout=subprocess.DEVNULL, stderr=None if os.getenv("LOADTEST_VERBOSE") else subprocess.DEVNULL, cwd=ROOT)
        try:
            for port in (agent_port, web_port):
                for _ in range(150):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("Der Serverprozess ist vorzeitig beendet")
                        await asyncio.sleep(0.1)
            status, headers, data = web(web_port, "POST", "/api/login", {"username": "admin", "password": PASSWORD})
            admin = {"Cookie": headers["Set-Cookie"].split(";")[0], "X-CSRF-Token": data["csrf"]}
            heads = []
            for t in range(teachers):
                web(web_port, "POST", "/api/users", {"username": f"lehrer{t}", "password": "LehrerPasswort123", "role": "lehrkraft"}, admin)
                _, h, d = web(web_port, "POST", "/api/login", {"username": f"lehrer{t}", "password": "LehrerPasswort123"})
                heads.append({"Cookie": h["Set-Cookie"].split(";")[0], "X-CSRF-Token": d["csrf"]})
            stats = {"beats": 0, "errors": 0, "received": [], "last_error": ""}
            stop = asyncio.Event()
            tasks = [asyncio.ensure_future(Agent(i, directory, certs, agent_port, stats).run(stop)) for i in range(1, clients + 1)]
            await asyncio.sleep(min(15, 3 + clients / 10))  # alle Agenten verbinden lassen
            idle0, t0 = proc_stats(server.pid), time.monotonic()
            await asyncio.sleep(seconds / 2)
            idle1 = proc_stats(server.pid)
            idle_wall = time.monotonic() - t0
            # Betrieb: jede Lehrkraft schickt eine Sammelaktion an eine Klasse (höchstens 50 Geräte); gemessen wird bis zur Zustellung am letzten Gerät.
            latencies, work0, t1 = [], proc_stats(server.pid), time.monotonic()
            rounds = 0
            while time.monotonic() - t1 < seconds / 2:
                sent = time.monotonic()
                before = len(stats["received"])
                expected = 0
                for t, head in enumerate(heads):
                    first = (t * 50) % max(1, clients - 49) if clients > 50 else 0
                    ids = list(range(1 + first, 1 + min(clients, first + 50)))
                    expected += len(ids)
                    status, _, _ = web(web_port, "POST", "/api/action", {"action": "nachricht", "text": "Lasttest", "device_ids": ids}, head)
                    if status != 200:
                        stats["errors"] += 1
                for _ in range(300):
                    if len(stats["received"]) - before >= expected:
                        break
                    await asyncio.sleep(0.05)
                got = stats["received"][before:]
                if got:
                    latencies.append(max(t for t, _ in got) - sent)
                rounds += 1
                await asyncio.sleep(max(0, 4 - (time.monotonic() - sent)))
            work1, work_wall = proc_stats(server.pid), time.monotonic() - t1
            stop.set()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            latencies.sort()
            return {"Engine": engine, "Clients": clients, "Lehrkräfte": teachers,
                    "Leerlauf_CPU_Prozent_eines_Kerns": round(100 * (idle1[2] - idle0[2]) / idle_wall, 1), "Leerlauf_RSS_MB": round(idle1[0], 1), "Threads_Server": idle1[1],
                    "Betrieb_CPU_Prozent_eines_Kerns": round(100 * (work1[2] - work0[2]) / work_wall, 1), "Betrieb_RSS_MB": round(work1[0], 1), "Threads_Server_Betrieb": work1[1],
                    "Sammelaktionen": rounds, "Zustellung_letztes_Gerät_s_Median": round(latencies[len(latencies) // 2], 2) if latencies else None,
                    "Zustellung_letztes_Gerät_s_max": round(latencies[-1], 2) if latencies else None,
                    "Meldungen_beantwortet": stats["beats"], "Fehler": stats["errors"], **({"Letzter_Fehler": stats["last_error"]} if stats["errors"] else {})}
        finally:
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", default="beide")
    parser.add_argument("--clients", default="10,50,100,200")
    parser.add_argument("--seconds", type=int, default=40)
    parser.add_argument("--json")
    parser.add_argument("--one", action="store_true", help="intern: genau ein Szenario in diesem Prozess")
    args = parser.parse_args()
    if args.one:  # Modulzustand (Datenbankpfad) gilt je Prozess: jedes Szenario braucht einen eigenen
        print(json.dumps(asyncio.run(scenario(args.engine, int(args.clients), args.seconds)), ensure_ascii=False))
        return
    engines = ("threads", "async") if args.engine == "beide" else (args.engine,)
    results = []
    for clients in [int(x) for x in args.clients.split(",")]:
        for engine in engines:
            done = subprocess.run([sys.executable, __file__, "--one", "--engine", engine, "--clients", str(clients), "--seconds", str(args.seconds)],
                                  capture_output=True, text=True)
            lines = [l for l in done.stdout.splitlines() if l.startswith("{")]
            result = json.loads(lines[-1]) if lines else {"Engine": engine, "Clients": clients, "Fehler": "Szenario abgebrochen: " + done.stderr[-300:]}
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
    if args.json:
        meta = {"Plattform": f"{platform.system()} {platform.machine()} Python {platform.python_version()}",
                "Art": "Simulation: echtes mTLS über Loopback, Serverprozess getrennt vom Lasterzeuger, keine echten Clients"}
        Path(args.json).write_text(json.dumps({"Meta": meta, "Ergebnisse": results}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
