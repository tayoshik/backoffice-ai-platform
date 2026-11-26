# Optional private-only WAF_v2 ingress. Requires regional feature registration,
# reviewed routing, approved Key Vault certificate and IPAM/resolver validation.
resource "azurerm_web_application_firewall_policy" "private" {
  count               = var.enable_private_gateway ? 1 : 0
  name                = format("%s-waf", var.prefix)
  resource_group_name = local.resource_group_name
  location            = local.location
  policy_settings {
    enabled            = true
    mode               = "Prevention"
    request_body_check = true
  }
  managed_rules {
    managed_rule_set {
      type    = "Microsoft_DefaultRuleSet"
      version = "2.1"
    }
  }
  tags       = local.common_tags
  depends_on = [terraform_data.approval_gate]
}

resource "azurerm_application_gateway" "private" {
  count               = var.enable_private_gateway ? 1 : 0
  name                = format("%s-appgw", var.prefix)
  resource_group_name = local.resource_group_name
  location            = local.location
  firewall_policy_id  = azurerm_web_application_firewall_policy.private[0].id
  tags                = local.common_tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.gateway[0].id]
  }
  sku {
    name     = "WAF_v2"
    tier     = "WAF_v2"
    capacity = 2
  }
  gateway_ip_configuration {
    name      = "gateway-ip"
    subnet_id = data.azurerm_subnet.gateway.id
  }
  frontend_ip_configuration {
    name                          = "private-ip"
    subnet_id                     = data.azurerm_subnet.gateway.id
    private_ip_address_allocation = "Static"
    private_ip_address            = var.gateway_private_ip
  }
  frontend_port {
    name = "https-port"
    port = 443
  }
  ssl_certificate {
    name                = "approved-certificate"
    key_vault_secret_id = var.gateway_certificate_secret_id
  }
  backend_address_pool {
    name  = "web-pool"
    fqdns = [azurerm_linux_web_app.web.default_hostname]
  }
  backend_address_pool {
    name  = "api-pool"
    fqdns = [azurerm_linux_web_app.api.default_hostname]
  }
  backend_http_settings {
    name                                = "web-https"
    cookie_based_affinity               = "Disabled"
    protocol                            = "Https"
    port                                = 443
    pick_host_name_from_backend_address = true
    request_timeout                     = 30
  }
  backend_http_settings {
    name                                = "api-https"
    cookie_based_affinity               = "Disabled"
    protocol                            = "Https"
    port                                = 443
    pick_host_name_from_backend_address = true
    request_timeout                     = 30
  }
  http_listener {
    name                           = "https-listener"
    frontend_ip_configuration_name = "private-ip"
    frontend_port_name             = "https-port"
    protocol                       = "Https"
    ssl_certificate_name           = "approved-certificate"
  }
  url_path_map {
    name                               = "application-routes"
    default_backend_address_pool_name  = "web-pool"
    default_backend_http_settings_name = "web-https"
    path_rule {
      name                       = "api-path"
      paths                      = ["/api/*"]
      backend_address_pool_name  = "api-pool"
      backend_http_settings_name = "api-https"
    }
  }
  request_routing_rule {
    name               = "https-routing"
    rule_type          = "PathBasedRouting"
    http_listener_name = "https-listener"
    url_path_map_name  = "application-routes"
    priority           = 100
  }
  lifecycle {
    precondition {
      condition = (
        can(cidrhost(format("%s/32", var.gateway_private_ip), 0)) &&
        startswith(var.gateway_certificate_secret_id, "https://") &&
        strcontains(var.gateway_certificate_secret_id, "/secrets/")
      )
      error_message = "Private App Gateway requires IPAM-approved private IP and a versionless Key Vault certificate secret URI."
    }
  }
  depends_on = [
    azurerm_role_assignment.gateway_keyvault_certificate,
    azurerm_private_endpoint.workload
  ]
}
