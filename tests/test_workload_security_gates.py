"""Review-only Terraform source regression tests; NOT Azure deployment evidence."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1] / "infra" / "terraform" / "workload"

def hcl(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")

def has(pattern: str, source: str) -> bool:
    return re.search(pattern, source, re.M | re.S) is not None

class TestSourceGates(unittest.TestCase):
    def test_p0_01_defender_publisher_must_have_data_sender_role(self):
        events = hcl("scan_events.tf")
        variables = hcl("variables.tf")
        self.assertIn('variable "defender_publisher_principal_object_id"', variables)
        self.assertIn('resource "azurerm_role_assignment" "defender_eventgrid_sender"', events)
        self.assertIn('role_definition_name = "EventGrid Data Sender"', events)
        self.assertIn('var.defender_publisher_principal_object_id', events)
        self.assertTrue(has(r'azurerm_security_center_storage_defender[^\n]*|defender_eventgrid_sender', events))

    def test_p0_02_eventgrid_delivery_network_is_explicitly_approved(self):
        source = hcl("data_services.tf")
        variables = hcl("variables.tf")
        self.assertIn('network_rule_set {', source)
        self.assertTrue(has(r'default_action\s*=\s*"Deny"', source))
        self.assertIn('trusted_services_allowed', source)
        self.assertIn('var.enable_defender_event_delivery', source)
        self.assertIn('variable "eventgrid_servicebus_exception_approved"', variables)

    def test_p0_03_worker_requires_scan_and_event_delivery(self):
        source = hcl("web_api_worker.tf")
        self.assertIn('var.enable_storage_defender', source)
        self.assertIn('var.enable_defender_event_delivery', source)
        self.assertIn('azurerm_security_center_storage_defender.documents', source)
        self.assertIn('azurerm_eventgrid_event_subscription.scan_result_delivery', source)

    def test_p0_05_acr_private_endpoint_has_acyclic_bootstrap(self):
        source = hcl("private_link.tf")
        worker = hcl("web_api_worker.tf")
        self.assertIn('resource "azurerm_private_endpoint" "acr"', source)
        self.assertIn('azurerm_private_endpoint.acr', worker)
        self.assertNotIn('    acr = {\n      id', source)

    def test_p1_03_p1_04_worker_and_api_instrumentation(self):
        web = hcl("web_api_worker.tf")
        self.assertIn('APPLICATIONINSIGHTS_CONNECTION_STRING', web)
        self.assertIn('azurerm_application_insights.api.connection_string', web)
        self.assertIn('COSMOS_CONTAINER', web)
        self.assertIn('OPENAI_DEPLOYMENT', web)

if __name__ == "__main__":
    unittest.main()
