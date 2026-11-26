# All three storage containers use the foundation private Blob account.
# Terraform uses the ARM API via storage_account_id (AzureRM 4.x).
# They are isolated by permissions; app-side deletion/TTL still requires code.
resource "azurerm_storage_container" "quarantine" {
  name                  = "quarantine"
  storage_account_id    = data.azurerm_storage_account.documents.id
  container_access_type = "private"
  depends_on            = [terraform_data.approval_gate]
}

resource "azurerm_storage_container" "processed" {
  name                  = "processed"
  storage_account_id    = data.azurerm_storage_account.documents.id
  container_access_type = "private"
  depends_on            = [terraform_data.approval_gate]
}

resource "azurerm_storage_container" "audit_evidence" {
  name                  = "audit-evidence"
  storage_account_id    = data.azurerm_storage_account.documents.id
  container_access_type = "private"
  depends_on            = [terraform_data.approval_gate]
}

# A WORM lock is irreversible, affects cleanup, and must NEVER be enabled by
# unreviewed CI or in a disposable test environment. Defaults to disabled.
resource "azurerm_storage_container_immutability_policy" "audit_evidence" {
  count                                 = var.enable_audit_worm ? 1 : 0
  storage_container_resource_manager_id = azurerm_storage_container.audit_evidence.id
  immutability_period_in_days           = var.audit_retention_days
  locked                                = var.audit_worm_lock_approved

  lifecycle {
    precondition {
      condition     = var.audit_worm_owner_approved
      error_message = "BLOCKED: immutable audit retention requires independent owner approval."
    }
  }
}
