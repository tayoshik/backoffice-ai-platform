output "resource_group_id" {
  description = "Foundation RG resource ID; populated only after real deployment."
  value       = azurerm_resource_group.foundation.id
}

output "vnet_id" {
  description = "Workload VNet resource ID."
  value       = azurerm_virtual_network.workload.id
}

output "subnet_ids" {
  description = "Four planned subnet resource IDs; not acceptance evidence."
  value = {
    app_gateway       = azurerm_subnet.app_gateway.id
    app_integration   = azurerm_subnet.app_integration.id
    private_endpoints = azurerm_subnet.private_endpoints.id
    container_apps    = azurerm_subnet.container_apps.id
  }
}

output "azure_firewall_id" {
  description = "Azure Firewall ID, or null when disabled. Not proof of deployment."
  value       = try(azurerm_firewall.egress[0].id, null)
}

output "azure_firewall_private_ip" {
  description = "Firewall private IP for a later approved UDR design; null when disabled."
  value       = try(azurerm_firewall.egress[0].ip_configuration[0].private_ip_address, null)
}

output "workload_nsg_ids" {
  description = "Opt-in NSG resource IDs. Empty when NSGs are disabled."
  value       = { for key, nsg in azurerm_network_security_group.workload : key => nsg.id }
}
