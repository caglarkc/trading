"""Drive pruning requires a matching independent download verification."""
import gzip
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


core = load('history_test_core', 'collect-price-history.py')
packing = load('history_test_packing', 'history-drive-batches.py')


class BatchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.archive = core.Archive(self.root, '2023-10-25', '2026-10-23')
        self.job = self.archive.db.execute('SELECT * FROM jobs LIMIT 1').fetchone()
        self.body = b'{"public":"source data","price":"123.456789"}'
        self.archive.save(self.job, 'https://example.com/catalog', 200, self.body)
        self.archive.db.commit()
        self.raw = self.root / self.archive.db.execute('SELECT path FROM responses').fetchone()[0]
        self.batches = packing.Batches(self.root)

    def tearDown(self):
        self.batches.close()
        self.archive.db.close()
        self.archive.lock.close()
        self.temp.cleanup()

    def receipt(self, batch):
        return {'verification': 'download_sha256', 'verified_sha256': batch['sha256'],
                'verified_bytes': batch['bytes'], 'drive_file_id': 'remote-file',
                'parent_folder_id': 'expected-folder', 'verified_at': '2026-10-25T15:00:00Z'}

    def test_bundle_preserves_source_and_provenance(self):
        batch = self.batches.prepare(force=True)
        with tarfile.open(self.root / 'outbox' / batch['name']) as archive:
            index = json.load(archive.extractfile('bundle-manifest.json'))
            self.assertEqual(len(index['responses']), 1)
            packed = archive.extractfile(index['blobs'][0]['path']).read()
            self.assertEqual(gzip.decompress(packed), self.body)
        self.assertTrue(self.raw.exists())

    def test_wrong_checksum_or_folder_cannot_delete_local_data(self):
        batch = self.batches.prepare(force=True)
        receipt = self.receipt(batch)
        receipt['verified_sha256'] = 'WRONG'
        with self.assertRaises(ValueError):
            self.batches.verify(batch['id'], receipt, 'expected-folder')
        receipt = self.receipt(batch)
        with self.assertRaises(ValueError):
            self.batches.verify(batch['id'], receipt, 'different-folder')
        self.assertTrue(self.raw.exists())
        self.assertTrue((self.root / 'outbox' / batch['name']).exists())

    def test_verified_upload_is_pruned_and_not_downloaded_twice(self):
        batch = self.batches.prepare(force=True)
        self.batches.verify(batch['id'], self.receipt(batch), 'expected-folder')
        self.assertFalse(self.raw.exists())
        self.assertFalse((self.root / 'outbox' / batch['name']).exists())
        self.assertEqual(self.batches.db.execute('SELECT count(*) FROM cloud_blobs').fetchone()[0], 1)
        self.archive.save(self.job, 'https://example.com/catalog', 200, self.body)
        self.archive.db.commit()
        self.assertFalse(self.raw.exists())

    def test_changed_source_is_preserved_after_remote_verification(self):
        batch = self.batches.prepare(force=True)
        self.raw.write_bytes(b'changed local content')
        with self.assertRaises(ValueError):
            self.batches.verify(batch['id'], self.receipt(batch), 'expected-folder')
        self.assertTrue(self.raw.exists())
        self.assertEqual(self.batches.db.execute('SELECT state FROM drive_batches').fetchone()[0], 'verified')

    def test_small_local_budget_preserves_originals(self):
        self.assertIsNone(self.batches.prepare(force=True, limit=1))
        self.assertTrue(self.raw.exists())

    def test_unverified_prune_is_refused(self):
        batch = self.batches.prepare(force=True)
        with self.assertRaises(ValueError):
            self.batches.prune(batch['id'])
        self.assertTrue(self.raw.exists())


if __name__ == '__main__':
    unittest.main()
