# Opt-in Azure Firewall Standard. This definition performs no deployment by itself.
# The AzureFirewallSubnet is dedicated and must NOT have a subnet NSG.
# No UDR is installed: creating the firewall does not intercept workload traffic.

resource "azurerm_subnet" "azure_firewall" {
  count                = var.enable_azure_firewall ? 1 : 0
  name                 = "AzureFirewallSubnet"
  resource_group_name  = azurerm_resource_group.foundation.name
  virtual_network_name = azurerm_virtual_network.workload.name
  address_prefixes     = [var.firewall_subnet_cidr]
}

resource "azurerm_public_ip" "firewall_egress" {
  count               = var.enable_azure_firewall ? 1 : 0
  name                = "${var.firewall_name}-pip"
  location            = azurerm_resource_group.foundation.location
  resource_group_name = azurerm_resource_group.foundation.name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.common_tags
}

resource "azurerm_firewall_policy" "egress" {
  count                    = var.enable_azure_firewall ? 1 : 0
  name                     = "${var.firewall_name}-policy"
  resource_group_name      = azurerm_resource_group.foundation.name
  location                 = azurerm_resource_group.foundation.location
  sku                      = "Standard"
  threat_intelligence_mode = "Alert"
  tags                     = local.common_tags
}

resource "azurerm_firewall" "egress" {
  count               = var.enable_azure_firewall ? 1 : 0
  name                = var.firewall_name
  location            = azurerm_resource_group.foundation.location
  resource_group_name = azurerm_resource_group.foundation.name
  sku_name            = "AZFW_VNet"
  sku_tier            = "Standard"
  firewall_policy_id  = azurerm_firewall_policy.egress[0].id
  tags                = local.common_tags

  ip_configuration {
    name                 = "primary"
    subnet_id            = azurerm_subnet.azure_firewall[0].id
    public_ip_address_id = azurerm_public_ip.firewall_egress[0].id
  }

  lifecycle {
    precondition {
      condition     = var.firewall_public_ip_approved
      error_message = "Firewall creation requires explicit approval of a Standard public egress IP."
    }
  }
}

# Intentionally absent: firewall rule collection groups, UDRs, DNS proxy and
# diagnostic settings. Design and review these before permitting traffic.
