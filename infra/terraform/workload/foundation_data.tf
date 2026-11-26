data "azurerm_resource_group" "foundation" {
  name = var.foundation_resource_group_name
}
data "azurerm_virtual_network" "foundation" {
  name                = var.foundation_vnet_name
  resource_group_name = data.azurerm_resource_group.foundation.name
}
data "azurerm_subnet" "integration" {
  name                 = var.foundation_app_integration_subnet_name
  virtual_network_name = data.azurerm_virtual_network.foundation.name
  resource_group_name  = data.azurerm_resource_group.foundation.name
}
data "azurerm_subnet" "private_endpoints" {
  name                 = var.foundation_private_endpoint_subnet_name
  virtual_network_name = data.azurerm_virtual_network.foundation.name
  resource_group_name  = data.azurerm_resource_group.foundation.name
}
data "azurerm_subnet" "container_apps" {
  name                 = var.foundation_container_apps_subnet_name
  virtual_network_name = data.azurerm_virtual_network.foundation.name
  resource_group_name  = data.azurerm_resource_group.foundation.name
}
data "azurerm_subnet" "gateway" {
  name                 = var.foundation_gateway_subnet_name
  virtual_network_name = data.azurerm_virtual_network.foundation.name
  resource_group_name  = data.azurerm_resource_group.foundation.name
}
data "azurerm_log_analytics_workspace" "foundation" {
  name                = var.foundation_log_analytics_name
  resource_group_name = data.azurerm_resource_group.foundation.name
}
data "azurerm_storage_account" "documents" {
  name                = var.foundation_storage_account_name
  resource_group_name = data.azurerm_resource_group.foundation.name
}
data "azurerm_key_vault" "documents" {
  name                = var.foundation_key_vault_name
  resource_group_name = data.azurerm_resource_group.foundation.name
}
locals {
  resource_group_name = data.azurerm_resource_group.foundation.name
  location            = data.azurerm_resource_group.foundation.location
  common_tags = merge({
    application = "backoffice-ai"
    environment = "nonproduction"
    managed_by  = "terraform"
    status      = "approval-gated"
  }, var.tags)
}
resource "terraform_data" "approval_gate" {
  input = { change_reference = var.approval_reference }
  lifecycle {
    precondition {
      condition = (
        var.environment_approved &&
        var.actor_tdd_step2_approved &&
        var.private_dns_approved &&
        length(trimspace(var.approval_reference)) >= 8
      )
      error_message = "BLOCKED: authoritative nonproduction, Step2 and DNS approval required."
    }
  }
}

# T109: deployed Foundation subnet checks. AzureRM 4.81.0 data.azurerm_subnet
# exposes address_prefixes, NSG ID, and route_table_id but NOT delegation.
# An independently authorized ARM read-only inspection must verify actual
# subnet delegation, egress route next hop and firewall configuration.
resource "terraform_data" "foundation_contract" {
  input = {
    integration_subnet_id = data.azurerm_subnet.integration.id
    container_subnet_id   = data.azurerm_subnet.container_apps.id
    change_reference      = var.approval_reference
  }
  lifecycle {
    precondition {
      condition = (
        length(distinct([
          data.azurerm_subnet.integration.id,
          data.azurerm_subnet.private_endpoints.id,
          data.azurerm_subnet.container_apps.id,
          data.azurerm_subnet.gateway.id
        ])) == 4
      )
      error_message = "FOUNDATION_SUBNET_REUSE_FORBIDDEN: App, Private Endpoint, Container Apps and Gateway subnet IDs must all differ."
    }
    precondition {
      condition = (
        try(length(trimspace(data.azurerm_subnet.integration.route_table_id)) > 0, false) &&
        try(length(trimspace(data.azurerm_subnet.container_apps.route_table_id)) > 0, false) &&
        data.azurerm_subnet.integration.route_table_id == data.azurerm_subnet.container_apps.route_table_id
      )
      error_message = "FOUNDATION_EGRESS_UDR_MISSING: App integration and Container Apps subnets require the same reviewed route table."
    }
    precondition {
      condition = (
        try(length(trimspace(data.azurerm_subnet.integration.network_security_group_id)) > 0, false) &&
        try(length(trimspace(data.azurerm_subnet.container_apps.network_security_group_id)) > 0, false)
      )
      error_message = "FOUNDATION_REVIEWED_NSG_MISSING: both workload subnets require reviewed NSG associations."
    }
    precondition {
      condition = (
        length(data.azurerm_subnet.container_apps.address_prefixes) > 0 &&
        alltrue([
          for prefix in data.azurerm_subnet.container_apps.address_prefixes :
          can(tonumber(split("/", prefix)[1])) && tonumber(split("/", prefix)[1]) <= 27
        ])
      )
      error_message = "FOUNDATION_CONTAINER_APPS_IPAM_INVALID: workload-profile Container Apps subnet requires a verified IPv4 /27-or-larger prefix."
    }
  }
  depends_on = [terraform_data.approval_gate]
}
