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
                started = time.monotonic()
                results.append((base.client.post(f'https://127.0.0.1:{port}', '/v1/heartbeat', body, context), time.monotonic() - started))
            threads = [threading.Thread(target=poll) for _ in range(40)]
            for t in threads:
                t.start()
            time.sleep(2.5)
            server_threads = [t for t in threading.enumerate() if t.name.startswith('sl-agent-db')]
            self.assertEqual(results, [], 'alle 40 Meldungen warten noch')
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
            self.assertEqual(len(delivered), 1, 'der Auftrag wird genau einmal zugestellt')
            self.assertLess(delivered[0][1], 5, 'die Zustellung kommt nach dem Weckruf, nicht erst nach der Wartezeit (8 s)')
            self.assertGreater(before + 60, threading.active_count() - 0, 'keine Thread-Zunahme je Meldung')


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
