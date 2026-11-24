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

# All new controls default to OFF; no Azure plan/apply is authorized.

variable "enable_azure_firewall" {
  description = "Opt in to Azure Firewall Standard, its policy, subnet and public egress IP."
  type        = bool
  default     = false
}

variable "firewall_subnet_cidr" {
  description = "IPAM-approved IPv4 /26-or-larger range for dedicated AzureFirewallSubnet; example value must be replaced after review."
  type        = string
  default     = "10.240.3.0/26"

  validation {
    condition = can(cidrnetmask(var.firewall_subnet_cidr)) && can(
      tonumber(split("/", var.firewall_subnet_cidr)[1]) <= 26
    )
    error_message = "firewall_subnet_cidr must be a valid IPv4 /26-or-larger CIDR."
  }
}

variable "firewall_name" {
  description = "Approved Azure Firewall resource name."
  type        = string
  default     = "fw-backoffice-ai-dev"
}

variable "firewall_public_ip_approved" {
  description = "Explicit human approval that the Firewall will allocate a Standard public egress IP."
  type        = bool
  default     = false
}

variable "enable_subnet_nsgs" {
  description = "Create workload NSGs and associate reviewed non-AppGateway subnet rules."
  type        = bool
  default     = false
}

variable "enable_appgw_nsg_association" {
  description = "Separate opt-in for Application Gateway NSG attachment."
  type        = bool
  default     = false
}

variable "appgw_isolation_reviewed" {
  description = "Confirm whether GatewayManager, AzureLoadBalancer and listener rules are required for the intended App Gateway mode."
  type        = bool
  default     = false
}

variable "nsg_name_prefix" {
  description = "Naming prefix for four workload NSGs."
  type        = string
  default     = "nsg-backoffice-ai-dev"
}

variable "approved_nsg_rules" {
  description = "Explicitly reviewed workload NSG rules. Empty by default; NSG association requires at least one rule per associated subnet."
  type = map(object({
    subnet_key                 = string
    priority                   = number
    direction                  = string
    access                     = string
    protocol                   = string
    source_port_range          = string
    destination_port_range     = string
    source_address_prefix      = string
    destination_address_prefix = string
  }))
  default = {}

  validation {
    condition = alltrue([
      for name, rule in var.approved_nsg_rules :
      contains(["app_gateway", "app_integration", "private_endpoints", "container_apps"], rule.subnet_key) &&
      rule.priority >= 100 && rule.priority <= 4096 &&
      contains(["Inbound", "Outbound"], rule.direction) &&
      contains(["Allow", "Deny"], rule.access) &&
      contains(["*", "Tcp", "Udp", "Icmp", "Ah", "Esp"], rule.protocol)
    ])
    error_message = "Each rule must target a workload subnet and have a valid priority, direction, access and protocol."
  }
}
