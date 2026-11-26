# Azure Service Bus namespace metric supports EntityName dimensions.
# Delivery to external Action Group must be independently approved and tested.
# A metric alert is NOT a verified operational notification until it actually fires.
resource "azurerm_monitor_metric_alert" "document_jobs_dlq" {
  count               = var.enable_queue_alerts ? 1 : 0
  name                = format("%s-document-dlq-alert", var.prefix)
  resource_group_name = local.resource_group_name
  scopes              = [azurerm_servicebus_namespace.jobs.id]
  description         = "Alert if any document job enters the dead-letter queue."
  severity            = 1
  frequency           = "PT5M"
  window_size         = "PT15M"
  auto_mitigate       = true

  criteria {
    metric_namespace = "Microsoft.ServiceBus/namespaces"
    metric_name      = "DeadletteredMessages"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 0
    dimension {
      name     = "EntityName"
      operator = "Include"
      values   = [azurerm_servicebus_queue.document_jobs.name]
    }
  }
  action {
    action_group_id = var.ops_action_group_id
  }
  lifecycle {
    precondition {
      condition     = var.ops_alert_routing_approved && length(trimspace(var.ops_action_group_id)) > 40
      error_message = "BLOCKED: document DLQ alert requires independently approved Action Group and live routing tests."
    }
  }
  depends_on = [terraform_data.approval_gate]
}

resource "azurerm_monitor_metric_alert" "scan_results_dlq" {
  count               = var.enable_queue_alerts ? 1 : 0
  name                = format("%s-scan-dlq-alert", var.prefix)
  resource_group_name = local.resource_group_name
  scopes              = [azurerm_servicebus_namespace.jobs.id]
  description         = "Alert if any malware scan-result event enters the dead-letter queue."
  severity            = 1
  frequency           = "PT5M"
  window_size         = "PT15M"
  auto_mitigate       = true

  criteria {
    metric_namespace = "Microsoft.ServiceBus/namespaces"
    metric_name      = "DeadletteredMessages"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 0
    dimension {
      name     = "EntityName"
      operator = "Include"
      values   = [azurerm_servicebus_queue.scan_results.name]
    }
  }
  action {
    action_group_id = var.ops_action_group_id
  }
  lifecycle {
    precondition {
      condition     = var.ops_alert_routing_approved && length(trimspace(var.ops_action_group_id)) > 40
      error_message = "BLOCKED: malware scan DLQ alert requires approved Action Group and live routing tests."
    }
  }
  depends_on = [terraform_data.approval_gate]
}
