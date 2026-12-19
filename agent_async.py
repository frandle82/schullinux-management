"""Asynchroner Agentenserver (0.15.0, optional): dieselben mTLS-Endpunkte wie agent_server.Server, aber eine Ereignisschleife statt eines
Threads je offener Meldung. Aktivierung: "engine": "async" in /etc/schullinux/agent.json (Standard bleibt "threads").

Gleich bleiben: Port, Zertifikate und CA (agent-pki), Protokoll v1 (docs/AGENT_PROTOCOL.md), Pfade, Statuscodes, Antworttexte, Prüfung des
Zertifikats gegen die Datenbank bei jeder Meldung (Widerruf wirkt sofort), Grenzen MAX_CONNECTIONS und PER_ADDRESS, Frist DEADLINE bis zur
geprüften Meldung. Neu: das Warten auf Aufträge belegt nur eine Coroutine; alle Datenbankarbeit läuft in einem kleinen, festen Thread-Pool.
Bestehende registrierte Clients brauchen keine Änderung (HTTP/1.0 mit Connection: close wie bisher).
"""
import asyncio, http, json, logging, re, socket, ssl, threading, time
from concurrent.futures import ThreadPoolExecutor

import agent_channel
import certlife
import agent_server as core
import agent_update
import onboarding

LOG = logging.getLogger("schullinux.agent")
DB_WORKERS = 8  # gleichzeitige Auftragsprüfungen je Meldung (überwiegend Lesen; Ablauf und Zustellung schreiben kurz, Sperren sind selten); feste Obergrenze unabhängig von der Zahl der Geräte
WRITE_WORKERS = 4  # Schreibvorgänge (Meldungen, Bilder, Berichte): warten sie auf eine Sperre, bleiben die Abfragen der übrigen Geräte unberührt (0.15.1)
ASYNC_CONNECTIONS = 600  # Standard bei engine async: jeder Agent hält dauerhaft einen Kanal (Platz für 200 Geräte samt Neuverbindungen; Dateideskriptoren beachten)
KEEPALIVE_IDLE = 90  # Sekunden, die eine ruhende HTTP/1.1-Verbindung (nur Messvariante, agent.json "keepalive") offen bleibt
IO_WORKERS = 2  # Dateien lesen (Agent-Pakete): ein großer Download blockiert weder Abfragen noch Schreibvorgänge
MAX_HEADER = 16384
SHOT_PATH = re.compile(r"/v1/screenshot/([0-9a-f]{32})")
UPDATE_PATH = re.compile(r"/v1/update/([0-9.]{5,20})/(manifest\.json|manifest\.sig|package\.tar\.gz)")


class BadRequest(Exception):
    pass


class AsyncServer:
    """Gleiche Schnittstelle wie ThreadingHTTPServer für die Anwendung und die Tests: server_address, serve_forever, shutdown, server_close."""

    def __init__(self, address, context, connect_db, limits=None):
        self.context, self.connect_db = context, connect_db
        self.data_dir, self.names = (limits or {}).get("data_dir"), (limits or {}).get("server_names", [])
        self.max_connections = (limits or {}).get("max_connections", ASYNC_CONNECTIONS)
        self.per_address = (limits or {}).get("per_address", core.PER_ADDRESS)
        self.channel_enabled = (limits or {}).get("channel", True)
        self.keepalive = (limits or {}).get("keepalive", False)  # experimentell: nur für den Messvergleich (tools/loadtest_transport.py)
        family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        self.socket = socket.socket(family, socket.SOCK_STREAM)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(address)
        self.socket.listen(128)
        self.socket.setblocking(False)
        self.server_address = self.socket.getsockname()
        self.executor = ThreadPoolExecutor(max_workers=DB_WORKERS, thread_name_prefix="sl-agent-db")
        self.writers = ThreadPoolExecutor(max_workers=WRITE_WORKERS, thread_name_prefix="sl-agent-wr")
        self.files = ThreadPoolExecutor(max_workers=IO_WORKERS, thread_name_prefix="sl-agent-io")
        self.loop, self.events, self.active, self.total = None, {}, {}, 0
        self.channels = agent_channel.Registry()
        self.stopped, self.ready = threading.Event(), threading.Event()
        self.stop_requested = False

    # Lebenslauf

    def serve_forever(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.loop.set_exception_handler(self._quiet)
        core.WAKE_HOOKS.append(self._hook)
        try:
            self.loop.run_until_complete(self._main())
        finally:
            if self._hook in core.WAKE_HOOKS:
                core.WAKE_HOOKS.remove(self._hook)
            self.loop.close()
            self.stopped.set()

    @staticmethod
    def _quiet(loop, context):
        # Abgebrochene oder unzulässige TLS-Handschläge sind im Betrieb normal (Portscans, fremde Zertifikate).
        LOG.debug("Agent-Ereignisschleife: %s", context.get("message"))

    async def _main(self):
        self.stop = asyncio.Event()
        if self.stop_requested:
            self.stop.set()
        acceptor = asyncio.ensure_future(self.accept_loop())
        self.ready.set()
        await self.stop.wait()
        acceptor.cancel()
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def accept_loop(self):
        """Annahme mit Grenzen VOR dem TLS-Handschlag: eine Adresse, die ihre Plätze belegt, kostet nur noch das Schließen."""
        loop = asyncio.get_running_loop()
        while True:
            try:
                conn, peer = await loop.sock_accept(self.socket)
            except OSError:
                if self.stop.is_set() or self.socket.fileno() < 0:
                    return
                await asyncio.sleep(0.05)
                continue
            address = peer[0]
            if self.total >= self.max_connections or self.active.get(address, 0) >= self.per_address:
                conn.close()
                continue
            self.total += 1
            self.active[address] = self.active.get(address, 0) + 1
            conn.setblocking(False)
            asyncio.ensure_future(self.connection(conn, address, loop.time()))

    async def connection(self, conn, address, accepted):
        transport = None
        try:
            loop = asyncio.get_running_loop()
            reader = asyncio.StreamReader(limit=MAX_HEADER)
            protocol = asyncio.StreamReaderProtocol(reader)
            transport, _ = await loop.connect_accepted_socket(lambda: protocol, conn, ssl=self.context, ssl_handshake_timeout=core.DEADLINE)
            writer = asyncio.StreamWriter(transport, protocol, reader, loop)
            await self.serve(reader, writer, address, max(1.0, core.DEADLINE - (loop.time() - accepted)))
        except (asyncio.CancelledError, ConnectionError, ssl.SSLError, OSError, asyncio.TimeoutError, TimeoutError, asyncio.IncompleteReadError) as error:
            LOG.info("Agent-Verbindung von %s abgebrochen: %s", address, error.__class__.__name__)
        except Exception:  # noqa: BLE001 - eine fehlerhafte Verbindung darf den Server nie beenden
            LOG.exception("Agent-Verbindung von %s: unerwarteter Fehler", address)
        finally:
            self.total -= 1
            self.active[address] -= 1
            if not self.active[address]:
                del self.active[address]
            if transport is not None:
                transport.abort() if transport.is_closing() else transport.close()
            else:
                conn.close()

    def shutdown(self):
        self.stop_requested = True
        if self.loop and self.loop.is_running():
            self.loop.call_soon_threadsafe(lambda: self.stop.set())
            self.stopped.wait(10)

    def server_close(self):
        try:
            self.socket.close()
        except OSError:
            pass
        for pool in (self.executor, self.writers, self.files):
            pool.shutdown(wait=False, cancel_futures=True)

    # Weckrufe aus anderen Threads (agent_server.notify)

    def _hook(self, devices):
        if self.loop and self.loop.is_running():
            try:
                self.loop.call_soon_threadsafe(self._wake, None if devices is None else list(devices))
            except RuntimeError:  # Schleife schließt gerade (Herunterfahren): der Aufrufer darf deshalb nicht scheitern
                pass

    def _wake(self, devices):
        self.channels.wake(devices)
        for device, event in list(self.events.items()):
            if devices is None or device in devices:
                event.set()

    # Hilfen

    def run(self, function, *args):
        return self.loop.run_in_executor(self.executor, function, *args)

    def write(self, function, *args):
        return self.loop.run_in_executor(self.writers, function, *args)

    def read_file(self, function, *args):
        return self.loop.run_in_executor(self.files, function, *args)

    @staticmethod
    async def answer(writer, status, value=None, raw=None, content_type="application/json; charset=utf-8", keep=False):
        if raw is None:
            raw = json.dumps(value, ensure_ascii=False).encode()
        phrase = http.HTTPStatus(status).phrase
        version, connection = ("1.1", "keep-alive") if keep else ("1.0", "close")
        writer.write(f"HTTP/{version} {status} {phrase}\r\nContent-Type: {content_type}\r\nContent-Length: {len(raw)}\r\nConnection: {connection}\r\n\r\n".encode() + raw)
        await writer.drain()

    async def read_request(self, reader):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.LimitOverrunError, asyncio.IncompleteReadError):
            raise BadRequest()
        lines = head[:-4].decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) != 3 or not parts[2].startswith("HTTP/") or len(lines) > 64:
            raise BadRequest()
        headers = {}
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            if not sep:
                raise BadRequest()
            key = name.strip().lower()
            if key in headers and key in ("content-length", "host"):
                raise BadRequest()  # doppelte Längenangabe: Mehrdeutigkeit gar nicht erst zulassen
            headers[key] = value.strip()
        if "transfer-encoding" in headers:
            raise BadRequest()
        headers[":version"] = parts[2]
        return parts[0], parts[1], headers

    async def serve(self, reader, writer, address, remaining):
        ssl_object = writer.get_extra_info("ssl_object")
        der = ssl_object.getpeercert(binary_form=True) if ssl_object else None
        if not der:
            return
        print_ = core.fingerprint(der)
        after = core.peer_not_after(ssl_object)
        first = True
        while True:
            state, keep = None, False
            try:
                # Frist bis zur geprüften Meldung (wie bisher), danach darf die Meldung auf Aufträge warten.
                async with asyncio.timeout(remaining) as deadline:  # Handschlag und Anfrage zusammen höchstens DEADLINE (wie der Thread-Server)
                    try:
                        method, path, headers = await self.read_request(reader)
                    except BadRequest:
                        if first:
                            raise
                        return  # ruhende Verbindung (HTTP/1.1, nur Messvariante) vom Client beendet
                    headers[":after"] = after  # nur intern: ein Client kann keinen Namen mit ":" am Anfang senden
                    if method == "POST":
                        state = await self.post(reader, writer, path, headers, print_, address, deadline)
                        keep = bool(state) and self.keepalive and path == "/v1/heartbeat" and headers.get(":version") == "HTTP/1.1" \
                            and "keep-alive" in headers.get("connection", "").lower()
                    elif method == "GET" and path == agent_channel.PATH and self.channel_enabled:
                        state = await self.upgrade(reader, writer, headers, print_, address)
                        if not state:
                            return
                        deadline.reschedule(None)  # geprüft: ab jetzt gilt die Leerlaufzeit des Kanals
                        return await state.run()
                    elif method == "GET":
                        await self.get(writer, path, print_)
                        return
                    else:
                        return await self.answer(writer, 501, {"error": "Nicht unterstützt"})
            except BadRequest:
                return await self.answer(writer, 400, {"error": "Anfrage ungültig"})
            if not state:
                return
            if not await self.wait_for_commands(reader, writer, print_, *state, keep=keep) or not keep:
                return
            first, remaining = False, KEEPALIVE_IDLE

    async def upgrade(self, reader, writer, headers, print_, address):
        """Persistenter Kanal (0.16.0): WebSocket nur für ein aktives Zertifikat; sonst dieselben Antworten wie bei /v1/heartbeat."""
        if not agent_channel.valid_upgrade(headers):
            await self.answer(writer, 400, {"error": "Anfrage ungültig"})
            return None

        def device():
            with self.connect_db() as c:
                return certlife.check(c, print_, "agent", headers.get(":after"))
        device_id, status = await self.run(device)
        if device_id is None:
            await self.answer(writer, *core.refusal(status))
            return None
        writer.write(agent_channel.handshake_response(headers["sec-websocket-key"]))
        await asyncio.wait_for(writer.drain(), agent_channel.SEND_TIMEOUT)
        return agent_channel.Channel(self, reader, writer, print_, address, device_id)

    # POST

    async def post(self, reader, writer, path, headers, print_, address, deadline):
        shot = SHOT_PATH.fullmatch(path)
        raw_length = headers.get("content-length", "")
        length = int(raw_length) if raw_length.isascii() and raw_length.isdigit() else None  # int() erlaubte auch "+5" und "1_0"
        if shot:
            if length is None:
                await self.answer(writer, 400, {"error": "Anfrage ungültig"})
                return None
            if not 0 < length <= core.SHOT_MAX:
                await self.answer(writer, 413, {"error": "Bild zu groß"})
                return None

            def allowed():
                with self.connect_db() as c:  # erst berechtigen, dann lesen
                    device_id = core.device_for(c, print_)
                    return device_id is not None and c.execute("SELECT 1 FROM agent_jobs WHERE id=? AND device_id=? AND action='screenshot' "
                                                               "AND status IN ('delivered','running')", (shot.group(1), device_id)).fetchone()
            if not await self.run(allowed):
                await self.answer(writer, 403, {"ok": False})
                return None
            raw = await reader.readexactly(length)
            ok = await self.write(core.store_shot, self.connect_db, print_, shot.group(1), raw, (headers.get("content-type") or "").split(";")[0].strip())
            await self.answer(writer, 200 if ok else 403, {"ok": ok})
            return None
        if length is None:
            await self.answer(writer, 400, {"error": "Meldung ungültig"})
            return None
        if path in ("/v1/renew", "/v1/renew/confirm") and 0 < length <= core.MAX_BODY:
            try:
                data = json.loads(await reader.readexactly(length))
            except (ValueError, RecursionError):
                await self.answer(writer, 400, {"error": "Meldung ungültig"})
                return None
            if path == "/v1/renew":
                status, value = await self.write(core.renew, self.connect_db, self.data_dir, self.names, print_, data, headers.get(":after"))
            else:
                status, value = await self.write(core.renew_confirm, self.connect_db, print_, data, headers.get(":after"))
            await self.answer(writer, status, value)
            return None
        if path == "/v1/setup-report" and 0 < length <= core.MAX_BODY:
            try:
                data = json.loads(await reader.readexactly(length))
            except (ValueError, RecursionError):
                await self.answer(writer, 400, {"error": "Meldung ungültig"})
                return None
            status, value = await self.write(onboarding.store_report, self.connect_db, print_, data)
            await self.answer(writer, status, value)
            return None
        if path != "/v1/heartbeat" or not 0 < length <= core.MAX_BODY:
            await self.answer(writer, 404, {"error": "Nicht gefunden"})
            return None
        try:
            data = json.loads(await reader.readexactly(length))
        except (ValueError, RecursionError):
            await self.answer(writer, 400, {"error": "Meldung ungültig"})
            return None
        early, device_id = await self.write(core.heartbeat_begin, self.connect_db, print_, data, address, headers.get(":after"))
        if early:
            await self.answer(writer, *early)
            return None
        deadline.reschedule(None)  # geprüft: ab jetzt gilt nur die Wartezeit der Meldung
        if data.get("result"):
            core.notify([])
        return data, device_id

    async def wait_for_commands(self, reader, writer, print_, data, device_id, keep=False):
        event = self.events.setdefault(device_id, asyncio.Event())
        limit = core.heartbeat_deadline(data)
        # Trennt der Client während des Wartens, endet die Meldung sofort (kein verwaister Zustand).
        gone = asyncio.ensure_future(reader.read(1))
        first = None
        try:
            while True:
                event.clear()
                response, first = await self.run(core.heartbeat_poll, self.connect_db, print_, data, device_id, first, limit)
                if response:
                    break
                wait = asyncio.ensure_future(asyncio.wait_for(event.wait(), max(0.0, min(limit - time.monotonic(), core.POLL_FALLBACK))))
                done, _ = await asyncio.wait({wait, gone}, return_when=asyncio.FIRST_COMPLETED)
                if gone in done:
                    wait.cancel()
                    return False
                try:
                    wait.result()
                except (asyncio.TimeoutError, TimeoutError):
                    pass
            alive = not gone.done()
        finally:
            gone.cancel()
        # Trennte der Client schon, bevor etwas gesendet wurde, gehen zugestellte Aufträge zurück in die Warteschlange (0.15.1).
        response = await self.write(core.settle, self.connect_db, response, lambda: alive)
        await self.answer(writer, *response, keep=keep)
        return True

    # GET

    async def get(self, writer, path, print_):
        """Update-Paket für genau den Agenten, dem ein Auftrag für diese Version zugestellt wurde; /v1/setup-extras für Reparaturen."""
        def device():
            with self.connect_db() as c:
                return core.device_for(c, print_)
        refused = (403, {"error": "Zertifikat ist nicht (mehr) zugelassen"})
        if path == "/v1/setup-extras":
            device_id = await self.run(device)
            if device_id is None or not core.EXTRAS_HOOK:
                return await self.answer(writer, *refused)
            return await self.answer(writer, 200, await self.run(core.EXTRAS_HOOK, device_id))
        match = UPDATE_PATH.fullmatch(path)
        if not match:
            return await self.answer(writer, 404, {"error": "Nicht gefunden"})
        version, name = match.groups()

        def package():
            with self.connect_db() as c:
                device_id = core.device_for(c, print_)
                if device_id is None:
                    return refused
                job = c.execute("SELECT 1 FROM agent_update_jobs WHERE device_id=? AND kind='update' AND target_version=? AND delivered_at IS NOT NULL "
                                "AND state IN ('downloading','verifying')", (device_id, version)).fetchone()
                found = agent_update.package_file(c, version, name) if job else None
            return (200, found) if found else (404, {"error": "Nicht gefunden"})
        status, value = await self.run(package)
        if status == 200:
            value = await self.read_file(value.read_bytes)  # große Datei: eigener Pool, nicht der der Datenbankabfragen
        if status == 200:
            return await self.answer(writer, 200, raw=value, content_type="application/octet-stream")
        await self.answer(writer, status, value)


def make_server(settings, data_dir, connect_db):
    directory = core.ensure_pki(data_dir, settings["server_names"])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_cert_chain(directory / "server.crt", directory / "server.key")
    context.load_verify_locations(directory / "ca.crt")
    return AsyncServer((settings["bind"], settings["port"]), context, connect_db, {**settings, "data_dir": data_dir})
