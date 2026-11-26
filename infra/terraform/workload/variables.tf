variable "subscription_id" {
  type = string
  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.subscription_id))
    error_message = "Provide an approved Azure subscription UUID."
  }
}
variable "foundation_resource_group_name" { type = string }
variable "foundation_vnet_name" { type = string }
variable "foundation_log_analytics_name" { type = string }
variable "foundation_storage_account_name" { type = string }
variable "foundation_key_vault_name" { type = string }
variable "foundation_app_integration_subnet_name" {
  type    = string
  default = "snet-app-integration"
}
variable "foundation_private_endpoint_subnet_name" {
  type    = string
  default = "snet-private-endpoints"
}
variable "foundation_container_apps_subnet_name" {
  type    = string
  default = "snet-container-apps"
}
variable "foundation_gateway_subnet_name" {
  type    = string
  default = "snet-appgw"
}
variable "prefix" {
  type = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{4,11}$", var.prefix))
    error_message = "prefix must be 5-12 lowercase letters or digits beginning with a letter."
  }
}
variable "approval_reference" {
  type        = string
  default     = ""
  description = "External authoritative change-control reference; not proof of validity."
}
variable "environment_approved" {
  type    = bool
  default = false
}
variable "actor_tdd_step2_approved" {
  type    = bool
  default = false
}
variable "private_dns_approved" {
  type    = bool
  default = false
}
variable "web_image" {
  type = string
  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.web_image))
    error_message = "web_image must be a pinned ACR repository@sha256:digest."
  }
}
variable "api_image" {
  type = string
  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.api_image))
    error_message = "api_image must be pinned to a digest."
  }
}
variable "worker_image" {
  type = string
  validation {
    condition     = can(regex("@sha256:[0-9a-f]{64}$", var.worker_image))
    error_message = "worker_image must be pinned to a digest."
  }
}
variable "openai_model_name" { type = string }
variable "openai_model_version" { type = string }
variable "openai_deployment_name" { type = string }
variable "openai_capacity" {
  type    = number
  default = 1
  validation {
    condition     = var.openai_capacity >= 1
    error_message = "Model capacity must be positive."
  }
}
variable "enable_private_gateway" {
  type    = bool
  default = false
}
variable "gateway_private_ip" {
  type    = string
  default = ""
}
variable "gateway_certificate_secret_id" {
  type    = string
  default = ""
}
variable "enable_storage_defender" {
  type    = bool
  default = false
}
variable "defender_scan_cap_gb" {
  type    = number
  default = 100
}
variable "tags" {
  type    = map(string)
  default = {}
}

variable "enable_defender_event_delivery" {
  type        = bool
  default     = false
  description = "Opt-in scan results topic delivery; separate public endpoint exception required."
}
variable "defender_public_topic_exception_approved" {
  type        = bool
  default     = false
  description = "Explicit approval that Defender cannot publish to a private-only Event Grid topic."
}

# The publisher is an approved existing Defender for Storage enterprise
# service principal; never infer it from the Event Grid topic's identity.
variable "defender_publisher_principal_object_id" {
  type        = string
  default     = ""
  description = "Verified enterprise tenant object ID for Defender for Storage event publishing."
  validation {
    condition     = var.defender_publisher_principal_object_id == "" || can(regex("^[0-9a-fA-F-]{36}$", var.defender_publisher_principal_object_id))
    error_message = "Provide the verified Defender publisher service principal object UUID."
  }
}

variable "eventgrid_servicebus_exception_approved" {
  type        = bool
  default     = false
  description = "External approval of default-deny public Service Bus surface with trusted Microsoft services bypass."
}

# Externally controlled Entra App Registration / JWT inputs; no demo defaults.
# These do not create an app registration, grant user roles, or authorize a plan.
variable "entra_tenant_id" {
  type        = string
  description = "Approved Entra tenant GUID for API bearer-token validation."
  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.entra_tenant_id))
    error_message = "Supply the verified Entra tenant GUID."
  }
}
variable "api_app_registration_client_id" {
  type        = string
  description = "Verified Entra API application client ID."
  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.api_app_registration_client_id))
    error_message = "Supply the verified Entra API client ID."
  }
}
variable "api_token_audiences" {
  type        = list(string)
  description = "Exact approved JWT aud values of the registered API."
  validation {
    condition     = length(var.api_token_audiences) > 0 && alltrue([for audience in var.api_token_audiences : length(trimspace(audience)) > 0])
    error_message = "Supply at least one explicitly approved API token audience."
  }
}
variable "allowed_api_client_app_ids" {
  type        = list(string)
  description = "Exact approved caller application client GUIDs."
  validation {
    condition     = length(var.allowed_api_client_app_ids) > 0 && alltrue([for id in var.allowed_api_client_app_ids : can(regex("^[0-9a-fA-F-]{36}$", id))])
    error_message = "Supply a nonempty list of approved caller application UUIDs."
  }
}

# The Web UI has a SEPARATE single-tenant Entra confidential app registration.
# The matching Federated Identity Credential (issuer/subject/audience) is
# provisioned and approved outside this Terraform workload root.
variable "web_app_registration_client_id" {
  type        = string
  description = "Approved single-tenant Web UI app registration client ID; must differ from API."
  validation {
    condition     = can(regex("^[0-9a-fA-F-]{36}$", var.web_app_registration_client_id))
    error_message = "Supply a tenant-approved Web app registration UUID."
  }
}

variable "web_sso_approved" {
  type        = bool
  default     = false
  description = "Human review reference only; separate external attestation of Web MI FIC, callback URI and sign-in policy is mandatory."
}

# Entra permissions and admin consent are external, never auto-provisioned here.
variable "api_application_id_uri" {
  type        = string
  description = "Exact approved API Application ID URI (starting with api://)."
  validation {
    condition     = startswith(var.api_application_id_uri, "api://") && length(var.api_application_id_uri) > 6
    error_message = "Supply an approved API Application ID URI."
  }
}
variable "api_delegated_scope" {
  type        = string
  description = "Exact user impersonation scope of the API app registration."
  validation {
    condition     = endswith(var.api_delegated_scope, "/user_impersonation")
    error_message = "Provide approved API user_impersonation scope."
  }
}
variable "web_to_api_delegation_approved" {
  type        = bool
  default     = false
  description = "Human authorization for Web token store and end-user delegation; not self-certifying."
}

# Operations routing is an independently reviewed, existing enterprise
# Azure Monitor Action Group. Do not create an unapproved email or webhook.
variable "enable_queue_alerts" {
  type        = bool
  default     = false
  description = "Enable both queue-specific DLQ alerts after approval."
}
variable "ops_alert_routing_approved" {
  type        = bool
  default     = false
  description = "External review of alert owner, delivery channels and escalation."
}
variable "ops_action_group_id" {
  type        = string
  default     = ""
  description = "Resource Manager ID of the pre-approved Azure Monitor Action Group."
  validation {
    condition     = var.ops_action_group_id == "" || can(regex("^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[^/]+/providers/Microsoft.Insights/actionGroups/[^/]+$", var.ops_action_group_id))
    error_message = "An approved, existing Azure Monitor Action Group ARM resource ID is required."
  }
}
variable "enable_audit_worm" {
  type        = bool
  default     = false
  description = "Opt-in container-scope audit evidence immutability policy."
}
variable "audit_worm_owner_approved" {
  type        = bool
  default     = false
  description = "Verified external evidence owner and retention approval."
}
variable "audit_worm_lock_approved" {
  type        = bool
  default     = false
  description = "Separate irreversible WORM policy lock authorization."
}
variable "audit_retention_days" {
  type        = number
  default     = 30
  description = "Audit container retention; final values follow policy/legal review."
  validation {
    condition     = var.audit_retention_days >= 7 && var.audit_retention_days <= 3650 && floor(var.audit_retention_days) == var.audit_retention_days
    error_message = "Audit retention must be a whole number of days between 7 and 3650."
  }
}
