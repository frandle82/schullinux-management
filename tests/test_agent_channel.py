#!/usr/bin/env python3
"""Persistenter Agentenkanal (0.16.0, agent_channel.py): echter mTLS-Server (engine=async), WebSocket-Client aus der Standardbibliothek.
Geprüft: Handshake nur mit gültigem Zertifikat, Zustellung auf Meldung und per Push, Empfangsbestätigung, Ablösung durch einen neuen Kanal,
sofortiges Ende bei Widerruf, strenger Frame-Codec, Ratenbegrenzung, Zurücklegen eines Auftrags bei vorab geschlossener Verbindung."""
import base64, json, os, socket, ssl, struct, threading, time, unittest

import agent_channel
import agent_server
import app
import tests.test_agent as base

CAPS = ['heartbeat', 'message']
BODY = {'protocol': 1, 'version': base.client.VERSION, 'capabilities': CAPS,
        'report': {'user': 'x', 'graphical': True, 'hostname': 'pc', 'screen_lock': False, 'input_lock': False, 'apps': []}}


class Socket:
    """Minimaler WebSocket-Client für Tests (maskiert wie ein echter Client)."""

    def __init__(self, port, context, path=agent_channel.PATH):
        raw = socket.create_connection(('127.0.0.1', port), timeout=5)
        self.tls = context.wrap_socket(raw, server_hostname='127.0.0.1')
        self.tls.settimeout(5)
        key = base64.b64encode(os.urandom(16)).decode()
        self.tls.sendall((f'GET {path} HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                          f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        self.head = b''
        while b'\r\n\r\n' not in self.head:
            chunk = self.tls.recv(4096)
            if not chunk:
                break
            self.head += chunk
        self.head, _, self.buffer = self.head.partition(b'\r\n\r\n')
        self.key = key

    def status(self):
        return int(self.head.split(b' ')[1])

    def send_raw(self, data):
        self.tls.sendall(data)

    def send(self, value):
        self.tls.sendall(agent_channel.encode(agent_channel.TEXT, json.dumps(value).encode(), os.urandom(4)))

    def need(self, n):
        while len(self.buffer) < n:
            chunk = self.tls.recv(65536)
            if not chunk:
                raise EOFError()
            self.buffer += chunk
        data, self.buffer = self.buffer[:n], self.buffer[n:]
        return data

    def frame(self, timeout=5):
        self.tls.settimeout(timeout)
        first, second = self.need(2)
        size = second & 0x7F
        if size == 126:
            size = struct.unpack('>H', self.need(2))[0]
        elif size == 127:
            size = struct.unpack('>Q', self.need(8))[0]
        return first & 0x0F, self.need(size)

    def message(self, timeout=5):
        opcode, payload = self.frame(timeout)
        self.assert_text = opcode
        if opcode == agent_channel.CLOSE:
            return {'close': struct.unpack('>H', payload[:2])[0] if payload else 1005}
        return json.loads(payload)

    def close(self):
        try:
            self.tls.close()
        except OSError:
            pass


class ChannelTest(base.AgentTest):
    def setUp(self):
        if self._testMethodName not in ChannelTest.__dict__:
            self.skipTest('geerbert, kein Test des Kanals')
        super().setUp()

    def start_server(self):
        server = agent_server.make_server({'bind': '127.0.0.1', 'port': 0, 'server_names': ['127.0.0.1', 'localhost'], 'engine': 'async'}, app.DATA, app.con)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.assertTrue(server.ready.wait(10))
        self.server = server
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def context(self):
        context = ssl.create_default_context(cafile=str(base.client.STATE / 'ca.crt'))
        context.load_cert_chain(base.client.STATE / 'client.crt', base.client.STATE / 'client.key')
        return context

    def open(self, port):
        ws = Socket(port, self.context())
        self.addCleanup(ws.close)
        return ws

    def ready(self):
        port = self.start_server()
        self.install_client(port)
        ws = self.open(port)
        self.assertEqual(ws.status(), 101)
        hello = ws.message()
        self.assertEqual(hello['t'], 'hello')
        return port, ws, hello

    def queue(self, text='x'):
        with app.con() as c:
            c.execute('BEGIN IMMEDIATE')
            return agent_server.create_job(c, 'admin', 'b', 1, 'message', {'text': text, 'seconds': 5})

    def job(self, job_id):
        with app.con() as c:
            return dict(c.execute('SELECT * FROM agent_jobs WHERE id=?', (job_id,)).fetchone())

    def test_handshake_hello_and_beat_answer(self):
        _, ws, hello = self.ready()
        self.assertRegex(hello['conn'], '^[0-9a-f]{32}$')
        self.assertEqual(ws.head.split(b'\r\n')[1:2], [b'Upgrade: websocket'])
        self.assertIn(b'Sec-WebSocket-Accept: ' + agent_channel.accept_key(ws.key).encode(), ws.head)
        ws.send({'t': 'beat', 'body': BODY})
        answer = ws.message()
        self.assertEqual((answer['t'], answer['status'], answer['body']['commands']), ('answer', 200, []))
        self.assertEqual(self.agents()[0]['state'], 'verbunden')

    def test_job_is_pushed_without_a_beat_exactly_once_and_ack_is_stored(self):
        _, ws, _ = self.ready()
        ws.send({'t': 'beat', 'body': BODY})
        ws.message()
        started = time.monotonic()
        job = self.queue()
        agent_server.notify([1])
        pushed = ws.message()
        self.assertLess(time.monotonic() - started, 2, 'Push statt Abfrage im 25-Sekunden-Takt')
        self.assertEqual([c['id'] for c in pushed['body']['commands']], [job])
        self.assertEqual(self.job(job)['status'], 'delivered')
        view = agent_server.job_view(self.job(job), int(time.time()))
        self.assertIsNone(view['delivered_at'], 'C17-007: vor der Empfangsbestätigung keine Zustellzeit')
        self.assertTrue(view['dispatched_at'])
        ws.send({'t': 'ack', 'ids': [job, 'fremd']})
        for _ in range(50):
            if self.job(job)['ack_at']:
                break
            time.sleep(0.05)
        self.assertTrue(self.job(job)['ack_at'])
        self.assertEqual(agent_server.job_view(self.job(job), int(time.time()))['delivered_at'], self.job(job)['ack_at'])
        ws.send({'t': 'beat', 'body': {**BODY, 'result': {'id': job, 'ok': True}}})
        again = ws.message()
        self.assertEqual(again['body']['commands'], [], 'nie ein zweites Mal')
        self.assertEqual(self.job(job)['status'], 'success')

    def test_a_new_channel_of_the_same_device_replaces_the_old_one(self):
        port, first, _ = self.ready()
        second = self.open(port)
        self.assertEqual(second.message()['t'], 'hello')
        self.assertEqual(first.message(), {'close': agent_channel.CLOSE_SUPERSEDED})
        job = self.queue()
        second.send({'t': 'beat', 'body': BODY})
        self.assertEqual([c['id'] for c in second.message()['body']['commands']], [job])

    def test_revocation_closes_the_channel_at_once_and_blocks_reconnecting(self):
        port, ws, _ = self.ready()
        ws.send({'t': 'beat', 'body': BODY})
        ws.message()
        self.assertEqual(self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin)[2]['revoked'], 1)
        self.assertEqual(ws.message(), {'close': agent_channel.CLOSE_REVOKED})
        again = self.open(port)
        self.assertEqual(again.status(), 403)

    def test_without_client_certificate_there_is_no_channel(self):
        port, _, _ = self.ready()
        context = ssl.create_default_context(cafile=str(base.client.STATE / 'ca.crt'))
        with self.assertRaises((ssl.SSLError, OSError, EOFError)):
            socket_ = Socket(port, context)
            socket_.frame()

    def test_codec_is_strict(self):
        _, ws, _ = self.ready()
        ws.send_raw(agent_channel.encode(agent_channel.TEXT, b'{}'))  # nicht maskiert
        self.assertEqual(ws.message(), {'close': agent_channel.CLOSE_PROTOCOL})
        port = ws.tls.getpeername()[1]
        other = self.open(port)
        other.message()
        other.send_raw(bytes([0x01, 0x80]) + os.urandom(4))  # Fragment (FIN nicht gesetzt)
        self.assertEqual(other.message(), {'close': agent_channel.CLOSE_PROTOCOL})

    def test_unknown_message_and_oversized_frame_close_the_channel(self):
        port, ws, _ = self.ready()
        ws.send({'t': 'sonst'})
        self.assertEqual(ws.message(), {'close': agent_channel.CLOSE_PROTOCOL})
        big = self.open(port)
        big.message()
        big.send_raw(bytes([0x81, 0x80 | 126]) + struct.pack('>H', 60000) + os.urandom(4))
        self.assertEqual(big.message(), {'close': agent_channel.CLOSE_TOO_BIG})

    def test_beat_flood_is_cut_off(self):
        _, ws, _ = self.ready()
        closed = None
        for _ in range(agent_channel.BEAT_BURST + 5):
            ws.send({'t': 'beat', 'body': BODY})
        for _ in range(agent_channel.BEAT_BURST + 6):
            message = ws.message()
            if 'close' in message:
                closed = message['close']
                break
        self.assertEqual(closed, agent_channel.CLOSE_RATE)

    def test_a_job_is_not_lost_when_the_connection_was_already_closed(self):
        port, ws, _ = self.ready()
        ws.send({'t': 'beat', 'body': BODY})
        ws.message()
        ws.close()
        time.sleep(0.3)
        job = self.queue()
        agent_server.notify([1])
        time.sleep(0.5)
        self.assertEqual(self.job(job)['status'], 'pending', 'ohne Kanal bleibt der Auftrag liegen')
        again = self.open(port)
        again.message()
        again.send({'t': 'beat', 'body': BODY})
        self.assertEqual([c['id'] for c in again.message()['body']['commands']], [job])

    def test_http_heartbeat_still_works_and_old_long_poll_is_superseded_by_the_channel(self):
        port, ws, _ = self.ready()
        ws.send({'t': 'beat', 'body': BODY})
        ws.message()
        self.assertEqual(base.client.beat()['commands'], [])  # alter Weg gegen denselben Server
        job = self.queue()
        agent_server.notify([1])
        self.assertEqual(ws.message(), {'close': agent_channel.CLOSE_SUPERSEDED}, 'zwei Verbindungen derselben Identität: der Kanal weicht')
        self.assertEqual(self.job(job)['status'], 'pending')

    def use_channel(self):
        from unittest.mock import patch
        patcher = patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop('SCHULLINUX_NO_CHANNEL', None)
        base.client.CHANNEL, base.client.CHANNEL_RETRY = None, 0.0

    def test_client_uses_the_channel_gets_pushed_jobs_and_acknowledges_them(self):
        port = self.start_server()
        self.install_client(port)
        self.use_channel()
        from unittest.mock import patch
        patcher = patch.object(base.client, 'capabilities', lambda: CAPS)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.assertEqual(base.client.beat()['commands'], [])
        self.assertIsNotNone(base.client.CHANNEL, 'der Agent hat den persistenten Kanal geöffnet')
        job = self.queue()
        agent_server.notify([1])
        self.assertTrue(base.client.CHANNEL.wait(5), 'Push ohne Abfrage')
        answer = base.client.beat()  # holt die vorgemerkte Zustellung, keine neue Meldung
        self.assertEqual([c['id'] for c in answer['commands']], [job])
        for _ in range(50):
            if self.job(job)['ack_at']:
                break
            time.sleep(0.05)
        self.assertTrue(self.job(job)['ack_at'], 'Empfangsbestätigung vor der Ausführung')
        self.assertEqual(base.client.beat({'id': job, 'ok': True})['commands'], [])
        self.assertEqual(self.job(job)['status'], 'success')

    def test_client_falls_back_to_the_long_poll_when_the_server_has_no_channel(self):
        server = agent_server.make_server({'bind': '127.0.0.1', 'port': 0, 'server_names': ['127.0.0.1', 'localhost'], 'engine': 'threads'}, app.DATA, app.con)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.install_client(server.server_address[1])
        self.use_channel()
        self.assertEqual(base.client.beat()['commands'], [])
        self.assertIsNone(base.client.CHANNEL)
        self.assertGreater(base.client.CHANNEL_RETRY, time.monotonic(), 'nächster Versuch erst nach einigen Minuten')

    def test_client_reports_revocation_over_the_channel(self):
        port = self.start_server()
        self.install_client(port)
        self.use_channel()
        base.client.beat()
        self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin)
        with self.assertRaisesRegex(ValueError, 'nicht .*zugelassen'):
            base.client.CHANNEL.wait(5)
        base.client.close_channel()
        with self.assertRaisesRegex(ValueError, 'nicht .*zugelassen'):
            base.client.beat()

    def test_handled_jobs_are_remembered_across_an_agent_restart(self):
        self.install_client(1)
        job = 'a' * 32
        self.assertTrue(base.client.remember(job))
        base.client.SEEN.clear()
        base.client.load_seen()
        self.assertFalse(base.client.remember(job), 'zweite Zustellung nach Neustart wird ignoriert')

    def test_a_revoked_certificate_closes_a_channel_that_never_sent_a_beat(self):
        port, ws, _ = self.ready()
        ws.send_raw(agent_channel.encode(agent_channel.PING, b'x', os.urandom(4)))
        self.assertEqual(ws.frame()[0], agent_channel.PONG)
        self.call('/api/agents/revoke', 'POST', {'device_id': 1}, self.admin)
        self.assertEqual(ws.message(), {'close': agent_channel.CLOSE_REVOKED})

    def test_silent_client_is_probed_before_delivery_and_dropped_when_it_does_not_answer(self):
        from unittest.mock import patch
        with patch.object(agent_channel, 'PROBE_AFTER', 0), patch.object(agent_channel, 'PROBE_WAIT', 0.5):
            port, ws, _ = self.ready()
            agent_server.notify()
            self.assertEqual(ws.frame(3)[0], agent_channel.PING, 'der Server prüft die Verbindung vor der Zustellung')
            with self.assertRaises((EOFError, OSError)):
                ws.frame(4)  # keine Antwort: Kanal verworfen, kein Auftrag an eine tote Verbindung

    def test_probe_answered_keeps_the_channel(self):
        from unittest.mock import patch
        with patch.object(agent_channel, 'PROBE_AFTER', 0), patch.object(agent_channel, 'PROBE_WAIT', 2):
            port, ws, _ = self.ready()
            agent_server.notify()
            opcode, payload = ws.frame(3)
            self.assertEqual(opcode, agent_channel.PING)
            ws.send_raw(agent_channel.encode(agent_channel.PONG, payload, os.urandom(4)))
            ws.send_raw(agent_channel.encode(agent_channel.PING, b'k', os.urandom(4)))
            self.assertEqual(ws.frame(3)[0], agent_channel.PONG, 'Kanal bleibt offen')

    def test_idle_counts_from_the_last_beat_not_from_pings_or_wakeups(self):
        from unittest.mock import patch
        with patch.object(agent_channel, 'IDLE', 1.5):
            port, ws, _ = self.ready()
            started = time.monotonic()
            closed = None
            while time.monotonic() - started < 6:
                try:
                    ws.send_raw(agent_channel.encode(agent_channel.PING, b'', os.urandom(4)))
                except OSError:
                    break
                agent_server.notify()
                try:
                    message = ws.frame(0.3)
                except (socket.timeout, TimeoutError):
                    continue
                except (EOFError, OSError):
                    break
                if message[0] == agent_channel.CLOSE:
                    closed = time.monotonic() - started
                    break
            self.assertIsNotNone(closed, 'Pings und Weckrufe halten einen Kanal ohne Meldungen nicht offen')
            self.assertLess(closed, 4)

    def test_any_message_flood_is_cut_off_with_bounded_memory(self):
        _, ws, _ = self.ready()
        closed = None
        for _ in range(agent_channel.FRAME_BURST + 20):
            try:
                ws.send({'t': 'ack', 'ids': ['x' * 64] * 8})
            except OSError:
                break
        for _ in range(agent_channel.FRAME_BURST + 25):
            try:
                message = ws.message(3)
            except (EOFError, OSError):
                break
            if 'close' in message:
                closed = message['close']
                break
        self.assertEqual(closed, agent_channel.CLOSE_RATE)

    def test_unmask_matches_the_byte_loop_for_every_length(self):
        key = b'\x01\x02\x03\xff'
        for size in (0, 1, 3, 4, 5, 125, 126, 1000):
            data = os.urandom(size)
            self.assertEqual(agent_channel.unmask(data, key), bytes(b ^ key[i % 4] for i, b in enumerate(data)))

    def test_a_job_is_not_delivered_to_a_channel_that_is_being_replaced(self):
        port, first, _ = self.ready()
        first.send({'t': 'beat', 'body': BODY})
        first.message()
        channel = self.server.channels.by_device[1]
        self.assertTrue(channel.alive())
        channel.kick(agent_channel.CLOSE_SUPERSEDED)
        self.assertFalse(channel.alive(), 'abgelöst: nichts mehr zustellen')

    def test_a_client_that_stops_reading_is_dropped_after_the_send_timeout(self):
        import asyncio
        from unittest.mock import patch

        class Stuck:
            transport = type('T', (), {'abort': lambda self: None})()

            def write(self, data):
                pass

            async def drain(self):
                await asyncio.sleep(10)
        channel = agent_channel.Channel(None, None, Stuck(), 'fp', '127.0.0.1', 1)
        with patch.object(agent_channel, 'SEND_TIMEOUT', 0.2):
            with self.assertRaises(ConnectionError):
                asyncio.run(channel.send({'t': 'x'}))
        self.assertTrue(channel.gone)

    def test_channel_failures_fall_back_to_the_long_poll_after_three_attempts(self):
        from unittest.mock import patch
        port = self.start_server()
        self.install_client(port)
        self.use_channel()
        base.client.CHANNEL_FAILS = 0
        with patch.object(base.client.Channel, 'connect', side_effect=OSError('abgelehnt')):
            for _ in range(2):
                with self.assertRaises(OSError):
                    base.client.beat()
            self.assertEqual(base.client.beat()['commands'], [], 'dritter Fehlschlag: Langabfrage')
        self.assertGreater(base.client.CHANNEL_RETRY, time.monotonic())

    def test_a_pushed_job_survives_a_reconnect_and_events_are_never_skipped(self):
        agent = base.client
        agent.INBOX.clear()
        agent.INBOX.append({'commands': [{'id': 'a' * 32, 'action': 'message'}], 'live': []})
        merged = agent.merge({'commands': [], 'live': ['s1'], 'interval': 30})
        self.assertEqual((merged['commands'][0]['id'], merged['live']), ('a' * 32, ['s1']), 'Auftrag aus der Zustellung, Rest aus der jüngsten Antwort')
        self.assertEqual(len(agent.INBOX), 0)
        agent.INBOX.append({'commands': [{'id': 'b' * 32}]})
        merged = agent.merge({'commands': [{'id': 'c' * 32}]})
        self.assertEqual(merged['commands'][0]['id'], 'b' * 32, 'zuerst der ältere')
        self.assertEqual(agent.INBOX[0]['commands'][0]['id'], 'c' * 32, 'der zweite bleibt für den nächsten Umlauf')
        agent.INBOX.clear()
        agent.close_channel()
        agent.INBOX.append({'commands': [{'id': 'd' * 32}]})
        agent.close_channel()
        self.assertEqual(len(agent.INBOX), 1, 'ein Verbindungsfehler verwirft keinen zugestellten Auftrag')
        agent.INBOX.clear()
        for number in range(6):  # mehr als vier Pushes hintereinander: keiner geht verloren, jeder läuft genau einmal (Nachprüfung N1)
            agent.INBOX.append({'commands': [{'id': str(number) * 32}]})
        agent.INBOX.append({'commands': [{'id': '0' * 32}]})  # erneut zugestellter Auftrag (offenes Live-Angebot) wird entdoppelt
        ran = []
        answer = {'commands': [], 'live': []}
        for _ in range(8):
            answer = agent.merge({'commands': [], 'live': []})
            ran.extend(c['id'] for c in answer['commands'])
        self.assertEqual(ran, [str(n) * 32 for n in range(6)])
        agent.INBOX.clear()


class CodecTest(unittest.TestCase):
    def test_accept_key_matches_rfc_6455_example(self):
        self.assertEqual(agent_channel.accept_key('dGhlIHNhbXBsZSBub25jZQ=='), 's3pPLMBiTxaQ9kYGzzhZRbK+xOo=')

    def test_encode_lengths_and_masking(self):
        self.assertEqual(agent_channel.encode(agent_channel.TEXT, b'hi'), b'\x81\x02hi')
        self.assertEqual(agent_channel.encode(agent_channel.TEXT, b'x' * 200)[:4], b'\x81\x7e\x00\xc8')
        masked = agent_channel.encode(agent_channel.TEXT, b'abc', b'\x01\x02\x03\x04')
        self.assertEqual(masked[1], 0x83)
        self.assertEqual(masked[6:], bytes(b ^ k for b, k in zip(b'abc', b'\x01\x02\x03\x04')))

    def test_valid_upgrade_needs_every_header(self):
        good = {'upgrade': 'websocket', 'connection': 'keep-alive, Upgrade', 'sec-websocket-version': '13',
                'sec-websocket-key': base64.b64encode(b'0123456789abcdef').decode()}
        self.assertTrue(agent_channel.valid_upgrade(good))
        for key in good:
            self.assertFalse(agent_channel.valid_upgrade({k: v for k, v in good.items() if k != key}))
        self.assertFalse(agent_channel.valid_upgrade({**good, 'sec-websocket-key': 'kurz'}))


if __name__ == '__main__':
    unittest.main()
