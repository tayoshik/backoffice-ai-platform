"""Guard against false-positive IPAM samples and accidental CI apply."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check_network_example.py"
SPEC = importlib.util.spec_from_file_location("check_network_example", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

SAMPLE = (ROOT / "infra/terraform/foundation/terraform.tfvars.example").read_text("utf-8")
WF = ROOT / ".github/workflows/terraform-validate.yml"
MAIN = ROOT / "infra/terraform/foundation/main.tf"

class NetworkExampleTests(unittest.TestCase):
    def test_good_sample(self):
        self.assertEqual(MODULE.validate_sample(SAMPLE), (1, 5))

    def test_reject_overlapping_subnet(self):
        bad = SAMPLE.replace('subnet_private_endpoints_cidr    = "10.240.2.0/27"',
                             'subnet_private_endpoints_cidr    = "10.240.1.0/27"')
        with self.assertRaisesRegex(ValueError, "OVERLAPPING_SUBNETS"):
            MODULE.validate_sample(bad)

    def test_reject_external_subnet(self):
        bad = SAMPLE.replace('subnet_appgw_cidr                = "10.240.0.0/24"',
                             'subnet_appgw_cidr                = "10.241.0.0/24"')
        with self.assertRaisesRegex(ValueError, "SUBNET_OUTSIDE_VNET"):
            MODULE.validate_sample(bad)

    def test_reject_public_vnet(self):
        bad = SAMPLE.replace('"10.240.', '"8.240.')
        with self.assertRaisesRegex(ValueError, "VNET_NOT_PRIVATE_RFC1918"):
            MODULE.validate_sample(bad)

    def test_reject_fake_approval(self):
        bad = SAMPLE.replace('approval_reference = ""',
                             'approval_reference = "APPROVED-WITHOUT-PROOF"')
        with self.assertRaisesRegex(ValueError, "EXAMPLE_MUST_NOT_CONTAIN_APPROVAL"):
            MODULE.validate_sample(bad)

    def test_reject_subnet_too_small(self):
        bad = SAMPLE.replace('subnet_container_apps_cidr       = "10.240.4.0/23"',
                             'subnet_container_apps_cidr       = "10.240.4.0/24"')
        with self.assertRaisesRegex(ValueError, "SUBNET_TOO_SMALL"):
            MODULE.validate_sample(bad)

    def test_reject_overlapping_firewall_subnet(self):
        bad = SAMPLE.replace('firewall_subnet_cidr             = "10.240.3.0/26"',
                             'firewall_subnet_cidr             = "10.240.0.0/26"')
        with self.assertRaisesRegex(ValueError, "OVERLAPPING_SUBNETS"):
            MODULE.validate_sample(bad)

    def test_optional_firewall_and_nsg_definitions(self):
        foundation = ROOT / "infra/terraform/foundation"
        firewall = (foundation / "firewall.tf").read_text("utf-8")
        nsg = (foundation / "nsg.tf").read_text("utf-8")
        variables = (foundation / "variables.tf").read_text("utf-8")
        self.assertIn('name                 = "AzureFirewallSubnet"', firewall)
        self.assertIn('sku                 = "Standard"', firewall)
        self.assertIn('firewall_public_ip_approved', firewall)
        self.assertIn('var.enable_azure_firewall ? 1 : 0', firewall)
        self.assertIn('azurerm_network_security_group" "workload"', nsg)
        self.assertIn('azurerm_subnet_network_security_group_association', nsg)
        self.assertNotIn('azurerm_subnet.azure_firewall[0].id', nsg)
        self.assertIn('var.enable_subnet_nsgs ? local.nsg_subnet_ids : {}', nsg)
        for flag in ("enable_azure_firewall", "enable_subnet_nsgs",
                     "firewall_public_ip_approved", "enable_appgw_nsg_association"):
            self.assertIn('variable "' + flag + '"', variables)
            self.assertIn(flag + ' ', SAMPLE)
        self.assertIn('approved_nsg_rules = {}', SAMPLE)

    def test_firewall_subnet_cannot_be_too_small(self):
        bad = SAMPLE.replace('firewall_subnet_cidr             = "10.240.3.0/26"',
                             'firewall_subnet_cidr             = "10.240.3.0/27"')
        with self.assertRaisesRegex(ValueError, "SUBNET_TOO_SMALL"):
            MODULE.validate_sample(bad)

    def test_no_apply_in_workflow(self):
        content = WF.read_text("utf-8")
        self.assertIn("-backend=false", content)
        self.assertIn("permissions:\n  contents: read", content)
        self.assertNotIn("terraform apply", content)
        self.assertNotIn("ARM_CLIENT_SECRET", content)

    def test_no_public_ip_in_foundation(self):
        content = MAIN.read_text("utf-8")
        self.assertNotIn('resource "azurerm_public_ip"', content)
        self.assertIn("approval_reference", content)
        self.assertNotIn('resource "azurerm_application_gateway"', content)

if __name__ == "__main__":
    unittest.main()
