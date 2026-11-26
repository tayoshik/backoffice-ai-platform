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
