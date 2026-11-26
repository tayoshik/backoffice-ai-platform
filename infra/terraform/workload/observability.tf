resource "azurerm_application_insights" "api" {
  name                = format("%s-appinsights", var.prefix)
  location            = local.location
  resource_group_name = local.resource_group_name
  workspace_id        = data.azurerm_log_analytics_workspace.foundation.id
  application_type    = "web"
  tags                = local.common_tags
  depends_on          = [terraform_data.approval_gate]
}

locals {
  diagnostics_target_ids = {
    acr        = azurerm_container_registry.app.id
    servicebus = azurerm_servicebus_namespace.jobs.id
    cosmos     = azurerm_cosmosdb_account.documents.id
    search     = azurerm_search_service.documents.id
    openai     = azurerm_cognitive_account.openai.id
    cognitive  = azurerm_cognitive_account.document_intelligence.id
    web        = azurerm_linux_web_app.web.id
    api        = azurerm_linux_web_app.api.id
  }
}
resource "azurerm_monitor_diagnostic_setting" "workload" {
  for_each                   = local.diagnostics_target_ids
  name                       = format("diag-%s", each.key)
  target_resource_id         = each.value
  log_analytics_workspace_id = data.azurerm_log_analytics_workspace.foundation.id
  enabled_log {
    category_group = "allLogs"
  }
}
