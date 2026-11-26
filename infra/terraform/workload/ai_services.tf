resource "azurerm_cognitive_account" "openai" {
  name                          = format("%s-openai", var.prefix)
  location                      = local.location
  resource_group_name           = local.resource_group_name
  kind                          = "OpenAI"
  sku_name                      = "S0"
  custom_subdomain_name         = format("%s-openai", var.prefix)
  public_network_access_enabled = false
  local_auth_enabled            = false
  tags                          = local.common_tags
  depends_on                    = [terraform_data.approval_gate]
}

resource "azurerm_cognitive_deployment" "summarizer" {
  name                 = var.openai_deployment_name
  cognitive_account_id = azurerm_cognitive_account.openai.id
  model {
    format  = "OpenAI"
    name    = var.openai_model_name
    version = var.openai_model_version
  }
  sku {
    name     = "Standard"
    capacity = var.openai_capacity
  }
}

resource "azurerm_cognitive_account" "document_intelligence" {
  name                          = format("%s-docintel", var.prefix)
  location                      = local.location
  resource_group_name           = local.resource_group_name
  kind                          = "FormRecognizer"
  sku_name                      = "S0"
  custom_subdomain_name         = format("%s-docintel", var.prefix)
  public_network_access_enabled = false
  local_auth_enabled            = false
  tags                          = local.common_tags
  depends_on                    = [terraform_data.approval_gate]
}
