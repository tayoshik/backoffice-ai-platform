resource "azurerm_user_assigned_identity" "web" {
  name                = format("%s-web-mi", var.prefix)
  location            = local.location
  resource_group_name = local.resource_group_name
  tags                = local.common_tags
  depends_on          = [terraform_data.approval_gate]
}
resource "azurerm_user_assigned_identity" "api" {
  name                = format("%s-api-mi", var.prefix)
  location            = local.location
  resource_group_name = local.resource_group_name
  tags                = local.common_tags
  depends_on          = [terraform_data.approval_gate]
}
resource "azurerm_user_assigned_identity" "worker" {
  name                = format("%s-worker-mi", var.prefix)
  location            = local.location
  resource_group_name = local.resource_group_name
  tags                = local.common_tags
  depends_on          = [terraform_data.approval_gate]
}
resource "azurerm_user_assigned_identity" "gateway" {
  count               = var.enable_private_gateway ? 1 : 0
  name                = format("%s-gateway-mi", var.prefix)
  location            = local.location
  resource_group_name = local.resource_group_name
  tags                = local.common_tags
  depends_on          = [terraform_data.approval_gate]
}
