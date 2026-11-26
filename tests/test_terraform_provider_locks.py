"""Provider supply-chain integrity: exact versions and official release checksums."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parents[1]
ROOTS=[ROOT/"infra/terraform/foundation",ROOT/"infra/terraform/workload"]

class TestLockfiles(unittest.TestCase):
    def test_both_terraform_roots_have_real_provider_release_locks(self):
        for root in ROOTS:
            with self.subTest(root=root.name):
                v=(root/"versions.tf").read_text(encoding="utf-8")
                self.assertIn('version = "= 4.81.0"', v)
                lock=root/".terraform.lock.hcl"
                self.assertTrue(lock.is_file(), f"{lock} is missing")
                text=lock.read_text(encoding="utf-8")
                self.assertIn('provider "registry.terraform.io/hashicorp/azurerm"',text)
                self.assertIn('version     = "4.81.0"',text)
                self.assertRegex(text, r'constraints\s*=\s*"(?:= )?4\.81\.0"')
                self.assertGreaterEqual(len(re.findall(r'"zh:[0-9a-f]{64}"',text)),4)
                self.assertGreaterEqual(len(re.findall(r'"h1:[A-Za-z0-9+/=]+"',text)),1)
    def test_lockfiles_identical_across_two_roots(self):
        a,b=[(root/".terraform.lock.hcl").read_bytes() for root in ROOTS]
        self.assertEqual(a,b)

if __name__=="__main__":
    unittest.main()
