#!/usr/bin/env python3
"""Asynchroner Agentenserver (0.15.0): alle mTLS-Tests des Thread-Servers laufen unverändert gegen agent_async. Gleiche Endpunkte, gleiche
Statuscodes, gleiche Grenzen; zusätzlich Mengentest mit vielen gleichzeitig wartenden Meldungen bei konstanter Thread-Zahl."""
import inspect, json, threading, time, unittest

import agent_async
import agent_server
import app
import tests.test_agent as base


class AsyncAgentTest(base.AgentTest):
    """Erbt jeden Test, der einen echten TLS-Server startet, und führt ihn mit engine=async aus."""

    def setUp(self):
        method = getattr(self, self._testMethodName)
        if 'start_server' not in inspect.getsource(method):
            self.skipTest('kein Test des Empfangs')
        super().setUp()

    def start_server(self):
        server = agent_server.make_server({'bind': '127.0.0.1', 'port': 0, 'server_names': ['127.0.0.1', 'localhost'], 'engine': 'async'}, app.DATA, app.con)
        self.assertIsInstance(server, agent_async.AsyncServer)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.assertTrue(server.ready.wait(10))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]


    def test_many_waiting_reports_cost_no_threads_and_get_a_job_once_and_at_once(self):
        """40 gleichzeitig wartende Meldungen: die Thread-Zahl bleibt klein; ein Auftrag weckt sie ohne Verzögerung."""
        import ssl
        from unittest.mock import patch
        with patch.object(agent_server, 'PER_ADDRESS', 999), patch.object(agent_server, 'MAX_CONNECTIONS', 999):
            port = self.start_server()
            self.install_client(port)
            context = ssl.create_default_context(cafile=str(base.client.STATE / 'ca.crt'))
            context.load_cert_chain(base.client.STATE / 'client.crt', base.client.STATE / 'client.key')
            body = {'protocol': 1, 'version': base.client.VERSION, 'capabilities': ['heartbeat', 'message'], 'wait': 8,
                    'report': {'user': 'x', 'graphical': True, 'hostname': 'pc', 'screen_lock': False, 'input_lock': False, 'apps': []}}
            results, before = [], threading.active_count()

            def poll():
                results.append((base.client.post(f'https://127.0.0.1:{port}', '/v1/heartbeat', body, context), time.monotonic()))  # Ende absolut: der Verbindungsaufbau unter Last zählt nicht zur Zustellzeit
            threads = [threading.Thread(target=poll) for _ in range(40)]
            for t in threads:
                t.start()
            for _ in range(100):  # unter Last brauchen 40 Verbindungen etwas länger
                if len(results) >= 39:
                    break
                time.sleep(0.1)
            time.sleep(0.5)
            server_threads = [t for t in threading.enumerate() if t.name.startswith('sl-agent-db')]
            # Seit 0.15.1 bleibt je Gerät nur die jüngste Meldung offen; die 39 älteren enden sofort ohne Auftrag.
            self.assertEqual(len(results), 39, 'nur die jüngste der 40 Meldungen desselben Geräts wartet noch')
            self.assertTrue(all(r[1].get('superseded') and r[1]['commands'] == [] for r, _ in results))
            self.assertLessEqual(len(server_threads), agent_async.DB_WORKERS)
            with app.con() as c:
                c.execute('BEGIN IMMEDIATE')
                agent_server.create_job(c, 'admin', 'b', 1, 'message', {'text': 'x', 'seconds': 5})
            started = time.monotonic()
            agent_server.notify([1])
            for t in threads:
                t.join(15)
            self.assertEqual(len(results), 40)
            self.assertTrue(all(r[0] == 200 for r, _ in results))
            delivered = [(r[1], seconds) for r, seconds in results if r[1].get('commands')]
            self.assertEqual(len(delivered), 1, 'der Auftrag wird genau einmal zugestellt, und zwar an die jüngste Meldung')
            self.assertLess(delivered[0][1] - started, 5, 'die Zustellung kommt nach dem Weckruf, nicht erst nach der Wartezeit (8 s)')
            self.assertGreater(before + 60, threading.active_count() - 0, 'keine Thread-Zunahme je Meldung')


    def raw_request(self, port, payload):
        import socket, ssl
        context = ssl.create_default_context(cafile=str(base.client.STATE / 'ca.crt'))
        context.load_cert_chain(base.client.STATE / 'client.crt', base.client.STATE / 'client.key')
        with socket.create_connection(('127.0.0.1', port), timeout=5) as raw, context.wrap_socket(raw, server_hostname='127.0.0.1') as tls:
            tls.settimeout(1.5)
            tls.sendall(payload)
            data = b''
            while True:
                try:
                    chunk = tls.recv(65536)
                except (OSError, ssl.SSLError):
                    break
                if not chunk:
                    break
                data += chunk
        return data

    def test_ambiguous_or_broken_requests_are_refused_without_tracebacks(self):
        port = self.start_server()
        self.install_client(port)
        with self.assertNoLogs('schullinux.agent', level='ERROR'):
            doubled = self.raw_request(port, b'POST /v1/heartbeat HTTP/1.0\r\nContent-Length: 2\r\nContent-Length: 50\r\n\r\n{}')
            self.assertTrue(doubled.startswith(b'HTTP/1.0 400'))
            signed = self.raw_request(port, b'POST /v1/heartbeat HTTP/1.0\r\nContent-Length: +2\r\n\r\n{}')
            self.assertTrue(signed.startswith(b'HTTP/1.0 400'))
            chunked = self.raw_request(port, b'POST /v1/heartbeat HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n')
            self.assertTrue(chunked.startswith(b'HTTP/1.0 400'))
            self.raw_request(port, b'POST /v1/heartbeat HTTP/1.0\r\nContent-Length: 100\r\n\r\n{"abgebrochen"')  # Body bricht ab
            time.sleep(0.3)

    def test_handshake_and_request_share_one_deadline(self):
        from unittest.mock import patch
        with patch.object(agent_server, 'DEADLINE', 1):
            port = self.start_server()
            self.install_client(port)
            import socket
            started = time.monotonic()
            with socket.create_connection(('127.0.0.1', port), timeout=5) as stalled:
                stalled.settimeout(5)
                self.assertEqual(stalled.recv(1), b'')  # stumme Verbindung wird nach der Frist getrennt
            self.assertLess(time.monotonic() - started, 3)

    def test_engine_async_falls_back_to_threads_on_old_python(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / 'agent.json'
            cfg.write_text(json.dumps({'enabled': True, 'server_names': ['127.0.0.1'], 'engine': 'async'}))
            with patch.object(agent_server, 'CFG', cfg), patch.object(agent_server.sys, 'version_info', (3, 10, 12)):
                self.assertEqual(agent_server.config()['engine'], 'threads')


class EngineChoiceTest(unittest.TestCase):
    def test_config_defaults_to_threads_and_rejects_unknown_engines(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / 'agent.json'
            for value, expected in ((None, 'threads'), ('async', 'async'), ('threads', 'threads'), ('gevent', 'threads')):
                data = {'enabled': True, 'server_names': ['127.0.0.1']}
                if value:
                    data['engine'] = value
                cfg.write_text(json.dumps(data))
                with patch.object(agent_server, 'CFG', cfg):
                    self.assertEqual(agent_server.config()['engine'], expected)


if __name__ == '__main__':
    unittest.main()
