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

# Secure target components remain OFF until formal change-control review.
variable "enable_security_monitoring" {
  description = "Create Log Analytics and attached diagnostics for enabled resources."
  type        = bool
  default     = false
}
variable "security_workspace_name" {
  description = "Approved Log Analytics name."
  type        = string
  default     = "law-backoffice-ai-security"
}
variable "enable_firewall_egress_routing" {
  description = "Force app and worker Internet egress via reviewed Firewall rules and UDRs."
  type        = bool
  default     = false
}
variable "firewall_egress_reviewed" {
  description = "Explicit review of egress routes, platform dependencies, DNS and approved FQDNs."
  type        = bool
  default     = false
}
variable "firewall_approved_fqdns" {
  description = "Explicitly approved exact public FQDNs; wildcards are prohibited."
  type        = list(string)
  default     = []

  validation {
    condition = alltrue([
      for fqdn in var.firewall_approved_fqdns :
      can(regex("^[a-z0-9][a-z0-9.-]*[a-z0-9]$", fqdn)) &&
      strcontains(fqdn, ".") &&
      !strcontains(fqdn, "..") &&
      !startswith(fqdn, "*.")
    ])
    error_message = "Use only reviewed, lower-case exact FQDNs with no wildcard."
  }
}
variable "enable_secure_data_services" {
  description = "Create private Blob Storage and Premium RBAC Key Vault with Private Endpoints."
  type        = bool
  default     = false
}
variable "private_dns_is_approved" {
  description = "Required confirmation of Private DNS ownership and corporate resolver routes."
  type        = bool
  default     = false
}
variable "secure_storage_account_name" {
  description = "Globally unique, IPAM/change-approved Storage name."
  type        = string
  default     = ""

  validation {
    condition     = var.secure_storage_account_name == "" || can(regex("^[a-z0-9]{3,24}$", var.secure_storage_account_name))
    error_message = "Storage name must be 3-24 lower-case letters and digits."
  }
}
variable "secure_key_vault_name" {
  description = "Globally unique approved Key Vault name."
  type        = string
  default     = ""

  validation {
    condition     = var.secure_key_vault_name == "" || can(regex("^[a-zA-Z][a-zA-Z0-9-]{1,22}[a-zA-Z0-9]$", var.secure_key_vault_name))
    error_message = "Key Vault name must be 3-24 characters and start with a letter."
  }
}
variable "secure_tenant_id" {
  description = "Approved Entra tenant UUID; left blank until reviewed."
  type        = string
  default     = ""

  validation {
    condition     = var.secure_tenant_id == "" || can(regex("^[a-fA-F0-9-]{36}$", var.secure_tenant_id))
    error_message = "Tenant ID must be a UUID."
  }
}
