"""T106 Step2 first: Web SSO HCL static checks, never real-SUT Green."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parents[1]
WD=ROOT/"infra"/"terraform"/"workload"

def section():
    src=(WD/"web_api_worker.tf").read_text(encoding="utf-8")
    return src.split('resource "azurerm_linux_web_app" "web" {',1)[1].split('resource "azurerm_linux_web_app" "api" {',1)[0]

class WebSSOContract(unittest.TestCase):
    def test_01_browser_get_redirects_to_tenant_approved_entra_provider(self):
        s=section()
        self.assertIn('auth_settings_v2 {', s)
        self.assertRegex(s,r'auth_enabled\s*=\s*true')
        self.assertRegex(s,r'require_authentication\s*=\s*true')
        self.assertRegex(s,r'unauthenticated_action\s*=\s*"RedirectToLoginPage"')
        self.assertRegex(s,r'default_provider\s*=\s*"azureactivedirectory"')
        self.assertRegex(s,r'require_https\s*=\s*true')

    def test_02_web_application_has_separate_approved_client_registration(self):
        vars=(WD/"variables.tf").read_text(encoding="utf-8")
        self.assertIn('variable "web_app_registration_client_id"',vars)
        self.assertIn('variable "web_sso_approved"',vars)
        self.assertIn('var.web_app_registration_client_id',section())
        self.assertIn('var.entra_tenant_id',section())
        self.assertIn('var.web_sso_approved',section())
        self.assertIn('var.api_app_registration_client_id',section())

    def test_03_no_plain_client_secret_and_approved_token_store(self):
        s=section()
        self.assertRegex(s,r'client_secret_setting_name\s*=\s*"OVERRIDE_USE_MI_FIC_ASSERTION_CLIENTID"')
        self.assertIn('OVERRIDE_USE_MI_FIC_ASSERTION_CLIENTID',s)
        self.assertIn('azurerm_user_assigned_identity.web.client_id',s)
        self.assertNotRegex(s,r'(?m)^\s*client_secret\s*=')
        self.assertIn('token_store_enabled = true',s)
        self.assertIn('var.web_to_api_delegation_approved',s)
        self.assertNotRegex(s,r'(?m)^\s*client_secret\s*=')

    def test_04_health_probe_cannot_be_anonymous_exception_to_protected_web(self):
        s=section()
        self.assertNotRegex(s,r'health_check_path\s*=\s*"/healthz"')
        self.assertNotRegex(s,r'excluded_paths\s*=\s*\[\s*"/"\s*\]')

    def test_05_web_to_api_delegation_is_explicitly_unverified(self):
        docs=(WD/"README.md").read_text(encoding="utf-8")
        self.assertIn("WEB_TO_API_DELEGATION_NOT_VERIFIED",docs)
        self.assertIn("ENTRA_FIC_NOT_VERIFIED",docs)

if __name__=="__main__":
    unittest.main()
