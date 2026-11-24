# Security target: force explicit-approved HTTPS egress via Azure Firewall.
# Private Endpoint traffic is not automatically redirected through this UDR.
resource "azurerm_firewall_policy_rule_collection_group" "approved_egress" {
  count              = var.enable_firewall_egress_routing ? 1 : 0
  name               = "rcg-approved-https-egress"
  firewall_policy_id = azurerm_firewall_policy.egress[0].id
  priority           = 300

  application_rule_collection {
    name     = "approved-https-egress"
    priority = 400
    action   = "Allow"

    rule {
      name              = "allow-reviewed-fqdns"
      source_addresses  = [var.subnet_app_integration_cidr, var.subnet_container_apps_cidr]
      destination_fqdns = var.firewall_approved_fqdns

      protocols {
        type = "Https"
        port = 443
      }
    }
  }

  lifecycle {
    precondition {
      condition     = var.enable_azure_firewall && var.enable_security_monitoring && var.firewall_egress_reviewed && length(var.firewall_approved_fqdns) > 0
      error_message = "Approve Firewall, audit diagnostics, DNS/UDR and non-empty exact FQDN allowlist first."
    }
  }
}

resource "azurerm_route_table" "firewall_egress" {
  count                         = var.enable_firewall_egress_routing ? 1 : 0
  name                          = "rt-backoffice-ai-controlled-egress"
  location                      = azurerm_resource_group.foundation.location
  resource_group_name           = azurerm_resource_group.foundation.name
  bgp_route_propagation_enabled = true
  tags                          = local.common_tags

  route {
    name                   = "default-to-firewall"
    address_prefix         = "0.0.0.0/0"
    next_hop_type          = "VirtualAppliance"
    next_hop_in_ip_address = azurerm_firewall.egress[0].ip_configuration[0].private_ip_address
  }
}

locals {
  controlled_egress_subnets = {
    app_integration = azurerm_subnet.app_integration.id
    container_apps  = azurerm_subnet.container_apps.id
  }
}

resource "azurerm_subnet_route_table_association" "firewall_egress" {
  for_each       = var.enable_firewall_egress_routing ? local.controlled_egress_subnets : {}
  subnet_id      = each.value
  route_table_id = azurerm_route_table.firewall_egress[0].id
}
