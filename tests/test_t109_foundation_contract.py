"""T109 source-first foundation/workload contract; NO Azure plan or live-network evidence."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
FD = ROOT / "infra/terraform/foundation"
WD = ROOT / "infra/terraform/workload"
def src(root, name):
    return (root / name).read_text(encoding="utf-8")

class FoundationWorkloadContract(unittest.TestCase):
    def test_01_foundation_contract_exists_and_is_approval_gated(self):
        text=src(WD,"foundation_data.tf")
        self.assertIn('resource "terraform_data" "foundation_contract" {',text)
        self.assertIn('depends_on = [terraform_data.approval_gate]',text)

    def test_02_integration_and_worker_subnets_need_firewall_udrs(self):
        text=src(WD,"foundation_data.tf")
        self.assertIn("data.azurerm_subnet.integration.route_table_id",text)
        self.assertIn("data.azurerm_subnet.container_apps.route_table_id",text)
        self.assertIn("FOUNDATION_EGRESS_UDR_MISSING",text)

    def test_03_integration_and_worker_subnets_need_reviewed_nsgs(self):
        text=src(WD,"foundation_data.tf")
        self.assertIn("data.azurerm_subnet.integration.network_security_group_id",text)
        self.assertIn("data.azurerm_subnet.container_apps.network_security_group_id",text)
        self.assertIn("FOUNDATION_REVIEWED_NSG_MISSING",text)

    def test_04_unique_subnets_and_container_apps_ipam_capacity(self):
        text=src(WD,"foundation_data.tf")
        self.assertIn("distinct(",text)
        self.assertIn("data.azurerm_subnet.container_apps.address_prefixes",text)
        self.assertIn("<= 27",text)
        self.assertIn("FOUNDATION_CONTAINER_APPS_IPAM_INVALID",text)

    def test_05_web_api_worker_gate_on_foundation_contract(self):
        text=src(WD,"web_api_worker.tf")
        self.assertGreaterEqual(text.count("terraform_data.foundation_contract"),3)
        self.assertIn('resource "azurerm_linux_web_app" "web"',text)
        self.assertIn('resource "azurerm_linux_web_app" "api"',text)
        self.assertIn('resource "azurerm_container_app" "worker"',text)

    def test_06_foundation_correct_delegations_already_present(self):
        # CI confirms source intention, NOT the actually deployed subnet.
        text=src(FD,"main.tf")
        self.assertIn('"Microsoft.Web/serverFarms"',text)
        self.assertIn('"Microsoft.App/environments"',text)

    def test_07_no_false_claim_to_query_delegation_via_subnet_data_source(self):
        # In AzureRM 4.81.0 data.azurerm_subnet does not export delegation.
        readme=src(WD,"README.md")
        self.assertIn("T109_SUBNET_DELEGATION_LIVE_ATTESTATION_REQUIRED",readme)
        self.assertIn("T109_NO_AZURE_PLAN_APPLY",readme)

if __name__=="__main__":
    unittest.main()
