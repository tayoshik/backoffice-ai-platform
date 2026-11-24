import json
import tempfile
import unittest
from pathlib import Path
from sys import path

path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from validate_inventory import FILE, validate


class InventoryTests(unittest.TestCase):
    def test_current_inventory(self):
        self.assertGreaterEqual(validate(), 20)

    def test_reject_wrong_actor_count(self):
        data = json.loads(FILE.read_text('utf-8'))
        data['scope']['actors'] = 41
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'invalid.json'
            p.write_text(json.dumps(data), 'utf-8')
            with self.assertRaises(AssertionError):
                validate(p)

    def test_reject_claim_of_deployment(self):
        data = json.loads(FILE.read_text('utf-8'))
        data['status'] = 'DEPLOYED'
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'invalid.json'
            p.write_text(json.dumps(data), 'utf-8')
            with self.assertRaises(AssertionError):
                validate(p)


if __name__ == '__main__':
    unittest.main()
