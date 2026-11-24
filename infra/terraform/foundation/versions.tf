terraform {
  required_version = ">= 1.10.0, < 2.0.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 4.0.0, < 5.0.0"
    }
  }

  # CI must use terraform init -backend=false. Never store state in GitHub.
  backend "azurerm" {}
}

provider "azurerm" {
  features {}
  # Storage data-plane operations must not depend on Shared Key authorization.
  storage_use_azuread = true
}
