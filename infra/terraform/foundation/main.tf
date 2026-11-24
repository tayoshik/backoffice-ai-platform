# Phase 1: foundation only. This does NOT deploy App Gateway, PEs, apps or AI.
# It does not constitute a closed/private workload on its own.

locals {
  common_tags = merge({
    application = "backoffice-ai"
    lifecycle   = "design-candidate"
    managed_by  = "terraform"
  }, var.tags)
}

resource "azurerm_resource_group" "foundation" {
  name     = var.resource_group_name
  location = var.location
  tags     = local.common_tags

  lifecycle {
    precondition {
      condition     = length(trimspace(var.approval_reference)) >= 8
      error_message = "An approved change reference (8+ characters) is required to plan/apply."
    }
  }
}

resource "azurerm_virtual_network" "workload" {
  name                = var.vnet_name
  location            = azurerm_resource_group.foundation.location
  resource_group_name = azurerm_resource_group.foundation.name
  address_space       = [var.vnet_cidr]
  tags                = local.common_tags
}

resource "azurerm_subnet" "app_gateway" {
  name                 = "snet-appgw"
  resource_group_name  = azurerm_resource_group.foundation.name
  virtual_network_name = azurerm_virtual_network.workload.name
  address_prefixes     = [var.subnet_appgw_cidr]
}

resource "azurerm_subnet" "app_integration" {
  name                 = "snet-app-integration"
  resource_group_name  = azurerm_resource_group.foundation.name
  virtual_network_name = azurerm_virtual_network.workload.name
  address_prefixes     = [var.subnet_app_integration_cidr]

  delegation {
    name = "app-service-delegation"

    service_delegation {
      name    = "Microsoft.Web/serverFarms"
      actions = ["Microsoft.Network/virtualNetworks/subnets/action"]
    }
  }
}

resource "azurerm_subnet" "private_endpoints" {
  name                 = "snet-private-endpoints"
  resource_group_name  = azurerm_resource_group.foundation.name
  virtual_network_name = azurerm_virtual_network.workload.name
  address_prefixes     = [var.subnet_private_endpoints_cidr]

  # Explicit network policy will be set alongside approved PE/NSG design.
}

resource "azurerm_subnet" "container_apps" {
  name                 = "snet-container-apps"
  resource_group_name  = azurerm_resource_group.foundation.name
  virtual_network_name = azurerm_virtual_network.workload.name
  address_prefixes     = [var.subnet_container_apps_cidr]

  delegation {
    name = "container-apps-delegation"

    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}
