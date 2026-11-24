variable "location" {
  description = "Approved Azure region, e.g. japaneast (example is not approved)."
  type        = string

  validation {
    condition     = length(trimspace(var.location)) > 0
    error_message = "location is required."
  }
}

variable "resource_group_name" {
  description = "Approved foundation resource group name."
  type        = string

  validation {
    condition     = length(trimspace(var.resource_group_name)) > 0
    error_message = "resource_group_name is required."
  }
}

variable "vnet_name" {
  description = "Approved workload VNet name."
  type        = string

  validation {
    condition     = length(trimspace(var.vnet_name)) > 0
    error_message = "vnet_name is required."
  }
}

variable "vnet_cidr" {
  description = "Approved IPv4 CIDR of the workload VNet."
  type        = string

  validation {
    condition     = can(cidrnetmask(var.vnet_cidr))
    error_message = "vnet_cidr must be a valid IPv4 CIDR."
  }
}

variable "subnet_appgw_cidr" {
  description = "App Gateway subnet; sizing and feature registrations require review."
  type        = string

  validation {
    condition     = can(cidrnetmask(var.subnet_appgw_cidr))
    error_message = "subnet_appgw_cidr must be a valid IPv4 CIDR."
  }
}

variable "subnet_app_integration_cidr" {
  description = "App Service outbound VNet integration subnet."
  type        = string

  validation {
    condition     = can(cidrnetmask(var.subnet_app_integration_cidr))
    error_message = "subnet_app_integration_cidr must be a valid IPv4 CIDR."
  }
}

variable "subnet_private_endpoints_cidr" {
  description = "Private endpoint subnet; individual PEs are out of scope in phase 1."
  type        = string

  validation {
    condition     = can(cidrnetmask(var.subnet_private_endpoints_cidr))
    error_message = "subnet_private_endpoints_cidr must be a valid IPv4 CIDR."
  }
}

variable "subnet_container_apps_cidr" {
  description = "Subnet reserved for Container Apps workload profiles environment."
  type        = string

  validation {
    condition     = can(cidrnetmask(var.subnet_container_apps_cidr))
    error_message = "subnet_container_apps_cidr must be a valid IPv4 CIDR."
  }
}

variable "approval_reference" {
  description = "Approved change-control record; empty string blocks an authenticated plan/apply."
  type        = string
  default     = ""
}

variable "tags" {
  description = "Public, non-sensitive governance tags only."
  type        = map(string)
  default     = {}
}
