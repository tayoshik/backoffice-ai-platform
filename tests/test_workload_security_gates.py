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

class TestActorAPIEntraAndPublishing(unittest.TestCase):
    """Step-1 contract: viewers may not bypass API token validation.

    Static checks only. Real 401/403, token cryptography, and 42 actor
    authorization still require separately approved, real SUT tests.
    """

    def sections(self):
        source = hcl("web_api_worker.tf")
        web = source.split('resource "azurerm_linux_web_app" "web" {', 1)[1].split(
            'resource "azurerm_linux_web_app" "api" {', 1)[0]
        api = source.split('resource "azurerm_linux_web_app" "api" {', 1)[1].split(
            'resource "azurerm_container_app_environment" "worker" {', 1)[0]
        return web, api

    def test_01_web_api_disable_ftp_and_webdeploy_basic_credentials(self):
        for service in self.sections():
            self.assertRegex(service, r'ftp_publish_basic_authentication_enabled\s*=\s*false')
            self.assertRegex(service, r'webdeploy_publish_basic_authentication_enabled\s*=\s*false')

    def test_02_api_requires_entra_and_denies_anonymous_requests(self):
        _, api = self.sections()
        self.assertIn('auth_settings_v2 {', api)
        self.assertRegex(api, r'auth_enabled\s*=\s*true')
        self.assertRegex(api, r'require_authentication\s*=\s*true')
        self.assertRegex(api, r'unauthenticated_action\s*=\s*"Return401"')
        self.assertIn('active_directory_v2 {', api)

    def test_03_api_tenant_audience_and_client_allowlist_are_external(self):
        _, api = self.sections()
        vars_hcl = hcl("variables.tf")
        self.assertIn('variable "entra_tenant_id"', vars_hcl)
        self.assertIn('variable "api_app_registration_client_id"', vars_hcl)
        self.assertIn('variable "allowed_api_client_app_ids"', vars_hcl)
        self.assertIn('var.entra_tenant_id', api)
        self.assertIn('var.api_app_registration_client_id', api)
        self.assertIn('jwt_allowed_client_applications', api)
        self.assertIn('allowed_audiences', api)
        self.assertIn('token_store_enabled = false', api)

    def test_04_private_registry_image_pull_uses_provider_property(self):
        for service in self.sections():
            self.assertRegex(service, r'vnet_image_pull_enabled\s*=\s*true')

    def test_05_api_probes_do_not_assume_anonymous_healthz_under_401(self):
        _, api = self.sections()
        self.assertNotRegex(api, r'health_check_path\\s*=\\s*"/healthz"')

if __name__ == "__main__":
    unittest.main()
