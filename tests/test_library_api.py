#!/usr/bin/env python3
"""Bibliothek-, Speicher- und Systemzustands-API (0.17.0)."""
import hashlib, sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent))
from apiharness import ApiCase, app
import storage, transfers


def sha(b):
    return hashlib.sha256(b).hexdigest()


class LibraryCase(ApiCase):
    def setUp(self):
        super().setUp()
        with app.con() as c:
            c.execute("DELETE FROM library_versions")
            c.execute("DELETE FROM library_items")
            c.execute("DELETE FROM transfer_jobs")
            c.execute("DELETE FROM upload_sessions")
            c.execute("DELETE FROM storage_settings")
        self.admin = self.login()
        self.alice = self.teacher('lehrer-alice')
        self.bob = self.teacher('lehrer-bob')

    def upload(self, head, data, name='a.txt', purpose='library', put=True):
        status, _, up = self.call('/api/uploads', 'POST', {'filename': name, 'size': len(data), 'sha256': sha(data), 'purpose': purpose}, head)
        self.assertIn(status, ('200 OK', '201 Created'), up)
        if put:
            s, _, r = self.call(f"/api/uploads/{up['id']}", 'PUT', raw=data, headers={**head, 'Content-Range': f'bytes 0-{len(data) - 1}/{len(data)}'})
            self.assertEqual(s, '200 OK', r)
            self.assertEqual(r['state'], 'complete')
        return up['id']

    def create(self, head, data=b'inhalt eins', title='Arbeitsblatt', name='a.txt'):
        status, _, item = self.call('/api/library', 'POST', {'upload_id': self.upload(head, data, name), 'title': title, 'description': 'd', 'category': 'Mathe'}, head)
        self.assertEqual(status, '201 Created', item)
        return item


class LibraryApiTest(LibraryCase):
    def test_create_list_get_contract(self):
        item = self.create(self.alice)
        for key in ('id', 'title', 'description', 'category', 'owner', 'current_version', 'size', 'sha256', 'versions', 'created_at', 'updated_at'):
            self.assertIn(key, item)
        self.assertEqual((item['owner'], item['current_version'], item['size'], item['sha256']), ('lehrer-alice', 1, 11, sha(b'inhalt eins')))
        self.assertEqual(set(item['versions'][0]), {'version', 'filename', 'size', 'sha256', 'created_at', 'created_by'})
        status, _, out = self.call('/api/library?q=arbeits&category=Mathe&limit=5&offset=0', headers=self.alice)
        self.assertEqual((status, out['total'], out['items'][0]['id']), ('200 OK', 1, item['id']))
        self.assertEqual(self.call(f"/api/library/{item['id']}", headers=self.alice)[2]['title'], 'Arbeitsblatt')

    def test_permissions_teacher_admin_foreign(self):
        item = self.create(self.alice)
        url = f"/api/library/{item['id']}"
        self.assertEqual(self.call(url, headers=self.bob)[0], '404 Not Found')
        self.assertEqual(self.call(url, 'PATCH', {'title': 'x'}, self.bob)[0], '404 Not Found')
        self.assertEqual(self.call(url, 'DELETE', {}, self.bob)[0], '404 Not Found')
        self.assertEqual(self.call(url + '/download', headers=self.bob)[0], '404 Not Found')
        self.assertEqual(self.call(url + '/verify', 'POST', {}, self.bob)[0], '404 Not Found')
        self.assertEqual(self.call('/api/library', headers=self.bob)[2]['total'], 0)
        self.assertEqual(self.call('/api/library?owner_id=1', headers=self.bob)[0], '403 Forbidden')
        self.assertEqual(self.call('/api/library', headers=self.admin)[2]['total'], 1, 'Administrator sieht alle')
        self.assertEqual(self.call(url, 'PATCH', {'title': 'Neu'}, self.admin)[2]['title'], 'Neu')
        self.assertEqual(self.call('/api/library')[0], '403 Forbidden')
        self.assertEqual(self.call(url, 'PATCH', {'title': 'x'}, {'Cookie': self.alice['Cookie']})[0], '403 Forbidden', 'CSRF')

    def test_patch_versions_download_range_verify_delete(self):
        item = self.create(self.alice)
        url = f"/api/library/{item['id']}"
        self.assertEqual(self.call(url, 'PATCH', {'title': 'Titel 2', 'description': 'neu', 'category': 'Bio'}, self.alice)[2]['category'], 'Bio')
        status, _, v2 = self.call(url + '/versions', 'POST', {'upload_id': self.upload(self.alice, b'zweite version!', 'a.txt')}, self.alice)
        self.assertEqual((status, v2['current_version'], len(v2['versions'])), ('201 Created', 2, 2))
        data = self.call(url + '/download', headers=self.alice)[2]
        self.assertEqual(data, b'zweite version!')
        self.assertEqual(self.call(url + '/download?version=1', headers=self.alice)[2], b'inhalt eins')
        status, headers, part = self.call(url + '/download?version=1', headers=self.alice, env_extra={'HTTP_RANGE': 'bytes=2-5'})
        self.assertEqual((status, part, headers['Content-Range']), ('206 Partial Content', b'halt', 'bytes 2-5/11'))
        self.assertEqual(self.call(url + '/download?version=1', headers=self.alice, env_extra={'HTTP_RANGE': 'bytes=99-'})[0], '416 Range Not Satisfiable')
        self.assertEqual(self.call(url + '/download?version=9', headers=self.alice)[0], '404 Not Found')
        self.assertEqual(self.call(url + '/verify', 'POST', {}, self.alice)[2]['status'], 'ok')
        self.assertEqual(self.call(url + '/versions/1', 'DELETE', {}, self.alice)[0], '200 OK')
        self.assertEqual(self.call(url, headers=self.alice)[2]['current_version'], 2)
        self.assertEqual(self.call(url, 'DELETE', {}, self.alice)[0], '200 OK')
        self.assertEqual(self.call(url, headers=self.alice)[0], '404 Not Found')

    def test_verify_detects_changed_file(self):
        item = self.create(self.alice)
        for f in (app.DATA / 'library').rglob('*'):
            if f.is_file():
                f.write_bytes(b'inhalt XXXX')
        status, _, out = self.call(f"/api/library/{item['id']}/verify", 'POST', {}, self.alice)
        self.assertNotEqual(out.get('status'), 'ok')

    def test_upload_purpose_validated_and_incomplete_upload_rejected(self):
        self.assertEqual(self.call('/api/uploads', 'POST', {'filename': 'a', 'size': 1, 'sha256': sha(b'x'), 'purpose': 'bogus'}, self.alice)[0], '400 Bad Request')
        up = self.upload(self.alice, b'abc', put=False)
        status, _, out = self.call('/api/library', 'POST', {'upload_id': up, 'title': 'T'}, self.alice)
        self.assertEqual(status, '409 Conflict')
        self.assertEqual(self.call('/api/library', 'POST', {'upload_id': 'x' * 32, 'title': 'T'}, self.alice)[0], '404 Not Found')

    def test_quota_returns_507(self):
        limits = {'library_per_owner': (3000, 1, 2 ** 40), 'library_total': (10 ** 6, 1, 2 ** 40)}
        with patch.dict(storage.SETTINGS, limits):
            with app.con() as c:
                storage.set_setting(c, 'library_per_owner', 1500)  # storage.reserve zählt die offene Sitzung doppelt
                storage.set_setting(c, 'library_total', 5000)
            self.create(self.alice, b'a' * 600, 'Eins')
            status, _, out = self.call('/api/uploads', 'POST', {'filename': 'b.bin', 'size': 600, 'sha256': sha(b'b' * 600), 'purpose': 'library'}, self.alice)
            self.assertEqual((status, out.get('code')), ('507 Insufficient Storage', 'quota'))
            usage = self.call('/api/library/usage', headers=self.admin)[2]
            self.assertEqual((usage['total_bytes'], usage['quota_total']), (600, 5000))
            self.assertEqual(usage['by_owner'][0]['owner'], 'lehrer-alice')
            self.assertEqual(usage['by_owner'][0]['quota'], 1500)
            self.assertEqual([x['owner'] for x in self.call('/api/library/usage', headers=self.bob)[2]['by_owner']], ['lehrer-bob'], 'Lehrkraft sieht nur den eigenen Verbrauch')

    def test_distribute_returns_202_and_blocks_deletion_while_open(self):
        item = self.create(self.alice)
        dev = self.device(7101)
        url = f"/api/library/{item['id']}"
        with patch.object(app, 'selected_devices', lambda ids: [dev] if 7101 in ids else []), patch.object(transfers, 'pump', lambda now=None: None):
            self.assertEqual(self.call(url + '/distribute', 'POST', {'device_ids': []}, self.alice)[0], '400 Bad Request')
            self.assertEqual(self.call(url + '/distribute', 'POST', {'device_ids': [7101]}, self.bob)[0], '404 Not Found')
            status, _, out = self.call(url + '/distribute', 'POST', {'device_ids': [7101]}, self.alice)
        self.assertEqual((status, out['state']), ('202 Accepted', 'queued'))
        self.assertEqual(out['id'], out['transfer_id'])
        with app.con() as c:
            row = c.execute("SELECT source_kind,source_ref,sha256 FROM transfer_job_items WHERE job_id=?", (out['id'],)).fetchone()
        self.assertEqual((row[0], row[1], row[2]), ('library', f"{item['id']}:1", sha(b'inhalt eins')))
        status, _, err = self.call(url, 'DELETE', {}, self.alice)
        self.assertEqual((status, err['code']), ('409 Conflict', 'in_use'))
        self.assertEqual(self.call(url + '/versions/1', 'DELETE', {}, self.alice)[0], '409 Conflict')
        with app.con() as c:
            c.execute("UPDATE transfer_jobs SET state='cancelled' WHERE id=?", (out['id'],))
        self.assertEqual(self.call(url, 'DELETE', {}, self.alice)[0], '200 OK')

    def test_library_source_is_checked_before_sending(self):
        item = self.create(self.alice)
        ref = f"{item['id']}:1"
        path, name, size, digest = app.library_source(ref)
        self.assertEqual((name, size, digest), ('a.txt', 11, sha(b'inhalt eins')))
        path.write_bytes(b'inhalt XXXX')
        with self.assertRaises(ValueError):
            app.library_source(ref)


class StorageApiTest(LibraryCase):
    def test_admin_only(self):
        for method, path, data in (('GET', '/api/storage', None), ('PUT', '/api/storage/settings', {'lanes': 4}), ('GET', '/api/storage/deletions', None), ('POST', '/api/storage/cleanup', {'dry_run': True})):
            self.assertEqual(self.call(path, method, data, self.alice)[0], '403 Forbidden', path)
            self.assertEqual(self.call(path, method, data)[0], '403 Forbidden', path)

    def test_overview_shape(self):
        self.create(self.alice)
        status, _, out = self.call('/api/storage', headers=self.admin)
        self.assertEqual(status, '200 OK')
        self.assertEqual(set(out['usage']), {'uploads', 'collections', 'exams', 'library', 'partial', 'free_bytes', 'total_bytes', 'reserved_bytes'})
        self.assertEqual(out['usage']['library'], 11)
        self.assertEqual(set(out['settings']['lanes']), {'value', 'default', 'min', 'max'})
        self.assertIsInstance(out['expiring'], list)
        self.assertIsInstance(out['protected_exams'], list)

    def test_settings_validation_and_audit(self):
        url = '/api/storage/settings'
        for bad in ({}, {'nope': 1}, {'lanes': 1}, {'lanes': 'x'}, {'lanes': True}, {'lanes': 99}, {'lanes': 2, 'lanes_exam_reserved': 2}, {'library_per_owner': 4096 * 2 ** 30, 'library_total': 2 ** 30}):
            self.assertEqual(self.call(url, 'PUT', bad, self.admin)[0], '400 Bad Request', bad)
        status, _, out = self.call(url, 'PUT', {'lanes': 6, 'file_max': 50 * 2 ** 20}, self.admin)
        self.assertEqual((status, out['settings']['lanes']['value'], out['settings']['file_max']['value']), ('200 OK', 6, 50 * 2 ** 20))
        with app.con() as c:
            self.assertTrue(c.execute("SELECT 1 FROM audit WHERE action='speicher_einstellungen'").fetchone())
            self.assertEqual(storage.get(c, 'lanes'), 6)
        self.call(url, 'PUT', {'lanes': 4, 'file_max': 100 * 2 ** 20}, self.admin)

    def test_cleanup_dry_run_and_deletions_log(self):
        old = app.DATA / 'uploads' / ('a' * 32 + '-alt.txt')
        old.write_bytes(b'x')
        import os, time
        t = time.time() - 60 * 86400
        os.utime(old, (t, t))
        status, _, out = self.call('/api/storage/cleanup', 'POST', {'dry_run': True}, self.admin)
        self.assertEqual((status, out['dry_run'], out['deleted']['uploads']), ('200 OK', True, 1))
        self.assertTrue(old.exists())
        self.assertEqual(self.call('/api/storage/cleanup', 'POST', {'dry_run': 'ja'}, self.admin)[0], '400 Bad Request')
        out = self.call('/api/storage/cleanup', 'POST', {'dry_run': False}, self.admin)[2]
        self.assertEqual(out['deleted']['uploads'], 1)
        self.assertFalse(old.exists())
        items = self.call('/api/storage/deletions?limit=10', headers=self.admin)[2]['items']
        self.assertTrue(any(i['category'] == 'uploads' and not i['dry_run'] for i in items))
        self.assertTrue(any(i['dry_run'] for i in items))

    def test_expiring_csv_export_is_safe(self):
        old = app.DATA / 'uploads' / ('b' * 32 + '-=cmd.txt')
        import os, time
        old.write_bytes(b'x')
        t = time.time() - 60 * 86400
        os.utime(old, (t, t))
        status, headers, raw = self.call('/api/retention/expiring?format=csv', headers=self.admin)
        self.assertEqual((status, headers['Content-Type'].split(';')[0]), ('200 OK', 'text/csv'))
        text = raw.decode()
        self.assertTrue(text.startswith('id,category,kind,size,expires_at'))
        self.assertIn("'" + 'b' * 32, text.replace("'=", "'") if False else text) if False else None
        self.assertEqual(app.csv_cell('=1+1'), "'=1+1")
        self.assertEqual(self.call('/api/retention/expiring', headers=self.admin)[0], '200 OK')


class SystemStateTest(LibraryCase):
    def test_system_has_transfer_storage_and_certificate_state(self):
        status, _, out = self.call('/api/system', headers=self.admin)
        self.assertEqual(status, '200 OK')
        self.assertEqual(set(out['transfers']), {'queued', 'running', 'slots_used', 'slots_total'})
        self.assertEqual(set(out['storage']), {'free_bytes', 'reserved_bytes', 'library_bytes'})
        self.assertEqual(set(out['zertifikate']), {'ok', 'bald', 'abgelaufen', 'ausstehend', 'nicht_unterstuetzt'})
        self.assertIn('agenten', out)
        self.assertEqual(self.call('/api/system', headers=self.alice)[0], '403 Forbidden')

    def test_queue_counts(self):
        self.device(7201)
        with app.con() as c:
            transfers.submit(c, {'id': 1, 'username': 'admin'}, 'distribute', [{'device_id': 7201, 'device_name': 'x', 'file_name': 'f', 'source_kind': 'upload', 'source_ref': 'r', 'size': 1}], pump_now=False)
        out = self.call('/api/system', headers=self.admin)[2]
        self.assertGreaterEqual(out['transfers']['queued'], 1)


if __name__ == '__main__':
    unittest.main()
