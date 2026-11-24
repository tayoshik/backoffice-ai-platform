"""Offline static guardrails for the opt-in secure target architecture."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
TF = ROOT / "infra/terraform/foundation"

def read(name):
    return (TF / name).read_text(encoding="utf-8")

class SecureTargetTests(unittest.TestCase):
    def test_flags_off_by_default(self):
        variables = read("variables.tf")
        for name in ("enable_security_monitoring", "enable_firewall_egress_routing",
                     "enable_secure_data_services", "private_dns_is_approved",
                     "firewall_egress_reviewed"):
            start = variables.index('variable "' + name + '" {')
            end = variables.index("\n}", start)
            self.assertIn("default     = false", variables[start:end])
    def test_exact_fqdn_allowlist(self):
        variables = read("variables.tf")
        self.assertIn('!startswith(fqdn, "*.")', variables)
        self.assertIn('!strcontains(fqdn, "..")', variables)
        self.assertIn('default     = []', variables)
    def test_routing_to_firewall(self):
        egress = read("secure_egress.tf")
        for requirement in ("0.0.0.0/0", '"VirtualAppliance"', "azurerm_firewall.egress[0]",
                            "azurerm_subnet_route_table_association",
                            "var.firewall_approved_fqdns", "enable_security_monitoring"):
            self.assertIn(requirement, egress)
    def test_firewall_https_allowlist_only(self):
        egress = read("secure_egress.tf")
        self.assertIn('destination_fqdns = var.firewall_approved_fqdns', egress)
        self.assertIn('type = "Https"', egress)
        self.assertNotIn('destination_fqdns = ["*"]', egress)
    def test_storage_security(self):
        data = read("secure_data.tf")
        for key, value in (("public_network_access_enabled", "false"),
                           ("shared_access_key_enabled", "false"),
                           ("allow_nested_items_to_be_public", "false"),
                           ("https_traffic_only_enabled", "true"),
                           ("min_tls_version", '"TLS1_2"'),
                           ("versioning_enabled", "true")):
            self.assertRegex(data, rf"(?m)^\s*{key}\s*=\s*{value}\s*$")
    def test_vault_security(self):
        data = read("secure_data.tf")
        for item in ("rbac_authorization_enabled      = true",
                     "purge_protection_enabled        = true",
                     "public_network_access_enabled   = false",
                     'sku_name                        = "premium"'):
            self.assertIn(item, data)
    def test_private_endpoints_and_dns(self):
        link = read("secure_private_link.tf")
        for item in ("privatelink.blob.core.windows.net",
                     "privatelink.vaultcore.azure.net",
                     'subresource_names              = ["blob"]',
                     'subresource_names              = ["vault"]',
                     "azurerm_private_dns_zone_virtual_network_link"):
            self.assertIn(item, link)
    def test_premium_firewall_with_idps_deny(self):
        firewall = read("firewall.tf")
        self.assertIn('sku_tier            = "Premium"', firewall)
        self.assertIn('sku                      = "Premium"', firewall)
        self.assertIn('threat_intelligence_mode = "Deny"', firewall)
        self.assertIn('intrusion_detection {', firewall)
        self.assertIn('mode = "Deny"', firewall)

    def test_audit_not_capped_or_open_to_resource_role_query(self):
        diag = read("secure_monitoring.tf")
        values = {}
        for line in diag.splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
        self.assertEqual(values["daily_quota_gb"], "-1")
        self.assertEqual(values["allow_resource_only_permissions"], "false")
        self.assertEqual(values["local_authentication_enabled"], "false")

    def test_diagnostics_present(self):
        diag = read("secure_monitoring.tf")
        for item in ("retention_in_days", 'category = "AuditEvent"',
                     'category = "StorageRead"', 'category = "StorageWrite"',
                     'category = "StorageDelete"', 'category_group = "allLogs"'):
            self.assertIn(item, diag)
    def test_no_nsg_on_firewall_subnet(self):
        self.assertNotIn("azurerm_subnet.azure_firewall", read("nsg.tf"))
    def test_no_authenticated_deploy_ci(self):
        wf = (ROOT / ".github/workflows/terraform-validate.yml").read_text("utf-8")
        self.assertIn("-backend=false", wf)
        self.assertNotIn("terraform apply", wf)
    def test_gaps_explicit_in_readme(self):
        doc = read("README.md")
        for item in ("Defender subscription plans", "Azure Policy assignment",
                     "Activity Log", "App Service Private Endpoints"):
            self.assertIn(item, doc)

if __name__ == "__main__":
    unittest.main()
)
        self.assertRegex(diag, r'(?m)^\s*allow_resource_only_permissions\s*=\s*false\s*
        diag = read("secure_monitoring.tf")
        for item in ("retention_in_days   = 365", 'category = "AuditEvent"',
                     'category = "StorageRead"', 'category = "StorageWrite"',
                     'category = "StorageDelete"', 'category_group = "allLogs"'):
            self.assertIn(item, diag)
    def test_no_nsg_on_firewall_subnet(self):
        self.assertNotIn("azurerm_subnet.azure_firewall", read("nsg.tf"))
    def test_no_authenticated_deploy_ci(self):
        wf = (ROOT / ".github/workflows/terraform-validate.yml").read_text("utf-8")
        self.assertIn("-backend=false", wf)
        self.assertNotIn("terraform apply", wf)
    def test_gaps_explicit_in_readme(self):
        doc = read("README.md")
        for item in ("Defender subscription plans", "Azure Policy assignment",
                     "Activity Log", "App Service Private Endpoints"):
            self.assertIn(item, doc)

if __name__ == "__main__":
    unittest.main()
)
        self.assertRegex(diag, r'(?m)^\s*local_authentication_enabled\s*=\s*false\s*
        diag = read("secure_monitoring.tf")
        for item in ("retention_in_days   = 365", 'category = "AuditEvent"',
                     'category = "StorageRead"', 'category = "StorageWrite"',
                     'category = "StorageDelete"', 'category_group = "allLogs"'):
            self.assertIn(item, diag)
    def test_no_nsg_on_firewall_subnet(self):
        self.assertNotIn("azurerm_subnet.azure_firewall", read("nsg.tf"))
    def test_no_authenticated_deploy_ci(self):
        wf = (ROOT / ".github/workflows/terraform-validate.yml").read_text("utf-8")
        self.assertIn("-backend=false", wf)
        self.assertNotIn("terraform apply", wf)
    def test_gaps_explicit_in_readme(self):
        doc = read("README.md")
        for item in ("Defender subscription plans", "Azure Policy assignment",
                     "Activity Log", "App Service Private Endpoints"):
            self.assertIn(item, doc)

if __name__ == "__main__":
    unittest.main()
)

    def test_diagnostics_present(self):
        diag = read("secure_monitoring.tf")
        for item in ("retention_in_days   = 365", 'category = "AuditEvent"',
                     'category = "StorageRead"', 'category = "StorageWrite"',
                     'category = "StorageDelete"', 'category_group = "allLogs"'):
            self.assertIn(item, diag)
    def test_no_nsg_on_firewall_subnet(self):
        self.assertNotIn("azurerm_subnet.azure_firewall", read("nsg.tf"))
    def test_no_authenticated_deploy_ci(self):
        wf = (ROOT / ".github/workflows/terraform-validate.yml").read_text("utf-8")
        self.assertIn("-backend=false", wf)
        self.assertNotIn("terraform apply", wf)
    def test_gaps_explicit_in_readme(self):
        doc = read("README.md")
        for item in ("Defender subscription plans", "Azure Policy assignment",
                     "Activity Log", "App Service Private Endpoints"):
            self.assertIn(item, doc)

if __name__ == "__main__":
    unittest.main()
