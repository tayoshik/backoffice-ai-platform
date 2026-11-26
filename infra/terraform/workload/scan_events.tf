# IMPORTANT: Defender for Storage cannot send scan-result events to a custom
# Event Grid topic with public network access disabled. This is a deliberate,
# separately gated nonproduction exception, NOT a private-only promise.
resource "azurerm_eventgrid_topic" "scan_results" {
  count                         = var.enable_defender_event_delivery ? 1 : 0
  name                          = format("%s-scan-results", var.prefix)
  location                      = local.location
  resource_group_name           = local.resource_group_name
  input_schema                  = "EventGridSchema"
  public_network_access_enabled = true
  local_auth_enabled            = false
  tags                          = local.common_tags
  identity {
    type = "SystemAssigned"
  }
  lifecycle {
    precondition {
      condition     = var.enable_storage_defender && var.defender_public_topic_exception_approved
      error_message = "BLOCKED: public Event Grid delivery exception must be reviewed before enabling Defender scan-result routing."
    }
  }
  depends_on = [terraform_data.approval_gate]
}

resource "azurerm_servicebus_queue" "scan_results" {
  name                                 = "scan-results"
  namespace_id                         = azurerm_servicebus_namespace.jobs.id
  max_delivery_count                   = 10
  lock_duration                        = "PT1M"
  default_message_ttl                  = "P7D"
  dead_lettering_on_message_expiration = true
}

resource "azurerm_role_assignment" "worker_scan_receiver" {
  scope                = azurerm_servicebus_queue.scan_results.id
  role_definition_name = "Azure Service Bus Data Receiver"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}

resource "azurerm_role_assignment" "topic_scan_sender" {
  count                = var.enable_defender_event_delivery ? 1 : 0
  scope                = azurerm_servicebus_queue.scan_results.id
  role_definition_name = "Azure Service Bus Data Sender"
  principal_id         = azurerm_eventgrid_topic.scan_results[0].identity[0].principal_id
}

resource "azurerm_eventgrid_event_subscription" "scan_result_delivery" {
  count                         = var.enable_defender_event_delivery ? 1 : 0
  name                          = "defender-scan-to-servicebus"
  scope                         = azurerm_eventgrid_topic.scan_results[0].id
  service_bus_queue_endpoint_id = azurerm_servicebus_queue.scan_results.id
  delivery_identity {
    type = "SystemAssigned"
  }
  depends_on = [azurerm_role_assignment.topic_scan_sender]
}

# This is NOT the Event Grid Topic's managed identity. It is the
# independently verified Defender for Storage service principal.
resource "azurerm_role_assignment" "defender_eventgrid_sender" {
  count                = var.enable_defender_event_delivery ? 1 : 0
  scope                = azurerm_eventgrid_topic.scan_results[0].id
  role_definition_name = "EventGrid Data Sender"
  principal_id         = var.defender_publisher_principal_object_id
  lifecycle {
    precondition {
      condition     = can(regex("^[0-9a-fA-F-]{36}$", var.defender_publisher_principal_object_id))
      error_message = "BLOCKED: verified Defender for Storage publisher object ID required before enabling result events."
    }
  }
}
