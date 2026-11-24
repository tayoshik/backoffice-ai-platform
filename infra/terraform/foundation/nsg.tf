# Opt-in NSGs for four workload subnets only.
# AzureFirewallSubnet must not have an NSG association.

locals {
  nsg_subnet_ids = {
    app_gateway       = azurerm_subnet.app_gateway.id
    app_integration   = azurerm_subnet.app_integration.id
    private_endpoints = azurerm_subnet.private_endpoints.id
    container_apps    = azurerm_subnet.container_apps.id
  }

  nsg_association_targets = var.enable_subnet_nsgs ? {
    for key, id in local.nsg_subnet_ids : key => id
    if key != "app_gateway" || var.enable_appgw_nsg_association
  } : {}
}

resource "azurerm_network_security_group" "workload" {
  for_each            = var.enable_subnet_nsgs ? local.nsg_subnet_ids : {}
  name                = "${var.nsg_name_prefix}-${replace(each.key, "_", "-")}"
  location            = azurerm_resource_group.foundation.location
  resource_group_name = azurerm_resource_group.foundation.name
  tags                = local.common_tags
}

resource "azurerm_network_security_rule" "reviewed" {
  for_each                    = var.enable_subnet_nsgs ? var.approved_nsg_rules : {}
  name                        = each.key
  priority                    = each.value.priority
  direction                   = each.value.direction
  access                      = each.value.access
  protocol                    = each.value.protocol
  source_port_range           = each.value.source_port_range
  destination_port_range      = each.value.destination_port_range
  source_address_prefix       = each.value.source_address_prefix
  destination_address_prefix  = each.value.destination_address_prefix
  resource_group_name         = azurerm_resource_group.foundation.name
  network_security_group_name = azurerm_network_security_group.workload[each.value.subnet_key].name
}

resource "azurerm_subnet_network_security_group_association" "workload" {
  for_each                  = local.nsg_association_targets
  subnet_id                 = each.value
  network_security_group_id = azurerm_network_security_group.workload[each.key].id

  lifecycle {
    precondition {
      condition = length([
        for name, rule in var.approved_nsg_rules : name
        if rule.subnet_key == each.key
      ]) > 0
      error_message = "At least one reviewed custom rule is required for each associated NSG."
    }
    precondition {
      condition     = each.key != "app_gateway" || var.appgw_isolation_reviewed
      error_message = "Application Gateway NSG association requires confirmation of its networking mode and required flows."
    }
  }
}
