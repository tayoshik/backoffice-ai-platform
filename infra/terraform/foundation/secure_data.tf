# Private Storage and Key Vault; never deploy from sample names or no monitoring.
resource "azurerm_storage_account" "documents" {
  count                             = var.enable_secure_data_services ? 1 : 0
  name                              = var.secure_storage_account_name
  resource_group_name               = azurerm_resource_group.foundation.name
  location                          = azurerm_resource_group.foundation.location
  account_tier                      = "Standard"
  account_replication_type          = "ZRS"
  account_kind                      = "StorageV2"
  min_tls_version                   = "TLS1_2"
  https_traffic_only_enabled        = true
  public_network_access_enabled     = false
  shared_access_key_enabled         = false
  allow_nested_items_to_be_public   = false
  infrastructure_encryption_enabled = true
  cross_tenant_replication_enabled  = false
  tags                              = local.common_tags

  network_rules {
    default_action = "Deny"
    bypass         = ["None"]
  }

  blob_properties {
    versioning_enabled  = true
    change_feed_enabled = true

    delete_retention_policy {
      days = 30
    }
    container_delete_retention_policy {
      days = 30
    }
  }

  lifecycle {
    precondition {
      condition     = var.enable_security_monitoring && var.private_dns_is_approved && length(var.secure_storage_account_name) >= 3
      error_message = "Private Storage requires audit logging, approved DNS and a globally unique account name."
    }
  }
}

resource "azurerm_key_vault" "documents" {
  count                           = var.enable_secure_data_services ? 1 : 0
  name                            = var.secure_key_vault_name
  location                        = azurerm_resource_group.foundation.location
  resource_group_name             = azurerm_resource_group.foundation.name
  tenant_id                       = var.secure_tenant_id
  sku_name                        = "premium"
  rbac_authorization_enabled      = true
  purge_protection_enabled        = true
  soft_delete_retention_days      = 90
  public_network_access_enabled   = false
  enabled_for_deployment          = false
  enabled_for_disk_encryption     = false
  enabled_for_template_deployment = false
  tags                            = local.common_tags

  network_acls {
    default_action = "Deny"
    bypass         = "None"
  }

  lifecycle {
    precondition {
      condition     = var.enable_security_monitoring && var.private_dns_is_approved && length(var.secure_key_vault_name) >= 3 && length(var.secure_tenant_id) == 36
      error_message = "Private Key Vault requires audit logging, approved DNS and Entra tenant ID."
    }
  }
}
