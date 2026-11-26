# T111: Two independently signed Terraform saved-plan reviews

**REVIEW ONLY. NO REAL AZURE PLAN, APPLY, DESTROY OR AUTHORIZATION.**

## Why

Terraform plan -out creates a binary plan that Terraform apply can execute
without another interactive approval. HashiCorp warns that plans can contain
sensitive values and backend configuration. Never upload a real plan or
terraform show -json output to public CI or this repository.

## Exact sign-off contract

Two different externally approved Entra reviewer principal IDs sign TWO
independent JSON review documents using two different Ed25519 signing keys.
The enterprise policy separately pins the trusted reviewer IDs and public
key fingerprints; never accept trust anchors extracted from a submitted
review. Reviewers must inspect the confidential plan content, not merely
sign a digest.

Each JSON must have schema backoffice-terraform-plan-review/v1, kind
signed-plan-review, and exact keys: schema, kind, change_id, git_commit,
tenant_id, subscription_id, root, operation, backend_resource_id,
backend_state_key, provider_lock_sha256, plan_sha256, reviewed_at,
expires_at, reviewer_principal_id.

Both reviews must match the same saved plan SHA-256, source commit, locked
provider, approved OIDC target, subscription, backend Storage ARM ID and
state blob key, operation (apply OR destroy) and Terraform root
(foundation OR workload). Their separately signed review records must be
fresh within 24 hours and unexpired. Reviewer IDs must differ.

The verifier checks exact saved file bytes; it does not parse Terraform
binary plans, inspect provider plugins, prove the backend state or grant
execution authority. Every expected target and reviewer ID must come from
external policy, not from the submitted review files.

## Private OIDC runner usage (documentation only)

    python3 scripts/check_t111_plan_approval.py \
      --plan "$PRIVATE_PLAN_PATH" \
      --review-1 "$REVIEW1_JSON" --review-1-sig "$REVIEW1_SIG" \
      --review-1-pubkey "$REVIEW1_PUBKEY" \
      --review-1-fingerprint "$PINNED_REVIEW1_SHA256" \
      --review-1-principal-id "$PINNED_REVIEW1_OID" \
      --review-2 "$REVIEW2_JSON" --review-2-sig "$REVIEW2_SIG" \
      --review-2-pubkey "$REVIEW2_PUBKEY" \
      --review-2-fingerprint "$PINNED_REVIEW2_SHA256" \
      --review-2-principal-id "$PINNED_REVIEW2_OID" \
      --change-id "$APPROVED_CHANGE_ID" \
      --tenant-id "$APPROVED_TENANT_ID" \
      --subscription-id "$APPROVED_SUBSCRIPTION_ID" \
      --root workload --operation apply \
      --backend-resource-id "$APPROVED_STATE_STORAGE_ARM_ID" \
      --backend-state-key "$APPROVED_STATE_BLOB_KEY"

An approval for apply NEVER authorizes destroy. Review and sign a new
destroy plan separately. If any plan bytes, state backend, change,
identity, source or hash differ, FAIL CLOSED, replan and reapprove.

Protect the plan against modification between check and authorized
execution. The private runner must independently verify that the saved
plan is genuine, inspect all resource changes, verify the state backend,
tenant and OIDC identity, obtain formal change approval and record
plan apply/destroy receipts separately. This script NEVER executes apply.

## T110 observer identity strengthening

The signed T110 approval additionally pins approved_observer_principal_id
as the separately authorized Entra object ID of the ARM collector. The
signed ARM observation's observer_principal_id must match. Old approvals
without this field are now rejected (schema-compatible field enforcement
change); this does NOT attest actual Azure collection provenance.

Synthetic public CI tests use ephemeral test keys and a fake binary,
not a real Terraform plan or real corporate approvals. Real plan/apply
and 42-actor SSO/ABAC/Worker/Defender results remain NOT EXECUTED.

References:
https://developer.hashicorp.com/terraform/cli/commands/plan
https://developer.hashicorp.com/terraform/cli/commands/apply
https://developer.hashicorp.com/terraform/language/backend
