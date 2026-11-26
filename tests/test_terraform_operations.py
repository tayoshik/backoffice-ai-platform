"""Review-only operations tests. They never contact Azure."""
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
DOC=ROOT/"infra/terraform/OPERATIONS_APPROVED_NONPROD.md"
class Operations(unittest.TestCase):
    def test_runbook_separates_remote_state_and_order(self):
        t=DOC.read_text(encoding="utf-8")
        for token in ["Foundation", "Workload before Foundation", "OIDC", "SHA-256", "plan -destroy", "NOT EXECUTED", "lockfile=readonly", "ST P0"]:
            self.assertIn(token,t)
    def test_no_apply_or_destroy_in_current_github_validation_ci(self):
        for f in [".github/workflows/workload-validate.yml", ".github/workflows/terraform-validate.yml"]:
            s=(ROOT/f).read_text(encoding="utf-8")
            for forbidden in ["terraform apply", "terraform destroy", "az login", "ARM_CLIENT_SECRET"]:
                self.assertNotIn(forbidden,s)
            self.assertIn("-lockfile=readonly",s)
if __name__=="__main__":
    unittest.main()
