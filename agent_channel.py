"""Persistenter Agentenkanal (0.16.0): WebSocket (RFC 6455) über denselben mTLS-Port 8444, nur im asynchronen Agentenserver.

Verbindungsidentität: das Client-Zertifikat (Fingerabdruck -> Gerät) wie bisher; je Verbindung eine zufällige Kennung (conn).
Je Gerät höchstens ein Kanal: ein neuer löst den alten ab (Close 4409). Ein gesperrtes Zertifikat beendet den Kanal sofort (4403).

Nachrichten (Textframes, JSON):
  Client -> Server  {"t":"beat","seq":N,"body":{...}}  gleicher Inhalt wie /v1/heartbeat (wait wird ignoriert); Antwort: "answer" mit "re":N
                    {"t":"ack","ids":[...]}      Empfangsbestätigung für zugestellte Aufträge (setzt agent_jobs.ack_at)
  Server -> Client  {"t":"hello","conn":...,"interval":30,"idle":90}
                    {"t":"answer","body":{...}}  Antwort auf "beat" ODER ungefragte Zustellung (Push), gleiche Form wie die HTTP-Antwort
Aufträge werden unverändert über core.heartbeat_poll/deliver_job zugestellt (jede ID höchstens einmal, nie wiederholt). Geht der Kanal
vor dem Senden verloren, legt core.settle den Auftrag zurück; nach dem Senden ohne Ergebnis wird er sichtbar "unknown".

Nur Standardbibliothek. Der Codec ist absichtlich streng: keine Fragmentierung, keine Erweiterungen, Clientframes müssen maskiert sein.
"""
import asyncio, base64, hashlib, json, logging, sqlite3, struct, time, uuid

import agent_server as core

LOG = logging.getLogger("schullinux.agent")
PATH = "/v2/channel"
GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
PROBE_AFTER = 40  # Sekunden Stille, ab denen der Server vor einer Zustellung erst prüft, ob der Client noch antwortet (C17-034)
PROBE_WAIT = 3  # so lange darf die Antwort auf die Prüfung dauern
IDLE = 90  # Sekunden ohne Nachricht des Clients, dann trennt der Server (der Agent meldet sich spätestens alle 30 s)
MAX_FRAME = core.MAX_BODY
SEND_TIMEOUT = 10  # Sekunden, die ein Schreibvorgang auf einen Client warten darf, der nicht mehr liest
FRAME_BURST = 60  # alle Nachrichten (Meldung, Bestätigung, Ping) je BEAT_WINDOW; Meldungen zusätzlich begrenzt
BEAT_BURST, BEAT_WINDOW = 20, 10.0  # höchstens 20 Meldungen je 10 s je Kanal
OPEN, CLOSE_NORMAL, CLOSE_PROTOCOL, CLOSE_TOO_BIG, CLOSE_REVOKED, CLOSE_SUPERSEDED, CLOSE_RATE = None, 1000, 1002, 1009, 4403, 4409, 4429
TEXT, BINARY, CLOSE, PING, PONG = 0x1, 0x2, 0x8, 0x9, 0xA


class ProtocolError(Exception):
    def __init__(self, code=CLOSE_PROTOCOL):
        super().__init__(code)
        self.code = code


def accept_key(key):
    return base64.b64encode(hashlib.sha1(key.encode("ascii") + GUID).digest()).decode()


def valid_key(key):
    try:
        return len(base64.b64decode(key, validate=True)) == 16
    except (ValueError, TypeError):
        return False


def unmask(payload, key):
    """XOR mit dem 4-Byte-Schlüssel in einem Schritt (Ganzzahlarithmetik statt einer Python-Schleife je Byte)."""
    size = len(payload)
    if not size:
        return b""
    pad = (key * (size // 4 + 1))[:size]
    return (int.from_bytes(payload, "big") ^ int.from_bytes(pad, "big")).to_bytes(size, "big")


def encode(opcode, payload=b"", mask=None):
    """Ein einzelner, nicht fragmentierter Frame. mask: 4 Bytes (Client) oder None (Server)."""
    head = bytearray([0x80 | opcode])
    size = len(payload)
    flag = 0x80 if mask else 0
    if size < 126:
        head.append(flag | size)
    elif size < 65536:
        head += bytes([flag | 126]) + struct.pack(">H", size)
    else:
        head += bytes([flag | 127]) + struct.pack(">Q", size)
    if mask:
        head += mask
        payload = unmask(payload, mask)
    return bytes(head) + payload


async def read_frame(reader, require_mask=True, limit=MAX_FRAME):
    """(Opcode, Nutzdaten). ProtocolError bei Verstößen; IncompleteReadError, wenn die Gegenseite schließt."""
    first, second = await reader.readexactly(2)
    if first & 0x70 or not first & 0x80:
        raise ProtocolError()  # Erweiterungsbits oder Fragmentierung sind nicht ausgehandelt
    opcode, masked, size = first & 0x0F, bool(second & 0x80), second & 0x7F
    if opcode not in (TEXT, BINARY, CLOSE, PING, PONG) or masked != require_mask:
        raise ProtocolError()
    if size == 126:
        size = struct.unpack(">H", await reader.readexactly(2))[0]
    elif size == 127:
        size = struct.unpack(">Q", await reader.readexactly(8))[0]
    if opcode >= CLOSE and size > 125:
        raise ProtocolError()
    if size > limit:
        raise ProtocolError(CLOSE_TOO_BIG)
    key = await reader.readexactly(4) if masked else None
    payload = await reader.readexactly(size) if size else b""
    if key:
        payload = unmask(payload, key)
    return opcode, payload


def close_frame(code, reason=""):
    return encode(CLOSE, struct.pack(">H", code) + reason.encode()[:100])


def clean_ids(value):
    return [x for x in value[:8] if isinstance(x, str) and 0 < len(x) <= 64] if isinstance(value, list) else []


class Registry:
    """Offene Kanäle je Gerät (nur im Speicher). Ein neuer Kanal löst den vorhandenen desselben Geräts ab."""

    def __init__(self):
        self.by_device = {}

    def add(self, device_id, channel):
        previous = self.by_device.get(device_id)
        self.by_device[device_id] = channel
        core.CHANNEL_DEVICES.add(device_id)
        if previous:
            previous.kick(CLOSE_SUPERSEDED)

    def remove(self, device_id, channel):
        if self.by_device.get(device_id) is channel:
            del self.by_device[device_id]
            core.CHANNEL_DEVICES.discard(device_id)

    def wake(self, devices):
        for device_id, channel in list(self.by_device.items()):
            if devices is None or device_id in devices:
                channel.wake.set()

    def __len__(self):
        return len(self.by_device)


class Channel:
    def __init__(self, server, reader, writer, print_, address, device_id):
        self.server, self.reader, self.writer, self.print_, self.address, self.device_id = server, reader, writer, print_, address, device_id
        self.conn = uuid.uuid4().hex
        self.wake, self.closing, self.data, self.first = asyncio.Event(), None, None, None
        self.beats, self.frames, self.gone = [], [], False
        self.opened = self.last_beat = self.heard = time.monotonic()  # Leerlauf zählt ab der letzten MELDUNG, nicht ab Weckrufen oder Pings

    def kick(self, code):
        self.closing = code
        self.wake.set()

    async def flush(self):
        """Schreiben mit Frist: ein Client, der nicht mehr liest, darf den Kanal (und seinen Verbindungsplatz) nicht dauerhaft blockieren."""
        try:
            await asyncio.wait_for(self.writer.drain(), SEND_TIMEOUT)
        except (asyncio.TimeoutError, TimeoutError):
            self.gone = True
            self.writer.transport.abort()
            raise ConnectionError("Kanal: Client liest nicht")

    async def send(self, value):
        self.writer.write(encode(TEXT, json.dumps(value, ensure_ascii=False).encode()))
        await self.flush()

    def alive(self):
        """Nur an einen Kanal zustellen, der noch der aktuelle ist, nicht abgelöst wird und noch offen scheint."""
        return (not self.gone and not self.closing and not self.writer.is_closing()
                and self.server.channels.by_device.get(self.device_id) is self and time.monotonic() - self.last_beat < IDLE)

    async def close(self, code):
        try:
            self.writer.write(close_frame(code))
            await asyncio.wait_for(self.writer.drain(), 2)
        except (OSError, asyncio.TimeoutError, TimeoutError, ConnectionError):
            pass

    def rate_ok(self, kind="beat"):
        now = time.monotonic()
        self.frames = [x for x in self.frames if x > now - BEAT_WINDOW] + [now]
        if len(self.frames) > FRAME_BURST:
            return False
        if kind == "beat":
            self.beats = [x for x in self.beats if x > now - BEAT_WINDOW] + [now]
            return len(self.beats) <= BEAT_BURST
        return True

    async def pump(self, frames):
        """Liest Frames des Clients in eine Warteschlange; None heißt: Verbindung zu Ende (oder Protokollfehler)."""
        try:
            while True:
                frame = await read_frame(self.reader)
                self.heard = time.monotonic()  # jedes Frame (auch PONG) belegt, dass die Verbindung lebt
                await frames.put(frame)
        except ProtocolError as error:
            await frames.put(("error", error.code))
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            await frames.put(None)

    async def run(self):
        server = self.server
        frames = asyncio.Queue(maxsize=4)  # Gegendruck: ein Client, der schneller sendet als der Server bearbeitet, wird über TCP gebremst
        pump = asyncio.ensure_future(self.pump(frames))
        server.channels.add(self.device_id, self)
        LOG.info("Agent-Kanal %s von Gerät %s geöffnet (%s)", self.conn[:8], self.device_id, self.address)
        try:
            await self.send({"t": "hello", "conn": self.conn, "interval": core.INTERVAL, "idle": IDLE})
            while True:
                if self.closing:
                    return await self.close(self.closing)
                get = asyncio.ensure_future(frames.get())
                wake = asyncio.ensure_future(self.wake.wait())
                try:
                    left = IDLE - (time.monotonic() - self.last_beat)
                    done, _ = await asyncio.wait({get, wake}, timeout=max(0.0, left), return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in (get, wake):
                        if not task.done():
                            task.cancel()
                if not done or time.monotonic() - self.last_beat >= IDLE:
                    return await self.close(CLOSE_NORMAL)  # still: der Agent meldet sich nicht mehr (auch wenn Weckrufe oder Pings kommen)
                if get in done:
                    item = get.result()
                    if item is None:
                        self.gone = True
                        return
                    if not await self.handle(*item):
                        return
                if wake in done:
                    self.wake.clear()
                    if self.closing:
                        return await self.close(self.closing)
                    if not await self.push():
                        return
        except (ConnectionError, OSError, asyncio.IncompleteReadError):
            self.gone = True
        except sqlite3.Error as error:
            # Datenbank vorübergehend nicht verfügbar: der Kanal endet ohne Traceback, der Agent baut ihn neu auf (zugestellte, nicht gesendete Aufträge bleiben "delivered"/"unknown", nie doppelt).
            LOG.warning("Agent-Kanal %s: Datenbankfehler (%s); Kanal wird geschlossen", self.conn[:8], type(error).__name__)
            self.gone = True
        finally:
            pump.cancel()
            server.channels.remove(self.device_id, self)
            LOG.info("Agent-Kanal %s von Gerät %s geschlossen", self.conn[:8], self.device_id)

    async def handle(self, opcode, payload=b""):
        """False beendet den Kanal."""
        if opcode == "error":
            await self.close(payload)
            return False
        if opcode == CLOSE:
            await self.close(CLOSE_NORMAL)
            return False
        if not self.rate_ok("frame"):
            await self.close(CLOSE_RATE)
            return False
        if opcode == PING:
            self.writer.write(encode(PONG, payload[:125]))
            await self.flush()
            return True
        if opcode == PONG:
            return True
        if opcode != TEXT:
            await self.close(CLOSE_PROTOCOL)
            return False
        try:
            message = json.loads(payload)
        except (ValueError, RecursionError):
            message = None
        if not isinstance(message, dict):
            await self.close(CLOSE_PROTOCOL)
            return False
        if message.get("t") == "ack":
            await self.server.write(core.apply_ack, self.server.connect_db, self.device_id, clean_ids(message.get("ids")))
            return True
        if message.get("t") != "beat" or not isinstance(message.get("body"), dict):
            await self.close(CLOSE_PROTOCOL)
            return False
        if not self.rate_ok("beat"):
            await self.close(CLOSE_RATE)
            return False
        seq = message.get("seq")
        return await self.beat(message["body"], seq if type(seq) is int else None)

    async def beat(self, data, seq=None):
        server = self.server
        data["wait"] = 0  # der Kanal wartet nicht je Meldung, Zustellung geschieht ereignisgesteuert
        early, device_id = await server.write(core.heartbeat_begin, server.connect_db, self.print_, data, self.address)
        if early:
            await self.send({"t": "answer", "body": early[1], "status": early[0], "re": seq})
            await self.close(CLOSE_REVOKED if early[0] == 403 else CLOSE_SUPERSEDED if early[0] == 409 else CLOSE_PROTOCOL)
            return False
        if device_id != self.device_id:  # das Zertifikat gehört nicht mehr zu diesem Gerät (neu registriert)
            await self.close(CLOSE_REVOKED)
            return False
        if data.get("result"):
            core.notify([])
        data["_channel"] = True  # Zustellung gilt erst mit der Empfangsbestätigung (C17-007)
        self.data, self.first = data, None
        self.last_beat = time.monotonic()
        self.wake.clear()  # der Weckruf der eigenen Meldung (Generation) braucht keine zweite Abfrage; die folgende Abfrage deckt alles Frühere ab
        response, self.first = await server.run(core.heartbeat_poll, server.connect_db, self.print_, data, device_id, None, time.monotonic())
        return await self.deliver(response, seq)

    async def probe(self):
        """Lebenszeichen vor einer Zustellung. Nach einem Adresswechsel des Geräts bleibt die Verbindung ohne Fehlermeldung stumm; ein dorthin
        gesendeter Auftrag ginge verloren (unknown). Antwortet der Client nicht, wird der Kanal verworfen: der Auftrag bleibt pending und
        kommt über die neue Verbindung des Agenten (C17-034)."""
        if time.monotonic() - self.heard < PROBE_AFTER:
            return True
        sent = time.monotonic()
        try:
            self.writer.write(encode(PING))
            await self.flush()
            while self.heard < sent and time.monotonic() - sent < PROBE_WAIT:
                await asyncio.sleep(0.05)
        except (ConnectionError, OSError):
            self.gone = True
            return False
        if self.heard >= sent:
            return True
        LOG.info("Agent-Kanal %s von Gerät %s antwortet nicht; Kanal wird verworfen", self.conn[:8], self.device_id)
        self.gone = True
        self.writer.transport.abort()
        return False

    async def push(self):
        """Ungefragte Zustellung nach einem Weckruf: nur senden, wenn es etwas gibt (Auftrag, Live-Änderung) oder das Zertifikat nicht mehr gilt."""
        server = self.server
        if not await self.probe():
            return False
        if self.data is None:
            # Noch keine Meldung: nur das Zertifikat prüfen, damit ein Widerruf auch einen stillen Kanal beendet.
            state = await server.run(core.channel_state, server.connect_db, self.print_)
            if state != "active":
                await self.close(CLOSE_SUPERSEDED if state == "retiring" else CLOSE_REVOKED)  # 4409 abgelöst, 4403 widerrufen
                return False
            return True
        response, self.first = await server.run(core.heartbeat_poll, server.connect_db, self.print_, self.data, self.device_id, self.first,
                                                time.monotonic() + 3600)
        if response is None:
            return True
        return await self.deliver(response)  # (Antwort ohne "re": ungefragte Zustellung)

    async def deliver(self, response, seq=None):
        if response[0] in (403, 409):
            await self.close(CLOSE_REVOKED if response[0] == 403 else CLOSE_SUPERSEDED)
            return False
        if response[0] == 200 and response[1].get("superseded"):
            await self.close(CLOSE_SUPERSEDED)  # eine andere Verbindung derselben Identität ist jünger
            return False
        response = await self.server.write(core.settle, self.server.connect_db, response, self.alive)
        self.first = set(response[1].get("live") or []) if response[0] == 200 else self.first  # nach einem Push nicht erneut dieselbe Live-Änderung melden
        message = {"t": "answer", "body": response[1], "status": response[0]}
        if seq is not None:
            message["re"] = seq  # Antwort auf genau diese Meldung; ohne "re" ist es eine ungefragte Zustellung
        await self.send(message)
        return True


def handshake_response(key):
    return ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n").encode()


def valid_upgrade(headers):
    return (headers.get("upgrade", "").lower() == "websocket" and "upgrade" in headers.get("connection", "").lower()
            and headers.get("sec-websocket-version") == "13" and valid_key(headers.get("sec-websocket-key", "")))
