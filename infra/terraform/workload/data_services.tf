resource "azurerm_container_registry" "app" {
  name                          = format("%sacr", var.prefix)
  resource_group_name           = local.resource_group_name
  location                      = local.location
  sku                           = "Premium"
  admin_enabled                 = false
  public_network_access_enabled = false
  tags                          = local.common_tags
  depends_on                    = [terraform_data.approval_gate]
}

resource "azurerm_servicebus_namespace" "jobs" {
  name                          = format("%s-sb", var.prefix)
  location                      = local.location
  resource_group_name           = local.resource_group_name
  sku                           = "Premium"
  capacity                      = 1
  # Private-only default. A reviewed Event Grid scan delivery exception uses
  # selected trusted Microsoft services; default firewall action remains Deny.
  public_network_access_enabled = var.enable_defender_event_delivery
  local_auth_enabled            = false
  minimum_tls_version           = "1.2"
  network_rule_set {
    default_action                = "Deny"
    public_network_access_enabled = var.enable_defender_event_delivery
    trusted_services_allowed      = var.enable_defender_event_delivery
  }

  lifecycle {
    precondition {
      condition     = !var.enable_defender_event_delivery || (var.eventgrid_servicebus_exception_approved && var.defender_public_topic_exception_approved)
      error_message = "BLOCKED: Event Grid scan delivery requires independently approved Service Bus trusted-services and Event Grid public-topic exceptions."
    }
  }
  tags                          = local.common_tags
  depends_on                    = [terraform_data.approval_gate]
}

resource "azurerm_servicebus_queue" "document_jobs" {
  name                                    = "document-jobs"
  namespace_id                            = azurerm_servicebus_namespace.jobs.id
  max_delivery_count                      = 10
  lock_duration                           = "PT1M"
  default_message_ttl                     = "P14D"
  dead_lettering_on_message_expiration    = true
  requires_duplicate_detection            = true
  duplicate_detection_history_time_window = "P7D"
}

resource "azurerm_cosmosdb_account" "documents" {
  name                          = format("%s-cosmos", var.prefix)
  location                      = local.location
  resource_group_name           = local.resource_group_name
  offer_type                    = "Standard"
  kind                          = "GlobalDocumentDB"
  public_network_access_enabled = false
  local_authentication_disabled = true
  automatic_failover_enabled    = false
  tags                          = local.common_tags

  consistency_policy {
    consistency_level = "Session"
  }
  geo_location {
    location          = local.location
    failover_priority = 0
  }
  backup {
    type                = "Periodic"
    interval_in_minutes = 240
    retention_in_hours  = 48
  }
  depends_on = [terraform_data.approval_gate]
}

resource "azurerm_cosmosdb_sql_database" "application" {
  name                = "backoffice"
  resource_group_name = local.resource_group_name
  account_name        = azurerm_cosmosdb_account.documents.name
  throughput          = 400
}

# Transactional Batch atomicity applies within one logical partition of ONE container.
# Document + Outbox records must carry exactly the same application-generated partitionKey.
resource "azurerm_cosmosdb_sql_container" "document_outbox" {
  name                = "document-outbox"
  resource_group_name = local.resource_group_name
  account_name        = azurerm_cosmosdb_account.documents.name
  database_name       = azurerm_cosmosdb_sql_database.application.name
  partition_key_paths = ["/partitionKey"]
  partition_key_kind  = "Hash"
  default_ttl         = -1
  indexing_policy {
    indexing_mode = "consistent"
    included_path {
      path = "/*"
    }
    excluded_path {
      path = "/\"_etag\"/?"
    }
  }
}

resource "azurerm_search_service" "documents" {
  name                          = format("%s-search", var.prefix)
  resource_group_name           = local.resource_group_name
  location                      = local.location
  sku                           = "standard"
  replica_count                 = 1
  partition_count               = 1
  public_network_access_enabled = false
  local_authentication_enabled  = false
  tags                          = local.common_tags
  depends_on                    = [terraform_data.approval_gate]
}

resource "azurerm_security_center_storage_defender" "documents" {
  count                                       = var.enable_storage_defender ? 1 : 0
  storage_account_id                          = data.azurerm_storage_account.documents.id
  malware_scanning_on_upload_enabled          = true
  malware_scanning_on_upload_cap_gb_per_month = var.defender_scan_cap_gb
  sensitive_data_discovery_enabled            = false
  scan_results_event_grid_topic_id            = var.enable_defender_event_delivery ? azurerm_eventgrid_topic.scan_results[0].id : null
  depends_on = [
    terraform_data.approval_gate,
    azurerm_role_assignment.defender_eventgrid_sender
  ]
}
