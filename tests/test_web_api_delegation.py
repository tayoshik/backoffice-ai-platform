"""T107 Step2 source-first checks for delegated Web->API user identity.
Offline contracts only, not a credential, SSO, JWT or real-SUT test."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).resolve().parents[1]
WD=ROOT/"infra"/"terraform"/"workload"
def read(name): return (WD/name).read_text(encoding="utf-8")
def sections():
    s=read("web_api_worker.tf")
    a=s.split('resource "azurerm_linux_web_app" "web" {',1)[1].split('resource "azurerm_linux_web_app" "api" {',1)[0]
    b=s.split('resource "azurerm_linux_web_app" "api" {',1)[1].split('resource "azurerm_container_app_environment" "worker" {',1)[0]
    return a,b

class DelegationContract(unittest.TestCase):
    def test_01_web_requests_delegated_api_scope_at_login(self):
        web,_=sections()
        self.assertRegex(web,r'login_parameters\s*=\s*\{')
        self.assertIn("api_delegated_scope",web)
        self.assertIn("user_impersonation",read("variables.tf"))

    def test_02_web_token_store_requires_external_approval(self):
        web,_=sections()
        self.assertIn("token_store_enabled = true",web)
        self.assertIn("var.web_to_api_delegation_approved",web)
        self.assertIn('variable "web_to_api_delegation_approved"',read("variables.tf"))
        self.assertRegex(read("variables.tf"),r'variable "web_to_api_delegation_approved"\s*\{[^}]*default\s*=\s*false')

    def test_03_api_only_accepts_approved_web_client_as_one_caller(self):
        web,api=sections()
        self.assertIn("var.allowed_api_client_app_ids",api)
        self.assertIn("contains(var.allowed_api_client_app_ids, var.web_app_registration_client_id)",web)

    def test_04_backend_audience_matches_selected_scope_resource(self):
        web,api=sections()
        self.assertIn("var.api_application_id_uri",web)
        self.assertIn("contains(var.api_token_audiences, var.api_application_id_uri)",web)
        self.assertIn('variable "api_application_id_uri"',read("variables.tf"))

    def test_05_actor_identity_must_remain_delegated_not_workload_identity(self):
        doc=read("README.md")
        self.assertIn("DELEGATED_ACTOR_SUBJECT_REQUIRED",doc)
        self.assertIn("NO_CLIENT_CREDENTIALS_AS_USER",doc)
        self.assertIn("NO_RAW_TOKEN_IN_LOGS",doc)
        self.assertIn("AUTH_ME_BROWSER_EXPOSURE_REVIEW_REQUIRED",doc)

    def test_06_no_user_token_hardcoding_or_public_api_bypass(self):
        web,api=sections()
        self.assertNotIn("client_secret =",web)
        self.assertIn("public_network_access_enabled                  = false",api)
        self.assertIn('unauthenticated_action = "Return401"',api)
        self.assertNotIn("AllowAnonymous",api)

if __name__=="__main__":
    unittest.main()
