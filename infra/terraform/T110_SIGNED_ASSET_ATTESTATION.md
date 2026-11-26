# T110 signed Foundation asset inventory pre-plan verifier

**Status: review-only. No live ARM data or enterprise approval keys were provided.**
This adds an offline verifier, not an approval authority. Use the verifier
only in a separately authorized private OIDC runner.

## Purpose and trust boundary

T109 checked the presence of a Route Table ID and NSG ID through AzureRM
subnet data lookups. Neither ID alone verifies the actual UDR next hop,
trusted network policies, or enterprise ownership.

T110 requires **two independent Ed25519 signatures**:
1. An external change approver signs the exact approved assets, source Git
   commit, both provider lock SHA-256 hashes, tenant and subscription,
   change identifier, and short approval expiry.
2. A separate authorized read-only ARM observer signs an inventory snapshot
   with source type ARM_READ_ONLY_INDEPENDENT, UTC observation time,
   observation principal, tenant, subscription and matching resource IDs.

Use an independently controlled trust store to pin each authorized public
key's SHA-256 fingerprint **of the DER-encoded SubjectPublicKeyInfo**.
The fingerprints cannot safely be taken from submitted evidence.

Signatures authenticate bytes; the program does not prove the observer
actually queried ARM. Preserve the observer's original ARM response,
effective route/NSG/DNS/Firewall review and external attestation receipt.
Protect external approval and observer keys with separate role assignments.

## Required versioned JSON contract

Both documents have schema backoffice-foundation-attestation/v1.

The approval object must have:
schema, kind=approved-foundation-inventory, change_id, git_commit,
tenant_id, subscription_id, foundation_lock_sha256, workload_lock_sha256,
expires_at, approved_observer_principal_id, inventory.

The observation object must have:
schema, kind=arm-observer-inventory, change_id, git_commit, tenant_id,
subscription_id, observed_at, observer_principal_id,
source=ARM_READ_ONLY_INDEPENDENT, inventory.

The exact same inventory shape is signed in both files:

- resource_group_id, vnet_id, log_analytics_id
- subnets.app_integration / container_apps / private_endpoints / app_gateway
  with each id, nsg_id, route_table_id and delegation
- route_table: id and default_route: address_prefix, next_hop_type,
  next_hop_ip
- firewall: id, private_ip
- storage: id, public_network_access, shared_key_enabled
- vault: id, public_network_access

The required outbound subnets must have approved NSG and route table IDs,
and the documented App Service and Container Apps delegations. All four
subnet IDs must be distinct. Default route must use 0.0.0.0/0,
VirtualAppliance and the exact private IP of the approved Azure Firewall.
Storage and Key Vault must be private, and shared account keys disabled.

UTC approval expiry must be in the next 30 days. Read-only observation
must be no older than 24 hours and no more than five minutes in the future.
Any missing, stale, changed, duplicate-key, differently signed or
cross-subscription JSON is rejected. Provider lockfile and checkout commit
must exactly match the approved signed values.

## Command - authorized private runner ONLY

Run from the exact reviewed Git checkout. Supply the trust fingerprints
from separate enterprise policy; do NOT publish private keys or approval
evidence in GitHub CI, logs, Issues or PRs.

    python3 scripts/check_t110_attestation.py \
      --approval "$APPROVED_FOUNDATION_JSON" \
      --approval-sig "$APPROVED_FOUNDATION_SIG" \
      --approver-pubkey "$TRUSTED_APPROVER_PUBKEY" \
      --observation "$INDEPENDENT_ARM_INVENTORY_JSON" \
      --observation-sig "$INDEPENDENT_ARM_INVENTORY_SIG" \
      --observer-pubkey "$TRUSTED_OBSERVER_PUBKEY" \
      --trusted-approver-fingerprint "$PINNED_APPROVER_SHA256" \
      --trusted-observer-fingerprint "$PINNED_OBSERVER_SHA256"

Output is only PASS or BLOCKED plus nonsecret payload hashes.
No real files are included in this repository. Public Actions run synthetic
unit tests with ephemeral OpenSSL Ed25519 keys and fake ARM resource IDs;
these are **not** enterprise signers, approvals or real Azure observations.

A PASS from this pre-plan gate does NOT prove real end-to-end routing or
authorize Terraform apply. A separately approved post-plan gate must bind
the exact confidential binary tfplan SHA-256 to the release signer and
approved remote state backend before apply. On stale/new inventory, fail
closed, refresh via the separate observer, reapprove and replan.

## Still open

Real ARM collector provenance, actual NSG rules, Firewall application
policies, DNS resolution, private ACR pull, UDR effective routes, AMPLS
private telemetry, Defender Event Grid delivery and Worker state
consistency. Web/API app RBAC and 42-actor real REST/Playwright remain
unexecuted. Current release decision is NO-GO.

Official references:
https://raw.githubusercontent.com/hashicorp/terraform-provider-azurerm/v4.81.0/website/docs/d/subnet.html.markdown
https://learn.microsoft.com/en-us/azure/app-service/network-secure-outbound-traffic-azure-firewall
https://docs.openssl.org/3.0/man1/openssl-pkeyutl/

## T111 identity binding hardening

The signed approval must contain approved_observer_principal_id. The signed
observation's observer_principal_id must equal that independently approved
Entra principal object ID. Older approval payloads without it now fail
closed. Do not interpret the field as proof of real ARM collector activity.
