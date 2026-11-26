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
