#!/usr/bin/env python3
"""Static completeness and safety requirements; NOT an Azure schema test."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / "infra" / "terraform" / "workload"
assert ROOT.is_dir(), "Missing workload root"
files = {p.name: p.read_text(encoding="utf-8") for p in ROOT.glob("*.tf")}
assert len(files) >= 10, f"Too few HCL files: {len(files)}"
contents = "\n".join(files.values())
required = [
    'resource "terraform_data" "approval_gate"',
    'var.actor_tdd_step2_approved',
    'resource "azurerm_linux_web_app" "web"',
    'resource "azurerm_linux_web_app" "api"',
    'resource "azurerm_container_app" "worker"',
    'resource "azurerm_container_registry" "app"',
    'resource "azurerm_cosmosdb_account" "documents"',
    'resource "azurerm_cosmosdb_sql_container" "document_outbox"',
    'partition_key_paths = ["/partitionKey"]',
    'resource "azurerm_servicebus_namespace" "jobs"',
    'resource "azurerm_servicebus_queue" "scan_results"',
    'resource "azurerm_search_service" "documents"',
    'resource "azurerm_cognitive_account" "openai"',
    'resource "azurerm_cognitive_account" "document_intelligence"',
    'resource "azurerm_cognitive_deployment" "summarizer"',
    'resource "azurerm_private_endpoint" "workload"',
    'resource "azurerm_private_dns_zone_virtual_network_link" "workload"',
    'resource "azurerm_role_assignment" "api_acr_pull"',
    'resource "azurerm_cosmosdb_sql_role_assignment" "worker"',
    'resource "azurerm_monitor_diagnostic_setting" "workload"',
    'resource "azurerm_application_gateway" "private"',
    'resource "azurerm_security_center_storage_defender" "documents"',
    'var.defender_public_topic_exception_approved',
    'local_authentication_disabled = true',
    'public_network_access_enabled = false',
    'container_registry_use_managed_identity',
]
missing = [s for s in required if s not in contents]
assert not missing, f"Missing expected design controls: {missing}"
# A managed-identity FIC uses a non-secret client_secret_setting_name identifier.
# Reject actual secret literals, not safe App Service setting-name references.
assert not re.search(r'(?m)^\s*(?:client_secret|client_certificate_password|password|access_key)\s*=', contents, re.IGNORECASE), "Do not store credential values in HCL."
assert 'OVERRIDE_USE_MI_FIC_ASSERTION_CLIENTID' in contents or 'auth_settings_v2' not in contents, "SSO contract missing"
assert '"0.0.0.0/0"' not in contents, "No blanket public allowlist in workload layer."
print("OFFLINE_WORKLOAD_DESIGN_GATE=PASS; HCL_FILES=", len(files))
print("TERRAFORM_SCHEMA_AND_REAL_AZURE_TESTS=NOT_CERTIFIED")
