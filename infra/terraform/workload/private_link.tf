# DNS zone ownership must be approved: these zones must not duplicate hub-managed zones.
locals {
  workload_private_dns_zones = {
    web        = "privatelink.azurewebsites.net"
    acr        = "privatelink.azurecr.io"
    cosmos     = "privatelink.documents.azure.com"
    servicebus = "privatelink.servicebus.windows.net"
    search     = "privatelink.search.windows.net"
    openai     = "privatelink.openai.azure.com"
    cognitive  = "privatelink.cognitiveservices.azure.com"
  }
}
resource "azurerm_private_dns_zone" "workload" {
  for_each            = local.workload_private_dns_zones
  name                = each.value
  resource_group_name = local.resource_group_name
  tags                = local.common_tags
  depends_on          = [terraform_data.foundation_contract]
}
resource "azurerm_private_dns_zone_virtual_network_link" "workload" {
  for_each              = local.workload_private_dns_zones
  name                  = format("%s-%s-link", var.prefix, each.key)
  resource_group_name   = local.resource_group_name
  private_dns_zone_name = azurerm_private_dns_zone.workload[each.key].name
  virtual_network_id    = data.azurerm_virtual_network.foundation.id
  registration_enabled  = false
  tags                  = local.common_tags
}
locals {
  private_endpoint_targets = {
    web = {
      id    = azurerm_linux_web_app.web.id
      group = "sites"
      zone  = "web"
    }
    api = {
      id    = azurerm_linux_web_app.api.id
      group = "sites"
      zone  = "web"
    }
    cosmos = {
      id    = azurerm_cosmosdb_account.documents.id
      group = "Sql"
      zone  = "cosmos"
    }
    servicebus = {
      id    = azurerm_servicebus_namespace.jobs.id
      group = "namespace"
      zone  = "servicebus"
    }
    search = {
      id    = azurerm_search_service.documents.id
      group = "searchService"
      zone  = "search"
    }
    openai = {
      id    = azurerm_cognitive_account.openai.id
      group = "account"
      zone  = "openai"
    }
    cognitive = {
      id    = azurerm_cognitive_account.document_intelligence.id
      group = "account"
      zone  = "cognitive"
    }
  }
}

# Dedicated ACR endpoint prevents a graph cycle: generic endpoints depend
# on Web/API, whereas Web/API must wait for the registry endpoint.
resource "azurerm_private_endpoint" "acr" {
  name                = format("%s-acr-pe", var.prefix)
  location            = local.location
  resource_group_name = local.resource_group_name
  subnet_id           = data.azurerm_subnet.private_endpoints.id
  tags                = local.common_tags

  private_service_connection {
    name                           = format("%s-acr-psc", var.prefix)
    private_connection_resource_id = azurerm_container_registry.app.id
    subresource_names              = ["registry"]
    is_manual_connection           = false
  }
  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.workload["acr"].id]
  }
  depends_on = [azurerm_private_dns_zone_virtual_network_link.workload]
}

resource "azurerm_private_endpoint" "workload" {
  for_each            = local.private_endpoint_targets
  name                = format("%s-%s-pe", var.prefix, each.key)
  location            = local.location
  resource_group_name = local.resource_group_name
  subnet_id           = data.azurerm_subnet.private_endpoints.id
  tags                = local.common_tags

  private_service_connection {
    name                           = format("%s-%s-psc", var.prefix, each.key)
    private_connection_resource_id = each.value.id
    subresource_names              = [each.value.group]
    is_manual_connection           = false
  }
  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.workload[each.value.zone].id]
  }
  depends_on = [azurerm_private_dns_zone_virtual_network_link.workload]
}
