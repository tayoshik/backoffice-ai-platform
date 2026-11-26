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
