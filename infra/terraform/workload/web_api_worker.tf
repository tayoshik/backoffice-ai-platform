resource "azurerm_service_plan" "web" {
  name                = format("%s-linux-plan", var.prefix)
  resource_group_name = local.resource_group_name
  location            = local.location
  os_type             = "Linux"
  sku_name            = "P1v3"
  tags                = local.common_tags
  depends_on          = [terraform_data.approval_gate]
}

resource "azurerm_linux_web_app" "web" {
  name                                           = format("%s-web", var.prefix)
  resource_group_name                            = local.resource_group_name
  location                                       = local.location
  service_plan_id                                = azurerm_service_plan.web.id
  https_only                                     = true
  ftp_publish_basic_authentication_enabled       = false
  webdeploy_publish_basic_authentication_enabled = false
  vnet_image_pull_enabled                        = true
  public_network_access_enabled                  = false
  virtual_network_subnet_id                      = data.azurerm_subnet.integration.id
  client_affinity_enabled                        = false
  tags                                           = local.common_tags

  # User journey: anonymous browser -> Entra sign-in -> Web session.
  # Real authorization (roles, departments, document ACL) stays in API code.
  auth_settings_v2 {
    auth_enabled           = true
    require_authentication = true
    require_https          = true
    unauthenticated_action = "RedirectToLoginPage"
    default_provider       = "azureactivedirectory"

    active_directory_v2 {
      client_id                  = var.web_app_registration_client_id
      tenant_auth_endpoint       = format("https://login.microsoftonline.com/%s/v2.0/", var.entra_tenant_id)
      client_secret_setting_name = "OVERRIDE_USE_MI_FIC_ASSERTION_CLIENTID"
      # User-delegated API scope; service-principal-only tokens are not user tokens.
      login_parameters = {
        scope = format("openid profile %s", var.api_delegated_scope)
      }
    }
    login {
      token_store_enabled = true
    }
  }

  lifecycle {
    precondition {
      condition = (
        var.web_sso_approved &&
        var.web_to_api_delegation_approved &&
        var.web_app_registration_client_id != var.api_app_registration_client_id &&
        contains(var.allowed_api_client_app_ids, var.web_app_registration_client_id) &&
        contains(var.api_token_audiences, var.api_application_id_uri) &&
        var.api_delegated_scope == format("%s/user_impersonation", var.api_application_id_uri)
      )
      error_message = "BLOCKED: Web FIC, delegation approval, scope, token storage policy and approved API client/audience must be independently verified."
    }
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.web.id]
  }
  site_config {
    always_on                                     = true
    ftps_state                                    = "Disabled"
    vnet_route_all_enabled                        = true
    container_registry_use_managed_identity       = true
    container_registry_managed_identity_client_id = azurerm_user_assigned_identity.web.client_id
    application_stack {
      docker_image_name   = var.web_image
      docker_registry_url = format("https://%s", azurerm_container_registry.app.login_server)
    }
  }
  app_settings = {
    WEBSITES_PORT                          = "8080"
    WEBSITE_PULL_IMAGE_OVER_VNET           = "true"
    WEBSITES_ENABLE_APP_SERVICE_STORAGE    = "false"
    API_PRIVATE_FQDN                       = azurerm_linux_web_app.api.default_hostname
    API_RESOURCE_SCOPE                     = var.api_delegated_scope
    OVERRIDE_USE_MI_FIC_ASSERTION_CLIENTID = azurerm_user_assigned_identity.web.client_id
    APPLICATIONINSIGHTS_CONNECTION_STRING  = azurerm_application_insights.api.connection_string
  }
  depends_on = [azurerm_role_assignment.web_acr_pull, azurerm_private_endpoint.acr, terraform_data.foundation_contract]
}

resource "azurerm_linux_web_app" "api" {
  name                                           = format("%s-api", var.prefix)
  resource_group_name                            = local.resource_group_name
  location                                       = local.location
  service_plan_id                                = azurerm_service_plan.web.id
  https_only                                     = true
  ftp_publish_basic_authentication_enabled       = false
  webdeploy_publish_basic_authentication_enabled = false
  vnet_image_pull_enabled                        = true
  public_network_access_enabled                  = false
  virtual_network_subnet_id                      = data.azurerm_subnet.integration.id
  client_affinity_enabled                        = false
  tags                                           = local.common_tags

  # API contract: explicit Entra bearer validation before any application route.
  # Department/role authorizations remain application-owned and formally OPEN.
  auth_settings_v2 {
    auth_enabled           = true
    require_authentication = true
    require_https          = true
    unauthenticated_action = "Return401"
    active_directory_v2 {
      client_id                       = var.api_app_registration_client_id
      tenant_auth_endpoint            = format("https://login.microsoftonline.com/%s/v2.0/", var.entra_tenant_id)
      allowed_audiences               = var.api_token_audiences
      jwt_allowed_client_applications = var.allowed_api_client_app_ids
    }
    login {
      token_store_enabled = false
    }
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.api.id]
  }
  site_config {
    always_on                                     = true
    ftps_state                                    = "Disabled"
    vnet_route_all_enabled                        = true
    container_registry_use_managed_identity       = true
    container_registry_managed_identity_client_id = azurerm_user_assigned_identity.api.client_id
    application_stack {
      docker_image_name   = var.api_image
      docker_registry_url = format("https://%s", azurerm_container_registry.app.login_server)
    }
  }
  app_settings = {
    WEBSITES_PORT                         = "8080"
    WEBSITE_PULL_IMAGE_OVER_VNET          = "true"
    WEBSITES_ENABLE_APP_SERVICE_STORAGE   = "false"
    AZURE_CLIENT_ID                       = azurerm_user_assigned_identity.api.client_id
    COSMOS_ENDPOINT                       = azurerm_cosmosdb_account.documents.endpoint
    COSMOS_DATABASE                       = azurerm_cosmosdb_sql_database.application.name
    COSMOS_CONTAINER                      = azurerm_cosmosdb_sql_container.document_outbox.name
    SERVICEBUS_NAMESPACE                  = azurerm_servicebus_namespace.jobs.name
    SERVICEBUS_QUEUE                      = azurerm_servicebus_queue.document_jobs.name
    SEARCH_ENDPOINT                       = format("https://%s.search.windows.net", azurerm_search_service.documents.name)
    BLOB_ENDPOINT                         = data.azurerm_storage_account.documents.primary_blob_endpoint
    QUARANTINE_CONTAINER                  = azurerm_storage_container.quarantine.name
    PROCESSED_CONTAINER                   = azurerm_storage_container.processed.name
    APPLICATIONINSIGHTS_CONNECTION_STRING = azurerm_application_insights.api.connection_string
  }
  depends_on = [azurerm_role_assignment.api_acr_pull, azurerm_private_endpoint.acr, terraform_data.foundation_contract]
}

resource "azurerm_container_app_environment" "worker" {
  name                           = format("%s-cae", var.prefix)
  location                       = local.location
  resource_group_name            = local.resource_group_name
  log_analytics_workspace_id     = data.azurerm_log_analytics_workspace.foundation.id
  infrastructure_subnet_id       = data.azurerm_subnet.container_apps.id
  internal_load_balancer_enabled = true
  tags                           = local.common_tags
  depends_on                     = [terraform_data.approval_gate, terraform_data.foundation_contract]
}

# Continuous queue receiver: the application code polls Service Bus via MI.
# This is NOT a declarative KEDA queue-triggered job, and no job Red/Green is claimed.
resource "azurerm_container_app" "worker" {
  name                         = format("%s-worker", var.prefix)
  container_app_environment_id = azurerm_container_app_environment.worker.id
  resource_group_name          = local.resource_group_name
  revision_mode                = "Single"
  tags                         = local.common_tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.worker.id]
  }
  registry {
    server   = azurerm_container_registry.app.login_server
    identity = azurerm_user_assigned_identity.worker.id
  }
  template {
    min_replicas = 1
    max_replicas = 2

    container {
      name   = "worker"
      image  = format("%s/%s", azurerm_container_registry.app.login_server, var.worker_image)
      cpu    = 0.5
      memory = "1Gi"
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.worker.client_id
      }
      env {
        name  = "SERVICEBUS_FQDN"
        value = format("%s.servicebus.windows.net", azurerm_servicebus_namespace.jobs.name)
      }
      env {
        name  = "SERVICEBUS_QUEUE"
        value = azurerm_servicebus_queue.document_jobs.name
      }
      env {
        name  = "QUARANTINE_CONTAINER"
        value = azurerm_storage_container.quarantine.name
      }
      env {
        name  = "PROCESSED_CONTAINER"
        value = azurerm_storage_container.processed.name
      }
      env {
        name  = "SERVICEBUS_SCAN_QUEUE"
        value = azurerm_servicebus_queue.scan_results.name
      }
      env {
        name  = "COSMOS_ENDPOINT"
        value = azurerm_cosmosdb_account.documents.endpoint
      }
      env {
        name  = "COSMOS_DATABASE"
        value = azurerm_cosmosdb_sql_database.application.name
      }
      env {
        name  = "COSMOS_CONTAINER"
        value = azurerm_cosmosdb_sql_container.document_outbox.name
      }
      env {
        name  = "BLOB_ENDPOINT"
        value = data.azurerm_storage_account.documents.primary_blob_endpoint
      }
      env {
        name  = "OPENAI_DEPLOYMENT"
        value = azurerm_cognitive_deployment.summarizer.name
      }
      env {
        name  = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        value = azurerm_application_insights.api.connection_string
      }
      env {
        name  = "SEARCH_ENDPOINT"
        value = format("https://%s.search.windows.net", azurerm_search_service.documents.name)
      }
      env {
        name  = "OPENAI_ENDPOINT"
        value = azurerm_cognitive_account.openai.endpoint
      }
      env {
        name  = "DOCINTEL_ENDPOINT"
        value = azurerm_cognitive_account.document_intelligence.endpoint
      }
    }
  }

  # Fail closed: no Worker rollout before scan events are fully configured.
  # A passing Terraform precondition does not verify real scan authenticity.
  lifecycle {
    precondition {
      condition = (
        var.enable_storage_defender &&
        var.enable_defender_event_delivery &&
        var.enable_queue_alerts &&
        var.ops_alert_routing_approved &&
        length(trimspace(var.ops_action_group_id)) > 40 &&
        var.defender_public_topic_exception_approved &&
        var.eventgrid_servicebus_exception_approved &&
        can(regex("^[0-9a-fA-F-]{36}$", var.defender_publisher_principal_object_id))
      )
      error_message = "BLOCKED: Worker requires approved Defender scan event chain and verified publisher identity."
    }
  }
  depends_on = [
    azurerm_role_assignment.worker_acr_pull,
    azurerm_private_endpoint.acr,
    azurerm_security_center_storage_defender.documents,
    azurerm_eventgrid_event_subscription.scan_result_delivery,
    azurerm_monitor_metric_alert.document_jobs_dlq,
    azurerm_monitor_metric_alert.scan_results_dlq,
    terraform_data.foundation_contract
  ]
}
