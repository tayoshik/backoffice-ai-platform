# Workspace and diagnostic logs. Subscription-wide Defender/Policy are separate.
resource "azurerm_log_analytics_workspace" "security" {
  count                           = var.enable_security_monitoring ? 1 : 0
  name                            = var.security_workspace_name
  location                        = azurerm_resource_group.foundation.location
  resource_group_name             = azurerm_resource_group.foundation.name
  sku                             = "PerGB2018"
  allow_resource_only_permissions = false
  local_authentication_enabled    = false
  retention_in_days               = 365
  daily_quota_gb                  = -1
  tags                            = local.common_tags
}

resource "azurerm_monitor_diagnostic_setting" "firewall" {
  count                          = var.enable_security_monitoring && var.enable_azure_firewall ? 1 : 0
  name                           = "diag-azure-firewall"
  target_resource_id             = azurerm_firewall.egress[0].id
  log_analytics_workspace_id     = azurerm_log_analytics_workspace.security[0].id
  log_analytics_destination_type = "Dedicated"

  enabled_log {
    category_group = "allLogs"
  }
}

resource "azurerm_monitor_diagnostic_setting" "key_vault" {
  count                      = var.enable_security_monitoring && var.enable_secure_data_services ? 1 : 0
  name                       = "diag-key-vault-audit"
  target_resource_id         = azurerm_key_vault.documents[0].id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.security[0].id

  enabled_log {
    category = "AuditEvent"
  }
}

resource "azurerm_monitor_diagnostic_setting" "storage_blob" {
  count                      = var.enable_security_monitoring && var.enable_secure_data_services ? 1 : 0
  name                       = "diag-storage-blob-data"
  target_resource_id         = format("%s/blobServices/default", azurerm_storage_account.documents[0].id)
  log_analytics_workspace_id = azurerm_log_analytics_workspace.security[0].id

  enabled_log {
    category = "StorageRead"
  }
  enabled_log {
    category = "StorageWrite"
  }
  enabled_log {
    category = "StorageDelete"
  }
}
