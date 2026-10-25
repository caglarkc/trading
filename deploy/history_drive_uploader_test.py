"""Independent full-object readback must match before any pruning is permitted."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('uploader_test', Path(__file__).with_name('history-drive-uploader.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Process:
    def __init__(self, data, code=0):
        self.stdout = io.BytesIO(data)
        self.code = code

    def wait(self):
        return self.code

    def poll(self):
        return self.code


class UploadTest(unittest.TestCase):
    def setUp(self):
        self.data = b'archive contents'
        self.config = {'rclone_config': '/private/config', 'rclone_remote': 'history:archive', 'folder_id': 'folder'}

    def check(self, data, code=0, size=None):
        metadata = json.dumps({'ID': 'verified-file', 'Size': len(self.data) if size is None else size}).encode()
        with patch.object(module, 'run_checked', side_effect=[b'', metadata]), patch.object(module.subprocess, 'Popen', return_value=Process(data, code)):
            return module.upload_and_verify(Path('/bundle.tar'), hashlib.sha256(self.data).hexdigest(),
                                            len(self.data), self.config, Path('/project'))

    def test_full_readback_produces_bound_receipt(self):
        receipt = self.check(self.data)
        self.assertEqual(receipt['verified_bytes'], len(self.data))
        self.assertEqual(receipt['parent_folder_id'], 'folder')
        self.assertEqual(receipt['drive_file_id'], 'verified-file')

    def test_same_size_corruption_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.check(b'x' * len(self.data))

    def test_truncated_or_failed_readback_is_rejected(self):
        for data, code in ((self.data[:3], 0), (self.data, 1)):
            with self.assertRaises(ValueError):
                self.check(data, code)

    def test_wrong_remote_size_is_rejected_before_readback(self):
        with self.assertRaisesRegex(ValueError, 'metadata'):
            self.check(self.data, size=123)


if __name__ == '__main__':
    unittest.main()
