# Opt-in Azure Firewall Premium with IDPS. This definition performs no deployment by itself.
# The AzureFirewallSubnet is dedicated and must NOT have a subnet NSG.
# UDRs are supplied separately in secure_egress.tf and require review.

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
  sku                      = "Premium"
  threat_intelligence_mode = "Deny"
  tags                     = local.common_tags

  intrusion_detection {
    mode = "Deny"
  }
}

resource "azurerm_firewall" "egress" {
  count               = var.enable_azure_firewall ? 1 : 0
  name                = var.firewall_name
  location            = azurerm_resource_group.foundation.location
  resource_group_name = azurerm_resource_group.foundation.name
  sku_name            = "AZFW_VNet"
  sku_tier            = "Premium"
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
      error_message = "Firewall requires human approval of its Standard public egress IP."
    }
    precondition {
      condition     = var.enable_security_monitoring && var.enable_firewall_egress_routing && var.enable_subnet_nsgs
      error_message = "Premium Firewall requires monitoring, reviewed route controls and workload NSGs."
    }
  }
}

# Secure egress UDRs and FQDN allow rules are defined in secure_egress.tf.
# TLS interception requires separately approved CA certificates and is not enabled.
# DNS proxy and certificate lifecycle remain outside this foundation.
