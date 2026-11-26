"""T108 review gates: DLQ alert routes, WORM immutability and delivery identity.

Static Terraform source assertions only. No Azure resources or browser tests.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WD = ROOT/"infra"/"terraform"/"workload"
def hcl(name): return (WD/name).read_text(encoding="utf-8")

class T108OperationalDefense(unittest.TestCase):
    def test_01_both_jobs_and_scan_dlq_have_metric_alerts(self):
        src=hcl("operational_alerts.tf")
        for name in ("document_jobs_dlq", "scan_results_dlq"):
            self.assertIn('resource "azurerm_monitor_metric_alert" "'+name+'"',src)
        self.assertGreaterEqual(src.count('metric_name      = "DeadletteredMessages"'),2)
        self.assertGreaterEqual(src.count('metric_namespace = "Microsoft.ServiceBus/namespaces"'),2)

    def test_02_dlq_alerts_route_to_externally_authorized_action_group(self):
        src=hcl("operational_alerts.tf")
        var=hcl("variables.tf")
        self.assertIn('variable "ops_action_group_id"',var)
        self.assertIn('variable "enable_queue_alerts"',var)
        self.assertIn('variable "ops_alert_routing_approved"',var)
        self.assertIn('action_group_id = var.ops_action_group_id',src)
        self.assertIn('var.ops_alert_routing_approved',src)
        self.assertNotIn('email_receiver {',src)

    def test_03_worker_rollout_requires_queue_dlq_alerts(self):
        worker=hcl("web_api_worker.tf")
        self.assertIn('var.enable_queue_alerts',worker)
        self.assertIn('var.ops_alert_routing_approved',worker)
        self.assertIn('azurerm_monitor_metric_alert.document_jobs_dlq',worker)
        self.assertIn('azurerm_monitor_metric_alert.scan_results_dlq',worker)

    def test_04_immutability_is_explicitly_opt_in_and_owner_approved(self):
        src=hcl("storage_containers.tf")
        var=hcl("variables.tf")
        self.assertIn('resource "azurerm_storage_container_immutability_policy" "audit_evidence"',src)
        self.assertIn('storage_container_resource_manager_id = azurerm_storage_container.audit_evidence.id',src)
        self.assertIn('immutability_period_in_days',src)
        self.assertIn('locked',src)
        self.assertIn('var.audit_worm_owner_approved',src)
        for name in ('enable_audit_worm','audit_worm_owner_approved','audit_worm_lock_approved'):
            self.assertIn('variable "'+name+'"',var)

    def test_05_delete_runbook_warns_about_irreversible_worm(self):
        doc=(ROOT/"infra/terraform/OPERATIONS_APPROVED_NONPROD.md").read_text(encoding="utf-8")
        self.assertIn('IMMUTABLE_WORM_LOCK_CANNOT_BE_REVERSED',doc)
        self.assertIn('manual evidence-retention exception',doc)
        self.assertIn('Workload before Foundation',doc)

    def test_06_eventgrid_delivery_uses_parent_topic_identity_correctly(self):
        src=hcl("scan_events.tf")
        self.assertIn('principal_id         = azurerm_eventgrid_topic.scan_results[0].identity[0].principal_id',src)
        self.assertIn('delivery_identity {',src)
        self.assertIn('role_definition_name = "Azure Service Bus Data Sender"',src)

if __name__=="__main__":
    unittest.main()
