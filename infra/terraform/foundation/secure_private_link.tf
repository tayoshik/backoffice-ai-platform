# Private Link endpoints; corporate/hub DNS forwarding is an external gate.
locals {
  private_service_zones = var.enable_secure_data_services ? {
    blob  = "privatelink.blob.core.windows.net"
    vault = "privatelink.vaultcore.azure.net"
  } : {}
}

resource "azurerm_private_dns_zone" "services" {
  for_each            = local.private_service_zones
  name                = each.value
  resource_group_name = azurerm_resource_group.foundation.name
  tags                = local.common_tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "services" {
  for_each              = local.private_service_zones
  name                  = format("link-backoffice-ai-%s", each.key)
  resource_group_name   = azurerm_resource_group.foundation.name
  private_dns_zone_name = azurerm_private_dns_zone.services[each.key].name
  virtual_network_id    = azurerm_virtual_network.workload.id
  registration_enabled  = false
  tags                  = local.common_tags
}

resource "azurerm_private_endpoint" "storage_blob" {
  count               = var.enable_secure_data_services ? 1 : 0
  name                = format("pe-%s-blob", var.secure_storage_account_name)
  location            = azurerm_resource_group.foundation.location
  resource_group_name = azurerm_resource_group.foundation.name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = local.common_tags

  private_service_connection {
    name                           = "psc-storage-blob"
    private_connection_resource_id = azurerm_storage_account.documents[0].id
    subresource_names              = ["blob"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "zonegroup-blob"
    private_dns_zone_ids = [azurerm_private_dns_zone.services["blob"].id]
  }
}

resource "azurerm_private_endpoint" "vault" {
  count               = var.enable_secure_data_services ? 1 : 0
  name                = format("pe-%s", var.secure_key_vault_name)
  location            = azurerm_resource_group.foundation.location
  resource_group_name = azurerm_resource_group.foundation.name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = local.common_tags

  private_service_connection {
    name                           = "psc-key-vault"
    private_connection_resource_id = azurerm_key_vault.documents[0].id
    subresource_names              = ["vault"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "zonegroup-vault"
    private_dns_zone_ids = [azurerm_private_dns_zone.services["vault"].id]
  }
}
