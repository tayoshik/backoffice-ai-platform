# ACR pull: three isolated user-assigned identities, no registry admin credential.
resource "azurerm_role_assignment" "web_acr_pull" {
  scope                = azurerm_container_registry.app.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.web.principal_id
}
resource "azurerm_role_assignment" "api_acr_pull" {
  scope                = azurerm_container_registry.app.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.api.principal_id
}
resource "azurerm_role_assignment" "worker_acr_pull" {
  scope                = azurerm_container_registry.app.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}
resource "azurerm_role_assignment" "api_blob_contributor" {
  scope                = azurerm_storage_container.quarantine.resource_manager_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.api.principal_id
}
resource "azurerm_role_assignment" "worker_blob_reader" {
  scope                = azurerm_storage_container.quarantine.resource_manager_id
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}
resource "azurerm_role_assignment" "api_servicebus_sender" {
  scope                = azurerm_servicebus_queue.document_jobs.id
  role_definition_name = "Azure Service Bus Data Sender"
  principal_id         = azurerm_user_assigned_identity.api.principal_id
}
resource "azurerm_role_assignment" "worker_servicebus_receiver" {
  scope                = azurerm_servicebus_queue.document_jobs.id
  role_definition_name = "Azure Service Bus Data Receiver"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}
resource "azurerm_role_assignment" "worker_servicebus_sender" {
  scope                = azurerm_servicebus_queue.document_jobs.id
  role_definition_name = "Azure Service Bus Data Sender"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}

# Cosmos DB built-in SQL data contributor; NOT an Azure management-plane Owner grant.
locals {
  cosmos_data_contributor_role_id = format("%s/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002", azurerm_cosmosdb_account.documents.id)
}
resource "azurerm_cosmosdb_sql_role_assignment" "api" {
  resource_group_name = local.resource_group_name
  account_name        = azurerm_cosmosdb_account.documents.name
  role_definition_id  = local.cosmos_data_contributor_role_id
  principal_id        = azurerm_user_assigned_identity.api.principal_id
  scope               = azurerm_cosmosdb_account.documents.id
}
resource "azurerm_cosmosdb_sql_role_assignment" "worker" {
  resource_group_name = local.resource_group_name
  account_name        = azurerm_cosmosdb_account.documents.name
  role_definition_id  = local.cosmos_data_contributor_role_id
  principal_id        = azurerm_user_assigned_identity.worker.principal_id
  scope               = azurerm_cosmosdb_account.documents.id
}
resource "azurerm_role_assignment" "api_search_reader" {
  scope                = azurerm_search_service.documents.id
  role_definition_name = "Search Index Data Reader"
  principal_id         = azurerm_user_assigned_identity.api.principal_id
}
resource "azurerm_role_assignment" "worker_search_contributor" {
  scope                = azurerm_search_service.documents.id
  role_definition_name = "Search Index Data Contributor"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}
resource "azurerm_role_assignment" "worker_openai" {
  scope                = azurerm_cognitive_account.openai.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}
resource "azurerm_role_assignment" "worker_document_intelligence" {
  scope                = azurerm_cognitive_account.document_intelligence.id
  role_definition_name = "Cognitive Services User"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}
resource "azurerm_role_assignment" "gateway_keyvault_certificate" {
  count                = var.enable_private_gateway ? 1 : 0
  scope                = data.azurerm_key_vault.documents.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.gateway[0].principal_id
}

resource "azurerm_role_assignment" "worker_processed_writer" {
  scope                = azurerm_storage_container.processed.resource_manager_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
}
