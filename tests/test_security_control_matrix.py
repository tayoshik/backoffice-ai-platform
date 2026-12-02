"""Security target coverage: never assert deployed compliance from static IaC."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "infra/security/secure_target_control_matrix.json"

class SecurityControlMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = json.loads(MATRIX.read_text(encoding="utf-8"))
        cls.items = cls.state["items"]

    def test_source_sha256_pinned(self):
        self.assertEqual(len(self.state["csv_sha256"]), 64)
    def test_all_ids_are_unique(self):
        ids = [x["id"] for x in self.items]
        self.assertEqual(len(ids), len(set(ids)))
    def test_covers_major_bounded_contexts(self):
        self.assertGreaterEqual(len(self.items), 20)
        for prefix in ("NET-", "ID-", "DAT-", "AI-", "APP-", "MON-", "GOV-"):
            self.assertTrue(any(x["id"].startswith(prefix) for x in self.items))
    def test_no_resource_claimed_deployed(self):
        self.assertEqual(self.state["status"], "REVIEW_ONLY_NO_AZURE_ATTESTATION")
        for row in self.items:
            self.assertIn(row["state"], self.state["status_types"])
            self.assertNotEqual(row["state"], "COMPLIANT")
            self.assertTrue(row["gap"])
    def test_implemented_reference_files_exist(self):
        for row in self.items:
            if row["state"] == "CODED_GATED":
                self.assertTrue((ROOT / "infra/terraform/foundation" / row["code"]).is_file(), row["id"])
    def test_external_controls_are_not_counted_as_implemented(self):
        for row in self.items:
            if row["state"] == "EXTERNAL_EVIDENCE":
                self.assertEqual(row["code"], "NONE")

if __name__ == "__main__":
    unittest.main()
