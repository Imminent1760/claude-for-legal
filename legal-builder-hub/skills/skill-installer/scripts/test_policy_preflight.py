import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml
from policy_preflight import MAX_BYTES, read_policy, validate

GOOD = b'mode: restrictive\nregistries: [https://github.com/example/skills]\npublishers: [example]\nconnectors: []\nlicenses: [MIT]\n'
SCRIPT = Path(__file__).with_name('policy_preflight.py')


class PolicyTests(unittest.TestCase):
    def test_valid(self):
        result = validate(GOOD)
        self.assertEqual(result['status'], 'VALID_POLICY_SHAPE')
        self.assertEqual(result['sha256'], hashlib.sha256(GOOD).hexdigest())
        self.assertEqual(result['size_bytes'], len(GOOD))
        self.assertFalse(result['adoption_authorized'])

    def test_explicit_permissive(self):
        self.assertEqual(validate(GOOD.replace(b'restrictive', b'permissive'))['policy']['mode'], 'permissive')

    def test_empty_lists(self):
        self.assertFalse(validate(b'mode: restrictive\nregistries: []\npublishers: []\nconnectors: []\nlicenses: []\n')['adoption_authorized'])

    def test_invalid_policies(self):
        invalid = [b'', b'[]', GOOD + b'mode: permissive\n', GOOD + b'unknown: []\n',
                   GOOD.replace(b'mode: restrictive\n', b''), GOOD.replace(b'restrictive', b'yes'),
                   GOOD.replace(b'restrictive', b'auto'), GOOD.replace(b'[MIT]', b'MIT'),
                   GOOD.replace(b'[MIT]', b'[null]'), GOOD.replace(b'[MIT]', b'[true]'),
                   GOOD.replace(b'[MIT]', b'[123]'), GOOD.replace(b'[MIT]', b'[[MIT]]'),
                   GOOD.replace(b'[MIT]', b'[""]'), GOOD.replace(b'[MIT]', b'[" MIT"]'),
                   GOOD.replace(b'[MIT]', b'[MIT, MIT]'), GOOD.replace(b'[MIT]', b'[!!str MIT]'),
                   GOOD.replace(b'[MIT]', b'[&x MIT, *x]'), GOOD + b'<<: {}\n',
                   GOOD + b'---\nmode: permissive\n', b'%YAML 1.1\n---\n' + GOOD,
                   GOOD.replace(b'[MIT]', b'["bad\\nvalue"]'), b'\xff', b'#' * (MAX_BYTES + 1)]
        for raw in invalid:
            with self.subTest(raw=raw[:120]), self.assertRaises((ValueError, yaml.YAMLError)):
                validate(raw)

    def test_default_template(self):
        template = SCRIPT.parents[3] / 'references' / 'allowlist-default.yaml'
        self.assertEqual(validate(template.read_bytes())['policy']['mode'], 'restrictive')

    def test_read_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'allowlist.yaml'
            p.write_bytes(GOOD)
            self.assertEqual(read_policy(p), GOOD)
            args = [sys.executable, str(SCRIPT), str(p)]
            result = subprocess.run(args + ['--expect-sha256', hashlib.sha256(GOOD).hexdigest()], capture_output=True, check=True)
            self.assertFalse(json.loads(result.stdout)['adoption_authorized'])
            p.write_bytes(GOOD + b'# changed\n')
            result = subprocess.run(args + ['--expect-sha256', hashlib.sha256(GOOD).hexdigest()], capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)['status'], 'BLOCKED')
            p.write_bytes(b'secret-marker: [invalid')
            result = subprocess.run(args, capture_output=True)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(b'secret-marker', result.stdout + result.stderr)
            p.unlink()
            self.assertEqual(subprocess.run(args, capture_output=True).returncode, 2)

    def test_unsafe_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'policy'; p.write_bytes(GOOD)
            link = Path(tmp) / 'link'; link.symlink_to(p)
            fifo = Path(tmp) / 'fifo'; os.mkfifo(fifo)
            for candidate in (link, fifo, Path(tmp)):
                with self.subTest(candidate=candidate), self.assertRaises((OSError, ValueError)):
                    read_policy(candidate)


if __name__ == '__main__':
    unittest.main(verbosity=2)
