"""Checkpoint, archive fidelity, credential redaction and quota regressions."""
import datetime as dt
import gzip
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('collector', Path(__file__).with_name('collect-price-history.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.archive = module.Archive(self.temp.name, '2023-10-25', '2026-10-23')
        self.archive.db.execute("UPDATE jobs SET state='done'")
        self.archive.enqueue('twelve_minute', 'QQQ', {'end': '2026-10-23 23:59:59'})
        self.archive.db.commit()
        self.job = self.archive.db.execute("SELECT * FROM jobs WHERE provider='twelve_minute'").fetchone()

    def tearDown(self):
        self.archive.db.close()
        self.archive.lock.close()
        self.temp.cleanup()

    def response(self, count=5000):
        # Distinct timestamps ensure pagination skips exactly one second after the oldest.
        end = dt.datetime(2026, 10, 23, 20)
        return json.dumps({'status': 'ok', 'meta': {'symbol': 'QQQ', 'interval': '1min',
                           'exchange_timezone': 'America/New_York', 'currency': 'USD', 'mic_code': 'XNMS'},
                           'values': [{'datetime': (end - dt.timedelta(minutes=i)).isoformat(sep=' '),
                                       'open': '100.12345678', 'high': '101', 'low': '99',
                                       'close': '100', 'volume': '12'} for i in range(count)]}).encode()

    def test_archive_before_cursor_and_secret_redaction(self):
        body = self.response()
        with patch.dict(module.os.environ, {'TWELVE_DATA_API_KEY': 'TEST_SECRET'}), patch.object(self.archive, 'fetch', return_value=(200, body)):
            self.archive.process(self.job)
        saved = self.archive.db.execute('SELECT * FROM responses').fetchone()
        self.assertNotIn('TEST_SECRET', saved['request'])
        self.assertEqual(gzip.decompress((Path(self.temp.name) / saved['path']).read_bytes()), body)
        job = self.archive.db.execute('SELECT * FROM jobs WHERE id=?', (self.job['id'],)).fetchone()
        self.assertEqual(job['state'], 'pending')
        self.assertLess(json.loads(job['payload'])['end'], saved['first_time'])

    def test_write_failure_does_not_advance_checkpoint(self):
        before = self.job['payload']
        with patch.dict(module.os.environ, {'TWELVE_DATA_API_KEY': 'TEST_SECRET'}), patch.object(self.archive, 'fetch', return_value=(200, self.response())), patch.object(self.archive, 'save', side_effect=OSError('disk failure')):
            self.archive.step()
        job = self.archive.db.execute('SELECT * FROM jobs WHERE id=?', (self.job['id'],)).fetchone()
        self.assertEqual(job['payload'], before)
        self.assertEqual(job['failures'], 1)
        self.assertEqual(self.archive.db.execute('SELECT count(*) FROM responses').fetchone()[0], 0)

    def test_quota_survives_restart(self):
        now = time.time()
        self.archive.db.executemany('INSERT INTO requests VALUES(?,?)', [('twelve_minute', now)] * 750)
        self.archive.db.commit()
        self.archive.db.close()
        self.archive.lock.close()
        self.archive = module.Archive(self.temp.name, '2023-10-25', '2026-10-23')
        with patch.dict(module.os.environ, {'TWELVE_DATA_API_KEY': 'TEST_SECRET'}):
            self.assertGreater(self.archive.ready_at('twelve_minute', now), now + 60)

    def test_reject_wrong_instrument_without_archiving(self):
        data = json.loads(self.response(2))
        data['meta']['symbol'] = 'WRONG'
        with patch.dict(module.os.environ, {'TWELVE_DATA_API_KEY': 'TEST_SECRET'}), patch.object(self.archive, 'fetch', return_value=(200, json.dumps(data).encode())):
            self.archive.step()
        self.assertEqual(self.archive.db.execute('SELECT count(*) FROM responses').fetchone()[0], 0)

    def test_catalog_restart_does_not_duplicate_jobs(self):
        catalog = b'Symbol|Security Name|Test Issue\nQQQ|ETF|N\nFAKE|Test|Y\n'
        self.archive.seed('nasdaq', catalog)
        self.archive.seed('nasdaq', catalog)
        self.assertEqual(self.archive.db.execute("SELECT count(*) FROM jobs WHERE symbol='QQQ'").fetchone()[0], 3)
        self.assertEqual(self.archive.db.execute("SELECT count(*) FROM jobs WHERE symbol='FAKE'").fetchone()[0], 0)

    def alpaca_job(self, payload=None):
        self.archive.enqueue('alpaca_minute', 'QQQ', payload or {})
        self.archive.db.commit()
        return self.archive.db.execute("SELECT * FROM jobs WHERE provider='alpaca_minute'").fetchone()

    def test_alpaca_partial_page_keeps_opaque_cursor(self):
        job = self.alpaca_job()
        body = json.dumps({'bars': {'QQQ': [{'t': '2023-10-25T13:30:00Z',
                           'o': 100, 'h': 101, 'l': 99, 'c': 100, 'v': 20}]},
                           'next_page_token': 'OPAQUE_CURSOR'}).encode()
        with patch.object(self.archive, 'fetch', return_value=(200, body)) as fetch:
            self.archive.process(job)
        updated = self.archive.db.execute('SELECT * FROM jobs WHERE id=?', (job['id'],)).fetchone()
        self.assertEqual(updated['state'], 'pending')
        self.assertEqual(json.loads(updated['payload'])['page_token'], 'OPAQUE_CURSOR')
        self.assertIn('asof=-', fetch.call_args[0][1])
        # A short page is not the end: the cursor must be sent back unchanged.
        empty = json.dumps({'bars': {}, 'next_page_token': None}).encode()
        with patch.object(self.archive, 'fetch', return_value=(200, empty)) as fetch:
            self.archive.process(updated)
        self.assertIn('page_token=OPAQUE_CURSOR', fetch.call_args[0][1])
        self.assertEqual(self.archive.db.execute('SELECT state FROM jobs WHERE id=?', (job['id'],)).fetchone()[0], 'done')

    def test_alpaca_empty_initial_response_is_unavailable(self):
        job = self.alpaca_job()
        with patch.object(self.archive, 'fetch', return_value=(200, b'{"bars":{},"next_page_token":null}')):
            self.archive.process(job)
        self.assertEqual(self.archive.db.execute('SELECT state FROM jobs WHERE id=?', (job['id'],)).fetchone()[0], 'unavailable')

    def test_alpaca_repeated_token_does_not_advance(self):
        job = self.alpaca_job({'page_token': 'SAME'})
        with patch.object(self.archive, 'fetch', return_value=(200, b'{"bars":{},"next_page_token":"SAME"}')):
            with self.assertRaisesRegex(ValueError, 'Nonadvancing'):
                self.archive.process(job)
        self.assertEqual(self.archive.db.execute('SELECT count(*) FROM responses').fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
