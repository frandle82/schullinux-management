#!/usr/bin/env python3
"""Simulierter Lasttest 0.17.0: Dateiverwaltung (Upload in Stücken, Aufträge, Übertragungsplätze) und Zertifikatserneuerung neben dem Agentenverkehr.

SIMULATION, KEINE HARDWAREABNAHME. Ein Rechner, Loopback, Lasterzeuger (ein Python-Prozess) und Serverprozess getrennt. Kein Nginx, kein echtes SFTP,
keine echten Clients. Der SFTP-Ausführer des Servers ist durch eine Attrappe ersetzt (--sim-mbps, --sim-latency, --sim-collect-mib): sie schläft
Latenz + Größe/Rate je Gerät und meldet den Teilauftrag als ok (Prüfung "SIMULIERT"). Alles andere ist echter Servercode: mTLS-Kanal, Aktionen,
Upload in Stücken mit Reservierung/Fsync/Prüfsumme, Auftragswarteschlange, Platzplaner, Zertifikatserneuerung mit echter openssl-Signatur.

Der Serverprozess ist `manage.py serve` (temporäre Datenbank und Datenverzeichnis, keine Produktionsdaten); ihn startet dieselbe Datei mit --serve, damit
die Attrappe im Prozess eingehängt werden kann (app.exec_distribute/exec_collect ersetzen, sonst unverändert).

  python3 tools/loadtest_files.py [--clients 10,25,50,100,200] [--json datei.json]
Phasen je Stufe: Leerlauf, Sammelnachricht ohne Dateilast, Upload in Stücken (mit erzwungenem Abbruch und Wiederaufnahme), Sammelnachricht bei belegten
Plätzen (Verteilen/Einsammeln gegen alle Geräte), Zertifikatserneuerung aller Geräte. Prüfungsabschluss (exams_close.py) wird nur ausgewiesen, nicht gemessen.
"""
import argparse, asyncio, hashlib, http.client, json, os, platform, resource, runpy, socket, sqlite3, ssl, subprocess, sys, tempfile, threading, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
MIB = 1024 * 1024
BATCH = 100  # device_ids je Anfrage: der Server erlaubt höchstens 100 Empfänger (app.device_ids)
PHASES = ("Leerlauf", "ohne_Dateilast", "Upload", "mit_Dateilast")


# ---------- reine Hilfsfunktionen (tests/test_loadtest_files.py) ----------

def percentile(values, q):
    """Nächster-Rang-Perzentil (q in 0..100); None bei leerer Liste."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * q // 100))
    return ordered[int(rank) - 1]


def batches(ids, size=BATCH):
    return [ids[i:i + size] for i in range(0, len(ids), size)]


def content_range(offset, length, total):
    return f"bytes {offset}-{offset + length - 1}/{total}"


def sim_seconds(size, mbps, latency):
    """Dauer eines simulierten Gerätetransfers: feste Latenz plus Größe/Rate (MiB/s)."""
    return latency + (size / MIB) / mbps if mbps > 0 else latency


def summarize(samples, start, end):
    """samples: Liste (t, cpu_s, rss_mb, threads, fds, wal_mb) im Takt; liefert CPU-Mittel/-Spitze (% eines Kerns) und Spitzen der übrigen Werte im Fenster."""
    window = [s for s in samples if start <= s[0] <= end]
    if len(window) < 2:
        return {"Proben": len(window)}
    rates = [100 * (b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(window, window[1:]) if b[0] > a[0]]
    return {"Proben": len(window), "CPU_Mittel_Prozent": round(100 * (window[-1][1] - window[0][1]) / (window[-1][0] - window[0][0]), 1),
            "CPU_Spitze_Prozent": round(max(rates), 1) if rates else None, "RSS_Mittel_MB": round(sum(s[2] for s in window) / len(window), 1),
            "RSS_Spitze_MB": round(max(s[2] for s in window), 1), "Threads_Spitze": max(s[3] for s in window), "Dateideskriptoren_Spitze": max(s[4] for s in window),
            "WAL_Spitze_MB": round(max(s[5] for s in window), 2)}


def delivery_stats(rounds):
    """rounds: Liste von {'per_device': [s], 'last': s|None, 'http': [s], 'missing': n} -> p50/p95 über alle Geräte und Runden."""
    per_device = [x for r in rounds for x in r["per_device"]]
    last = [r["last"] for r in rounds if r["last"] is not None]
    http_s = [x for r in rounds for x in r["http"]]
    f = lambda v: None if v is None else round(v, 3)
    return {"Runden": len(rounds), "Zustellung_je_Gerät_s_p50": f(percentile(per_device, 50)), "Zustellung_je_Gerät_s_p95": f(percentile(per_device, 95)),
            "Zustellung_je_Gerät_s_max": f(max(per_device) if per_device else None), "Zustellung_letztes_Gerät_s_p50": f(percentile(last, 50)),
            "Zustellung_letztes_Gerät_s_p95": f(percentile(last, 95)), "Bedienaktion_HTTP_s_p50": f(percentile(http_s, 50)), "Bedienaktion_HTTP_s_p95": f(percentile(http_s, 95)),
            "nicht_zugestellt": sum(r["missing"] for r in rounds)}


def raise_nofile(target=10240):
    """Dateideskriptor-Limit anheben (macOS-Standard 256 reicht für 200 Clients nicht); gibt (weich, hart) nach dem Versuch zurück."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = target if hard == resource.RLIM_INFINITY else min(target, hard)
    if soft == resource.RLIM_INFINITY or soft >= wanted:
        return soft, hard
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))
    except (ValueError, OSError):
        pass
    return resource.getrlimit(resource.RLIMIT_NOFILE)


# ---------- Attrappe des SFTP-Ausführers (im Serverprozess) ----------

def make_executors(mbps, latency, collect_mib, workers=4, sleep=time.sleep):
    """(exec_distribute, exec_collect) mit der Signatur (job, items, ctl) der Warteschlange; keine Netz- und Dateizugriffe, nur Zeit und gemeldete Bytes."""
    def run(items, ctl, size_of):
        def one(item):
            if ctl.cancelled():
                return None  # bleibt pending und wird vom Auftrag als abgebrochen abgeschlossen (wie der echte Ausführer)
            ctl.start_item(item["seq"])
            size = size_of(item)
            sleep(sim_seconds(size, mbps, latency))
            ctl.finish_item(item["seq"], "ok", size, size, None, "SIMULIERT")
            return item["seq"]
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(items))), thread_name_prefix="sim-sftp") as pool:
            return [x for x in pool.map(one, items) if x is not None]

    def distribute(job, items, ctl):
        run(items, ctl, lambda item: int(item.get("size") or 0))

    def collect(job, items, ctl):
        run(items, ctl, lambda item: int(collect_mib * MIB))
    return distribute, collect


def serve_main(port, bind="127.0.0.1"):
    """Serverprozess: wie `manage.py serve`, aber mit Attrappe als Ausführer und (optional) dauernd belegtem Platz eines Prüfungsabschlusses."""
    raise_nofile()
    import app, transfers
    dist, coll = make_executors(float(os.getenv("SLMC_SIM_MBPS", "50")), float(os.getenv("SLMC_SIM_LATENCY", "0.25")), float(os.getenv("SLMC_SIM_COLLECT_MIB", "2")))
    app.exec_distribute, app.exec_collect = dist, coll  # app.tw() liest die Namen bei jedem Aufruf
    import agent_server
    counter, lock, original = {"calls": 0, "running": 0, "max_running": 0}, threading.Lock(), agent_server.openssl
    counter_file = Path(os.environ["SCHULLINUX_DATA_DIR"]) / "openssl-counter.json"

    def counted(*a, **k):
        with lock:
            counter["calls"] += 1
            counter["running"] += 1
            counter["max_running"] = max(counter["max_running"], counter["running"])
        try:
            return original(*a, **k)
        finally:
            with lock:
                counter["running"] -= 1
                counter_file.write_text(json.dumps(counter))
    agent_server.openssl = counted  # nur Zähler (Aufrufe, gleichzeitige Prozesse); Verhalten unverändert
    if os.getenv("SLMC_SIM_HOLD_EXAM") == "1":
        app.tw()
        transfers.acquire(exam=True)  # simuliert einen laufenden Prüfungsabschluss: der reservierte vierte Platz ist belegt
    sys.argv = [str(ROOT / "manage.py"), "serve", "--bind", bind, "--port", str(port)]
    runpy.run_path(str(ROOT / "manage.py"), run_name="__main__")


# ---------- Lasterzeuger ----------

def req(port, method, path, data=None, headers=None, raw=None, timeout=60):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        body = raw if raw is not None else (json.dumps(data) if data is not None else None)
        conn.request(method, path, body, {"Content-Type": "application/json" if raw is None else "application/octet-stream", **(headers or {})})
        response = conn.getresponse()
        content = response.read()
        try:
            parsed = json.loads(content or b"{}")
        except ValueError:
            parsed = {}
        return response.status, dict(response.getheaders()), parsed
    finally:
        conn.close()


class Fileload:
    """Zähler und Arbeiter der Dateilast (Threads, blockierende HTTP-Aufrufe)."""

    def __init__(self, port, heads, ids, file_bytes, chunk_hint):
        self.port, self.heads, self.ids, self.data, self.stop = port, heads, ids, file_bytes, threading.Event()
        self.sha = hashlib.sha256(file_bytes).hexdigest()
        self.codes, self.lock = Counter(), threading.Lock()
        self.uploads, self.interruptions, self.resumed_ok, self.failures = [], 0, 0, []
        self.submitted, self.submit_busy = Counter(), Counter()
        self.job_ids, self.seq = [], 0

    def count(self, status):
        with self.lock:
            self.codes[str(status)] += 1

    def api(self, head, method, path, data=None, raw=None, headers=None):
        status, h, body = req(self.port, method, path, data, {**head, **(headers or {})}, raw)
        self.count(status)
        return status, h, body

    def upload(self, head, name, interrupt, deadline_s=60):
        """Ein Upload in Stücken; bei interrupt wird das zweite Stück nach der Hälfte der Bytes hart abgebrochen und über den Statusabruf wieder aufgenommen."""
        size, started = len(self.data), time.monotonic()
        status, _, session = self.api(head, "POST", "/api/uploads", {"filename": name, "size": size, "sha256": self.sha})
        if status not in (200, 201):
            raise RuntimeError(f"Sitzung {status}")
        uid, chunk, offset, broken = session["id"], session["chunk"], 0, False
        waited_429 = 0
        while offset < size:
            if time.monotonic() - started > deadline_s:
                raise TimeoutError("Upload-Zeitlimit (Plätze belegt?)")
            length = min(chunk, size - offset)
            if interrupt and not broken and offset >= chunk:
                conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
                try:
                    conn.putrequest("PUT", f"/api/uploads/{uid}")
                    for k, v in {**head, "Content-Range": content_range(offset, length, size), "Content-Length": str(length), "Content-Type": "application/octet-stream"}.items():
                        conn.putheader(k, v)
                    conn.endheaders()
                    conn.send(self.data[offset:offset + length // 2])
                except OSError:  # Platz belegt (429, Server schließt sofort): kein Abbruch mitten im Stück, später erneut versuchen
                    self.count("Verbindungsabbruch")
                    conn.close()
                    time.sleep(0.5)
                    continue
                broken = True
                conn.close()  # Verbindung bricht mitten im Stück ab
                with self.lock:
                    self.interruptions += 1
                time.sleep(0.5)
                status, _, state = self.api(head, "GET", f"/api/uploads/{uid}")
                if status != 200 or state.get("received") != offset:
                    raise RuntimeError(f"Wiederaufnahme: Offset {state.get('received')} statt {offset}")
                with self.lock:
                    self.resumed_ok += 1
                continue
            try:
                status, headers, out = self.api(head, "PUT", f"/api/uploads/{uid}", raw=self.data[offset:offset + length], headers={"Content-Range": content_range(offset, length, size)})
            except OSError:  # der Server antwortet 429 und schließt, bevor das Stück gelesen ist: der Client sieht Verbindungsabbruch
                self.count("Verbindungsabbruch")
                waited_429 += 1
                time.sleep(0.5)
                continue
            if status == 429:  # alle Plätze belegt: kurz warten, erneut (die echte Oberfläche wiederholt ebenfalls)
                waited_429 += 1
                time.sleep(0.5)
                continue
            if status != 200:
                raise RuntimeError(f"Stück {status}: {out.get('error', '')[:80]}")
            offset = out["received"]
        if out.get("state") != "consumed" or "file_id" not in out:
            raise RuntimeError("Upload nicht abgeschlossen: " + str(out.get("state")))
        with self.lock:
            self.uploads.append({"s": round(time.monotonic() - started, 2), "bytes": size, "wartezeit_429": waited_429})
        return out["file_id"]

    def submit(self, head, kind, body):
        """Verteilen/Einsammeln gegen alle Geräte, in Anfragen zu höchstens 100 Empfängern; zählt 429/507."""
        for part in batches(self.ids):
            status, _, out = self.api(head, "POST", f"/api/files/{kind}", {**body, "device_ids": part})
            if status == 202:
                with self.lock:
                    self.submitted[kind] += 1
                    self.job_ids.append((head, out["id"]))
            elif status in (429, 507):
                with self.lock:
                    self.submit_busy[f"{kind}_{status}"] += 1
            else:
                with self.lock:
                    self.failures.append(f"{kind} {status}")

    def teacher_loop(self, index, duration, collect_only=False):
        head, end, n = self.heads[index], time.monotonic() + duration, 0
        while time.monotonic() < end and not self.stop.is_set():
            try:
                if collect_only:
                    self.submit(head, "collect", {})
                    self.stop.wait(3)
                    continue
                n += 1
                file_id = self.upload(head, f"last-{index}-{n}-{time.monotonic_ns()}.bin", False, deadline_s=max(5, end - time.monotonic()))
                self.submit(head, "distribute", {"file_id": file_id})
            except (RuntimeError, TimeoutError, OSError) as error:
                with self.lock:
                    self.failures.append(f"Lehrkraft {index}: {str(error)[:80]}")
                self.stop.wait(1)


def sampler_thread(pid, base, samples, queue, stop, proc_stats):
    """1-Hz-Probe: CPU-Sekunden, RSS, Threads, offene Dateien, WAL-Größe des Serverprozesses; Auftragswarteschlange aus der Datenbank (nur lesend)."""
    db = base / "db.sqlite"
    while not stop.is_set():
        try:
            rss, threads, cpu = proc_stats(pid)
            fds = fd_count(pid)
            wal = (base / "db.sqlite-wal").stat().st_size / MIB if (base / "db.sqlite-wal").exists() else 0.0
            samples.append((time.monotonic(), cpu, rss, threads, fds, wal))
            try:
                c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=0.5)
                rows = dict(c.execute("SELECT state,COUNT(*) FROM transfer_jobs GROUP BY state").fetchall())
                c.close()
                queue.append((time.monotonic(), rows.get("queued", 0), rows.get("running", 0) + rows.get("cancelling", 0)))
            except sqlite3.Error:
                pass
        except Exception:
            pass
        stop.wait(1.0)


def fd_count(pid):
    fd_dir = Path(f"/proc/{pid}/fd")
    if fd_dir.exists():
        return len(list(fd_dir.iterdir()))
    out = subprocess.run(["lsof", "-n", "-P", "-p", str(pid)], capture_output=True, text=True).stdout
    return max(0, len(out.splitlines()) - 1)


def device_info():
    info = {"Plattform": platform.platform(), "Architektur": platform.machine(), "Python": platform.python_version(), "CPU_Kerne": os.cpu_count()}
    try:
        if sys.platform == "darwin":
            info["CPU"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
            info["RAM_GiB"] = round(int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2 ** 30, 1)
        else:
            lines = Path("/proc/cpuinfo").read_text().splitlines()
            info["CPU"] = next((l.split(":", 1)[1].strip() for l in lines if l.startswith("model name")), "")
            info["RAM_GiB"] = round(int(next(l for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemTotal")).split()[1]) / 2 ** 20, 1)
    except Exception:
        pass
    info["openssl"] = subprocess.run(["openssl", "version"], capture_output=True, text=True).stdout.strip()
    return info


async def message_rounds(base, web_port, head, ids, stats, seconds, period=2.0):
    """Sammelnachricht an alle Geräte (in Anfragen zu 100); Zustellzeit je Gerät und bis zum letzten Gerät, HTTP-Dauer der Bedienaktion."""
    rounds, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        sent, before, http_s, ok = time.monotonic(), len(stats["received"]), [], True
        for part in batches(ids):
            t = time.monotonic()
            status, _, _ = await asyncio.to_thread(req, web_port, "POST", "/api/action", {"action": "nachricht", "text": "Lasttest", "device_ids": part}, head)
            http_s.append(time.monotonic() - t)
            ok = ok and status == 200
            if status != 200:
                stats["errors"] += 1
        for _ in range(300):
            if len({d for _, d in stats["received"][before:]}) >= len(ids):
                break
            await asyncio.sleep(0.05)
        first = {}
        for t, d in stats["received"][before:]:
            first.setdefault(d, t)
        per_device = [t - sent for t in first.values()]
        rounds.append({"per_device": per_device, "last": max(per_device) if per_device else None, "http": http_s, "missing": len(ids) - len(first)})
        await asyncio.sleep(max(0, period - (time.monotonic() - sent)))
    return rounds


async def http_post_tls(context, port, path, value):
    reader, writer = await asyncio.open_connection("127.0.0.1", port, ssl=context)
    body = json.dumps(value).encode()
    writer.write(f"POST {path} HTTP/1.0\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), 60)
    writer.close()
    head, _, payload = raw.partition(b"\r\n\r\n")
    status = int(head.split(b" ", 2)[1])
    try:
        return status, json.loads(payload or b"{}")
    except ValueError:
        return status, {}


async def renew_phase(base, directory, certs, agent_port, ids, server_pid, agent_server):
    """Alle Geräte erneuern gleichzeitig über ECHTES mTLS: /v1/renew mit dem alten, /v1/renew/confirm auf neuer Verbindung mit dem neuen Zertifikat."""
    def counter():
        try:
            return json.loads((base / "openssl-counter.json").read_text())
        except (OSError, ValueError):
            return {"calls": 0, "max_running": 0}
    before = counter()
    results = []

    async def one(i):
        t0 = time.monotonic()
        try:
            old = ssl.create_default_context(cafile=str(directory / "ca.crt"))
            old.load_cert_chain(certs / f"{i}.crt", certs / f"{i}.key")
            previous = agent_server.fingerprint(ssl.PEM_cert_to_DER_cert((certs / f"{i}.crt").read_text()))
            status, answer = await http_post_tls(old, agent_port, "/v1/renew", {"protocol": agent_server.PROTOCOL, "csr": (certs / f"{i}.new.csr").read_text()})
            t1 = time.monotonic()
            if status != 200:
                return {"ok": False, "step": "renew", "status": status, "s": t1 - t0}
            (certs / f"{i}.new.crt").write_text(answer["certificate"])
            new = ssl.create_default_context(cafile=str(directory / "ca.crt"))
            new.load_cert_chain(certs / f"{i}.new.crt", certs / f"{i}.new.key")
            status, answer = await http_post_tls(new, agent_port, "/v1/renew/confirm", {"protocol": agent_server.PROTOCOL, "renewal_id": answer["renewal_id"], "previous_fingerprint": previous})
            t2 = time.monotonic()
            return {"ok": status == 200 and answer.get("ok") is True, "step": "confirm", "status": status, "renew_s": t1 - t0, "confirm_s": t2 - t1, "s": t2 - t0}
        except Exception as error:
            return {"ok": False, "step": "ausnahme", "status": repr(error)[:80], "s": time.monotonic() - t0}
    start = time.monotonic()
    results = await asyncio.gather(*[one(i) for i in ids])
    wall = time.monotonic() - start
    after = counter()
    good = [r for r in results if r["ok"]]
    f = lambda v: None if v is None else round(v, 3)
    c = sqlite3.connect(f"file:{base / 'db.sqlite'}?mode=ro", uri=True, timeout=2)
    signed = c.execute("SELECT COUNT(*) FROM agent_certs WHERE renewal_id IS NOT NULL").fetchone()[0]
    active_new = c.execute("SELECT COUNT(*) FROM agent_certs WHERE state='active' AND renewed_from IS NOT NULL").fetchone()[0]
    retiring = c.execute("SELECT COUNT(*) FROM agent_certs WHERE state='retiring'").fetchone()[0]
    c.close()
    return {"Geräte": len(ids), "Erfolgreich": len(good), "Fehlgeschlagen": len(results) - len(good), "Fehlerarten": dict(Counter(f"{r['step']}:{r['status']}" for r in results if not r["ok"])),
            "Dauer_gesamt_s": f(wall), "je_Gerät_s_p50": f(percentile([r["s"] for r in good], 50)), "je_Gerät_s_p95": f(percentile([r["s"] for r in good], 95)),
            "renew_s_p95": f(percentile([r["renew_s"] for r in good], 95)), "confirm_s_p95": f(percentile([r["confirm_s"] for r in good], 95)),
            "Signaturen_laut_Datenbank": signed, "openssl_Aufrufe_Server": after["calls"] - before["calls"], "openssl_gleichzeitig_max": after["max_running"],
            "Zertifikate_active_erneuert": active_new, "Zertifikate_retiring": retiring, "Weg": "echtes mTLS über Loopback (/v1/renew, /v1/renew/confirm), echte openssl-Signatur"}


def prepare_files(base, clients, agent_port):
    """Datenbank, PKI, Geräte und Zertifikate wie loadtest_tls.prepare, aber mit kurzlebigen Client-Zertifikaten (30 Tage < Fenster 60 Tage), damit die
    Erneuerung fällig ist, und mit Schlüssel/Antrag für das Nachfolgezertifikat je Gerät."""
    import agent_server
    import loadtest_tls as lt
    original_sign, original_days = agent_server.sign, agent_server.DAYS_LEAF

    def short_sign(*a, **k):
        agent_server.DAYS_LEAF = 30
        try:
            return original_sign(*a, **k)
        finally:
            agent_server.DAYS_LEAF = original_days
    agent_server.sign = short_sign
    try:
        directory, certs, cfg = lt.prepare(base, clients, agent_port, "async", "channel")
    finally:
        agent_server.sign = original_sign

    def new_request(i):
        agent_server.new_key(certs / f"{i}.new.key")
        agent_server.openssl("req", "-new", "-key", str(certs / f"{i}.new.key"), "-subj", f"/CN=pc{i}", "-out", str(certs / f"{i}.new.csr"))
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(new_request, range(1, clients + 1)))
    return directory, certs, cfg


async def scenario(clients, args):
    import loadtest_tls as lt
    raise_nofile()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        web_port, agent_port = lt.free_port(), lt.free_port()
        directory, certs, cfg = prepare_files(base, clients, agent_port)
        import agent_server
        env = {**os.environ, "SCHULLINUX_AGENT_CONFIG": str(cfg), "SCHULLINUX_CONFIG": str(base / "veyon.json"), "PYTHONUNBUFFERED": "1",
               "SLMC_SIM_MBPS": str(args.sim_mbps), "SLMC_SIM_LATENCY": str(args.sim_latency), "SLMC_SIM_COLLECT_MIB": str(args.sim_collect_mib),
               "SLMC_SIM_HOLD_EXAM": "1" if args.hold_exam_lane else "0"}
        server = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--serve", "--port", str(web_port)], env=env, stdout=subprocess.DEVNULL,
                                  stderr=None if os.getenv("LOADTEST_VERBOSE") else subprocess.DEVNULL, cwd=ROOT)
        samples, queue, stop_sampler = [], [], threading.Event()
        sampler = None
        try:
            for port in (agent_port, web_port):
                for _ in range(300):
                    try:
                        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                            break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("Der Serverprozess ist vorzeitig beendet")
                        await asyncio.sleep(0.1)
            status, headers, data = lt.web(web_port, "POST", "/api/login", {"username": "admin", "password": lt.PASSWORD})
            admin = {"Cookie": headers["Set-Cookie"].split(";")[0], "X-CSRF-Token": data["csrf"]}
            heads = []
            for t in range(3):
                lt.web(web_port, "POST", "/api/users", {"username": f"lehrer{t}", "password": "LehrerPasswort123", "role": "lehrkraft"}, admin)
                _, h, d = lt.web(web_port, "POST", "/api/login", {"username": f"lehrer{t}", "password": "LehrerPasswort123"})
                heads.append({"Cookie": h["Set-Cookie"].split(";")[0], "X-CSRF-Token": d["csrf"]})
            ids = list(range(1, clients + 1))
            stats = {"beats": 0, "errors": 0, "received": [], "last_error": ""}
            stop = asyncio.Event()
            tasks = [asyncio.ensure_future(lt.AGENTS["channel"](i, directory, certs, agent_port, stats).run(stop)) for i in ids]
            await asyncio.sleep(min(15, 3 + clients / 10))
            sampler = threading.Thread(target=sampler_thread, args=(server.pid, base, samples, queue, stop_sampler, lt.proc_stats), daemon=True)
            sampler.start()
            marks = {}
            marks["Leerlauf"] = (time.monotonic(), None)
            await asyncio.sleep(args.idle_seconds)
            marks["Leerlauf"] = (marks["Leerlauf"][0], time.monotonic())
            t = time.monotonic()
            rounds_a = await message_rounds(base, web_port, admin, ids, stats, args.message_seconds)
            marks["ohne_Dateilast"] = (t, time.monotonic())
            # Upload in Stücken: 3 Lehrkräfte je zwei parallele Uploads, der erste je Lehrkraft mit erzwungenem Abbruch im zweiten Stück
            data_bytes = os.urandom(int(args.file_mib * MIB))
            load = Fileload(web_port, heads, ids, data_bytes, 0)
            t = time.monotonic()
            jobs = [(h, k) for h in range(3) for k in range(2)]
            upload_errors = []

            def upload_worker(h, k):
                n, end_u = 0, time.monotonic() + args.upload_seconds
                while time.monotonic() < end_u and n < args.uploads_per_worker:
                    try:
                        load.upload(heads[h], f"up-{h}-{k}-{n}-{time.monotonic_ns()}.bin", interrupt=(k == 0 and n == 0), deadline_s=args.upload_deadline)
                    except Exception as error:
                        upload_errors.append(repr(error)[:100])
                        return
                    n += 1
            with ThreadPoolExecutor(len(jobs)) as pool:
                for fut in [pool.submit(upload_worker, h, k) for h, k in jobs]:
                    fut.result()
            upload_wall = time.monotonic() - t
            marks["Upload"] = (t, time.monotonic())
            upload_codes = dict(load.codes)
            # Dateilast bei belegten Plätzen: zwei Lehrkräfte laden hoch und verteilen an alle Geräte, die dritte sammelt ein; Nachrichten laufen daneben
            load.codes.clear()
            load.stop.clear()
            before_uploads = len(load.uploads)
            workers = [threading.Thread(target=load.teacher_loop, args=(0, args.load_seconds)), threading.Thread(target=load.teacher_loop, args=(1, args.load_seconds)),
                       threading.Thread(target=load.teacher_loop, args=(2, args.load_seconds, True))]
            t = time.monotonic()
            for w in workers:
                w.start()
            await asyncio.sleep(1.5)
            rounds_b = await message_rounds(base, web_port, admin, ids, stats, args.load_seconds - 1.5)
            marks["mit_Dateilast"] = (t, time.monotonic())
            load.stop.set()
            for w in workers:
                w.join(20)
            # Aufträge am Ende beenden (Statistik zuerst aus der Datenbank, dann abbrechen)
            c = sqlite3.connect(f"file:{base / 'db.sqlite'}?mode=ro", uri=True, timeout=2)
            job_rows = c.execute("SELECT kind,state,COUNT(*),COALESCE(SUM(done_bytes),0),COALESCE(SUM(items_done),0) FROM transfer_jobs GROUP BY kind,state").fetchall()
            c.close()
            for head, job_id in load.job_ids:
                try:
                    req(web_port, "POST", f"/api/transfers/{job_id}/cancel", {}, head)
                except OSError:
                    pass
            stop_sampler.set()
            sampler.join(3)
            window = {k: summarize(samples, *v) for k, v in marks.items()}
            q = [x for x in queue if marks["mit_Dateilast"][0] <= x[0] <= marks["mit_Dateilast"][1]]
            sim_bytes = sum(r[3] for r in job_rows if r[0] == "distribute")
            sim_items = sum(r[4] for r in job_rows)
            span = marks["mit_Dateilast"][1] - marks["mit_Dateilast"][0]
            uploads_b = load.uploads[before_uploads:]
            up_done = load.uploads[:before_uploads]
            result = {
                "Clients": clients, "Basisverkehr": "mTLS-Kanal (WebSocket, wie 0.16.0)",
                "Leerlauf": window["Leerlauf"],
                "ohne_Dateilast": {**window["ohne_Dateilast"], **delivery_stats(rounds_a)},
                "Upload": {**window["Upload"], "Parallele_Uploads": len(jobs), "Uploads_fertig": len(up_done), "Datei_MiB": args.file_mib, "Dauer_gesamt_s": round(upload_wall, 2),
                           "Durchsatz_MiB_s_gesamt": round(sum(u["bytes"] for u in up_done) / MIB / upload_wall, 1) if upload_wall else None,
                           "je_Upload_s_p50": percentile([u["s"] for u in up_done], 50), "je_Upload_s_max": max([u["s"] for u in up_done], default=None),
                           "erzwungene_Abbrüche": load.interruptions, "Wiederaufnahme_ok": load.resumed_ok, "HTTP_Status": dict(sorted(upload_codes.items())),
                           "Fehler": upload_errors},
                "mit_Dateilast": {**window["mit_Dateilast"], **delivery_stats(rounds_b), "Dauer_s": round(span, 1),
                                  "Uploads_währenddessen_fertig": len(uploads_b), "Upload_Wartezeit_429_Summe_Versuche": sum(u["wartezeit_429"] for u in uploads_b),
                                  "Aufträge_eingereicht": dict(load.submitted), "Einreichung_abgewiesen": dict(load.submit_busy), "HTTP_Status": dict(sorted(load.codes.items())),
                                  "Warteschlange_max": max([x[1] for x in q], default=None), "Aufträge_laufend_max": max([x[2] for x in q], default=None),
                                  "Aufträge_Zustände_Datenbank": [{"Art": r[0], "Zustand": r[1], "Anzahl": r[2], "Teilaufträge_ok": r[4]} for r in job_rows],
                                  "Verteildurchsatz_simuliert_MB_s": round(sim_bytes / MIB / span, 1) if span else None, "Teilaufträge_ok_gesamt": sim_items,
                                  "Fehler_Lehrkräfte": load.failures[:10], "Fehler_Lehrkräfte_Anzahl": len(load.failures)},
                "Agentenverkehr_Fehler": stats["errors"], **({"Letzter_Agentenfehler": stats["last_error"]} if stats["errors"] else {}), "Meldungen_beantwortet": stats["beats"]}
            # Erneuerung: Agentenkanäle zuerst beenden (der alte Kanal schließt bei der Bestätigung ohnehin), dann alle Geräte gleichzeitig
            stop.set()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.sleep(1)
            r0, w0 = lt.proc_stats(server.pid), time.monotonic()
            result["Erneuerung"] = await renew_phase(base, directory, certs, agent_port, ids, server.pid, agent_server)
            r1, w1 = lt.proc_stats(server.pid), time.monotonic()
            result["Erneuerung"]["CPU_Mittel_Prozent"] = round(100 * (r1[2] - r0[2]) / (w1 - w0), 1)
            result["Erneuerung"]["RSS_nachher_MB"] = round(r1[0], 1)
            result["Nofile_Limit_weich_Lasterzeuger"] = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
            return result
        finally:
            stop_sampler.set()
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--clients", default="10,25,50,100,200")
    parser.add_argument("--json")
    parser.add_argument("--sim-mbps", type=float, default=50.0, help="Attrappe: Rate je Gerät in MiB/s")
    parser.add_argument("--sim-latency", type=float, default=0.25, help="Attrappe: feste Latenz je Gerät in s (Verbindung, Rücklesen)")
    parser.add_argument("--sim-collect-mib", type=float, default=2.0, help="Attrappe: Bytes je Gerät beim Einsammeln")
    parser.add_argument("--no-hold-exam-lane", dest="hold_exam_lane", action="store_false", help="vierten (reservierten) Platz nicht belegen")
    parser.add_argument("--file-mib", type=float, default=24.0, help="Größe je Upload (8-MiB-Stücke)")
    parser.add_argument("--idle-seconds", type=float, default=20.0, help="Leerlauf (wie 0.16.0 20 s: deckt einen 25-s-Meldetakt weitgehend ab)")
    parser.add_argument("--message-seconds", type=float, default=6.0, help="Phase ohne Dateilast")
    parser.add_argument("--load-seconds", type=float, default=14.0, help="Phase mit Dateilast")
    parser.add_argument("--upload-deadline", type=float, default=30.0)
    parser.add_argument("--uploads-per-worker", type=int, default=4, help="Obergrenze je paralleler Upload-Schleife (begrenzt den Plattenverbrauch)")
    parser.add_argument("--upload-seconds", type=float, default=5.0, help="Dauer der Upload-Phase (sechs parallele Uploads, fortlaufend)")
    parser.add_argument("--one", action="store_true", help="intern: genau eine Stufe in diesem Prozess")
    parser.add_argument("--serve", action="store_true", help="intern: Serverprozess mit Attrappe")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if args.serve:
        serve_main(args.port)
        return
    if args.one:
        print(json.dumps(asyncio.run(scenario(int(args.clients), args)), ensure_ascii=False))
        return
    nofile = raise_nofile()
    extra = [a for a in ("--sim-mbps", str(args.sim_mbps), "--sim-latency", str(args.sim_latency), "--sim-collect-mib", str(args.sim_collect_mib), "--file-mib", str(args.file_mib),
                         "--idle-seconds", str(args.idle_seconds), "--message-seconds", str(args.message_seconds), "--load-seconds", str(args.load_seconds),
                         "--upload-deadline", str(args.upload_deadline), "--upload-seconds", str(args.upload_seconds), "--uploads-per-worker", str(args.uploads_per_worker))] + ([] if args.hold_exam_lane else ["--no-hold-exam-lane"])
    results = []
    for clients in [int(x) for x in args.clients.split(",")]:
        started = time.time()
        done = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--one", "--clients", str(clients), *extra], capture_output=True, text=True)
        lines = [l for l in done.stdout.splitlines() if l.startswith("{")]
        result = json.loads(lines[-1]) if lines else {"Clients": clients, "Fehler": "Stufe abgebrochen: " + (done.stderr or done.stdout)[-400:]}
        result["Laufzeit_Stufe_s"] = round(time.time() - started)
        results.append(result)
        print(json.dumps(result, ensure_ascii=False), flush=True)
    if args.json:
        meta = {"Art": "SIMULATION: Loopback, eine Maschine, kein Nginx, kein echtes SFTP, keine echten Clients; keine Hardwareabnahme",
                **device_info(), "Datum": time.strftime("%Y-%m-%d"), "Version": (ROOT / "VERSION").read_text().strip(),
                "Git_HEAD": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip(),
                "Nofile_Limit_Lasterzeuger_weich_hart": [str(x) for x in nofile], "Attrappe_SFTP": {"MiB_s_je_Gerät": args.sim_mbps, "Latenz_s": args.sim_latency, "Einsammeln_MiB_je_Gerät": args.sim_collect_mib},
                "Vierter_Platz_belegt": args.hold_exam_lane, "Prüfungsabschluss": "nicht gemessen" + (" (exams_close.py vorhanden, Szenario im Werkzeug nicht umgesetzt)" if (ROOT / "exams_close.py").exists() else " (exams_close.py fehlt im Stand)"),
                "Stufen": args.clients}
        Path(args.json).write_text(json.dumps({"Meta": meta, "Ergebnisse": results}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
