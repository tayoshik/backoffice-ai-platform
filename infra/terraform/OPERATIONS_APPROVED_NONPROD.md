# BackOffice AI - Approved Terraform Plan, Apply and Destroy Runbook

**STATUS: REVIEW ONLY. NOT EXECUTED. NO AZURE ACCESS OR STATE MODIFICATION.**

## 0. Independent authorization and identity

Require a signed change-control decision verified outside Terraform, identifying
tenant/subscription, IPAM/DNS owner, resource inventory, assigned change owner,
independent reviewer, ST P0 contractual acceptance and source commit. Boolean
Terraform variables and a user-entered approval reference are not credentials
or independent evidence.

Use a private enterprise runner with OIDC federation, minimal Azure RBAC and
two encrypted, locked and separately permissioned Azure remote-state objects:
Foundation and Workload. Do not use interactive az login or commit any state,
plan, credentials, variable files or private outputs. Audit the OIDC principal,
backend storage identity and change reviewer.

Foundation is an independent state and must be deployed first. Its secure
Storage, private Key Vault, Log Analytics, VNet/subnet delegations, approved
network rules, DNS and routing are mandatory Workload dependencies. The
Foundation resource feature flags default to OFF and must be explicitly
reviewed. Never silently enable the firewall, DNS ownership or public event
exceptions.

## 1. Offline, noncredentialed preflight

Run from the repository root:

    set -Eeuo pipefail
    python3 scripts/check_workload_static.py
    python3 -m unittest discover -s tests -p "test_workload_security_gates.py" -v
    python3 -m unittest discover -s tests -p "test_terraform_provider_locks.py" -v
    terraform -chdir=infra/terraform/foundation fmt -check
    terraform -chdir=infra/terraform/workload fmt -check
    terraform -chdir=infra/terraform/foundation init -backend=false -input=false -lockfile=readonly
    terraform -chdir=infra/terraform/workload init -backend=false -input=false -lockfile=readonly
    terraform -chdir=infra/terraform/foundation validate
    terraform -chdir=infra/terraform/workload validate
    bash scripts/check_workload_graph_offline.sh

Source-check PASS does not mean real-environment acceptance.

## 1A. T110 externally signed Foundation asset identity (MANDATORY before Workload plan)

The private release runner must invoke the signed Foundation asset gate
described in infra/terraform/T110_SIGNED_ASSET_ATTESTATION.md with
independently pinned approver and read-only ARM observer public keys.
It must reject missing/expired signatures, wrong change/source/lock hashes,
unapproved routes/NSG/delegations, public Storage/Key Vault, and mismatched
subscriptions. No private signer key or raw ARM payload may enter public
CI or the Git repository. The gate cannot create Azure inventory itself.
A passing signed manifest is not proof of actual effective network
packets, of an approved binary tfplan, or of real-SUT acceptance.

## 2. Planning on an authorized private OIDC runner ONLY

Place separately approved, non-secret environment variable files and backend
configuration in the private runner. Require verified change approval and
test the actual tenant/subscription/identity against the approved record.

    # DOCUMENTATION ONLY. DO NOT EXECUTE WITHOUT AN APPROVED CHANGE.
    set -Eeuo pipefail
    umask 077
    test -f "$APPROVED_FOUNDATION_BACKEND"
    test -f "$APPROVED_FOUNDATION_VARS"
    test -f "$APPROVED_WORKLOAD_BACKEND"
    test -f "$APPROVED_WORKLOAD_VARS"
    test -n "$APPROVED_CHANGE_ID"

    terraform -chdir=infra/terraform/foundation init -input=false -lockfile=readonly -backend-config="$APPROVED_FOUNDATION_BACKEND"
    terraform -chdir=infra/terraform/foundation plan -input=false -lock-timeout=20m -var-file="$APPROVED_FOUNDATION_VARS" -out="$PRIVATE_EVIDENCE_DIR/foundation.tfplan"
    sha256sum "$PRIVATE_EVIDENCE_DIR/foundation.tfplan"

Review the exact plan, source commit, provider lock hash, resource IDs, DNS
ownership, effective NSG/UDR/firewall, region/quota, certificate provenance,
public network exceptions, encrypted state and identity scopes. Preserve the
binary plan in confidential evidence storage; do not upload it to GitHub.

**Foundation apply is a separately authorized operator action**. Verify the
real state of Foundation before planning Workload.

    # DOCUMENTATION ONLY. APPROVED PRIVATE RUNNER, AFTER FOUNDATION DEPLOYMENT.
    terraform -chdir=infra/terraform/workload init -input=false -lockfile=readonly -backend-config="$APPROVED_WORKLOAD_BACKEND"
    terraform -chdir=infra/terraform/workload plan -input=false -lock-timeout=20m -var-file="$APPROVED_WORKLOAD_VARS" -out="$PRIVATE_EVIDENCE_DIR/workload.tfplan"
    sha256sum "$PRIVATE_EVIDENCE_DIR/workload.tfplan"

Document two-person review and hash of each immutable plan. Abort and replan
if the reviewed binary changes, has expired, or references a different
backend, tenant, subscription, Git commit, dependency or image digest.

## 2A. T111 separate two-reviewer signed binary plan check (NOT EXECUTED)

Before either Foundation or Workload apply, validate the exact private
binary plan with both independent Ed25519 signatures and pinned distinct
reviewer Entra principal IDs. Verify externally approved OIDC runner,
tenant/subscription, source, root-specific lock hash, remote backend ID,
state key, operation and change ID. See T111_SIGNED_PLAN_REVIEW.md.
An approved apply plan MUST NOT authorize destroy. Reviewers must inspect
confidential plan contents; do not upload plans or JSON output to GitHub.
A passing T111 offline hash check never authorizes or performs apply.
Protect plan bytes between verification and authorized execution.

## 3. Approval-gated apply and acceptance (NOT EXECUTED)

Apply only reviewed saved binary plans, using the same approved backend and
OIDC principal. Never run Terraform auto-approve on public CI.

    # OPERATOR-ONLY EXAMPLE. NOT A CURRENT INSTRUCTION TO EXECUTE.
    terraform -chdir=infra/terraform/foundation apply -input=false -lock-timeout=20m "$PRIVATE_EVIDENCE_DIR/foundation.tfplan"
    # Independently verify the deployed Foundation network and protected data.
    terraform -chdir=infra/terraform/workload apply -input=false -lock-timeout=20m "$PRIVATE_EVIDENCE_DIR/workload.tfplan"

Do not mark Green on these steps alone. Real acceptance requires:
42 actor identities, API/SSO/ABAC denial tests, private ACR image pull,
Defender issuer attestation, current Blob scan version/digest checks, actual
Event Grid/Service Bus delivery, Outbox/CAS/Fencing, AI Search ACL epoch,
independent Observer, evidence hashes, and REST/Playwright real browser traces.
Actual ST decisions remain OPEN.

## 4. Cleanup / destroy (NOT EXECUTED)

Require a new independent change approval. Freeze intake and disable event
publishers, drain Worker and DLQ, capture correlation IDs, retain immutable
audit evidence, verify Cosmos/Storage backups and legal retention and record
Key Vault purge-protection constraints. Confirm no downstream consumers.

Destroy sequence: **Workload before Foundation**. Never destroy shared
Foundation if workloads still use its Storage, DNS, Key Vault, networking,
logs or remote state. Use reviewed plan -destroy per state. Review, record
SHA-256 and approve the exact binary before apply. Retention and legal hold
must never be bypassed to force cleanup.

    # OPERATOR-ONLY EXAMPLE. DO NOT AUTOMATE IN PUBLIC GITHUB ACTIONS.
    terraform -chdir=infra/terraform/workload plan -destroy -input=false -lock-timeout=20m -var-file="$APPROVED_WORKLOAD_VARS" -out="$PRIVATE_EVIDENCE_DIR/workload-destroy.tfplan"
    sha256sum "$PRIVATE_EVIDENCE_DIR/workload-destroy.tfplan"
    # Separate approval required; run apply with that reviewed binary only.
    terraform -chdir=infra/terraform/workload apply -input=false -lock-timeout=20m "$PRIVATE_EVIDENCE_DIR/workload-destroy.tfplan"

After Workload cleanup, independently review a Foundation destroy plan, and
retain approved state/evidence as required. No forced state rm, purge disable,
secret export, archive deletion or unreviewed DNS link removal. Confirm
remaining assets, network endpoints, billing and audit retention.

## 5. Open blockers

- Web browser SSO, final 42-actor roles/department claims and real-SUT tests
- Original application sources, signed images, actual registry download and quotas
- Real Defender publisher identity, exception approvals and scan-result delivery
- Worker Outbox relay, CAS/fencing, DLQ replay and search ACL business semantics
- Hub DNS ownership, firewall effective rules and all private endpoint reachability
- Audited OIDC backend provisioning, signed plan/apply, retention and recovery

No plan, apply, destroy, real product Green or UAT has been performed.

## 6. T108 immutable evidence and dead-lettered message protection

IMMUTABLE_WORM_LOCK_CANNOT_BE_REVERSED: a locked container immutability
policy can block Blob deletion, container deletion and Foundation storage
account deletion. A normal Terraform destroy cannot override legal retention.
Require a separate recorded retention-authority decision and a documented
manual evidence-retention exception for authorized, legally permissible
decommissioning. Do not disable purge protection, force-remove Terraform
state or alter retention to pass a test.

The queue alerts require an independently owned Azure Monitor Action Group.
Before a real rollout, trigger controlled synthetic messages into each
DLQ and verify the intended on-call destination, incident acknowledgement,
time window, escalation and data-minimization policy. Never send raw
file contents, JWTs, SAS URLs or document identifiers in notifications.

Review the external owner of any Azure Monitor Private Link Scope and shared
DNS resolution before restricting telemetry ingestion/query. A scoped alert
passing Terraform validate is not proof that telemetry, alert delivery or
independent event receipts work through private networking.
