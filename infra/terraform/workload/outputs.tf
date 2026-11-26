output "resource_identifiers" {
  description = "Non-secret resource IDs only. Does not establish deployment or acceptance."
  value = {
    web_id                  = azurerm_linux_web_app.web.id
    api_id                  = azurerm_linux_web_app.api.id
    worker_id               = azurerm_container_app.worker.id
    acr_id                  = azurerm_container_registry.app.id
    cosmos_id               = azurerm_cosmosdb_account.documents.id
    outbox_container_id     = azurerm_cosmosdb_sql_container.document_outbox.id
    servicebus_namespace_id = azurerm_servicebus_namespace.jobs.id
    jobs_queue_id           = azurerm_servicebus_queue.document_jobs.id
    scan_queue_id           = azurerm_servicebus_queue.scan_results.id
    search_id               = azurerm_search_service.documents.id
    openai_id               = azurerm_cognitive_account.openai.id
    docintelligence_id      = azurerm_cognitive_account.document_intelligence.id
    application_gateway_id  = try(azurerm_application_gateway.private[0].id, null)
  }
}
output "private_endpoint_ids" {
  description = "Expected private endpoint IDs after an approved apply."
  value       = { for name, pe in azurerm_private_endpoint.workload : name => pe.id }
}
output "defender_scan_event_grid_topic_id" {
  description = "Null unless explicitly approved event delivery is enabled."
  value       = try(azurerm_eventgrid_topic.scan_results[0].id, null)
}

output "acr_private_endpoint_id" {
  description = "Private ACR image pull endpoint, separate from app and data endpoints."
  value       = azurerm_private_endpoint.acr.id
}
