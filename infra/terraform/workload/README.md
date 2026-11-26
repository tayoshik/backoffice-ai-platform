# Nonproduction BackOffice AI Workload: Terraform HCL

Status: **REVIEW ONLY / HCL CANDIDATE / NOT DEPLOYED / NOT APPROVED**.

## Architecture

This root is a separate Terraform state from the foundation root on Draft
PR #1. It **reads**, and never recreates, the foundation resource group,
VNet, delegated subnets, private Storage, Key Vault and Log Analytics.

Defined in HCL:
- Two private Linux Web Apps (Web/API) with TLS, outbound VNet integration,
  pinned digest images, managed identities and ACR pull roles.
- Premium ACR, Service Bus with jobs and scan-results queues, Cosmos NoSQL
  with **one document/outbox container** partitioned by application-supplied
  `partitionKey`, and AI Search with local keys disabled.
- An internal Container Apps environment and continuous Worker receiver
  (one or two replicas, not a scale-to-zero event-triggered Job).
- OpenAI, its approved model deployment, Document Intelligence and RBAC.
- Private Endpoints and DNS zones for Web, API, ACR, Cosmos, Service Bus,
  Search, OpenAI and Document Intelligence.
- Application Insights and diagnostic settings routed to the existing
  Log Analytics workspace.
- Optional Defender for Storage on-upload scanning plus Event Grid topic,
  subscription and Service Bus scan-results queue.
- Optional private WAF_v2 Application Gateway with an external Key Vault
  certificate; a reviewed private-only deployment mode is required.

## Preconditions (not encoded as arbitrary strings of trust)

1. Actor-first Step1/Step2 TDD definitions exist, but **real-SUT Red is
   NOT EXECUTED**. Canonical ST20 approvals are 0/20.
2. A real change-control system, authorized owner, corporate IPAM, DNS,
   ACR artifact digests, model quota, tenant/subscription, P0 RBAC and
   security approvals must be independently verified before plan/apply.
3. The foundation root must be **actually deployed** with private Storage,
   Key Vault and monitoring enabled. Data lookups will fail otherwise.
4. Use a private authorized OIDC runner and already secured remote state
   backend. No AZ CLI login, local credential files or broad RBAC role.
5. All artifacts, private DNS and downstream services require real
   connectivity/identity tests. No Terraform schema result is an Azure
   acceptance result.

## Important network/approval limitations

Defender's scan results cannot be sent to a private-only Event Grid custom
topic. Both `enable_storage_defender` and
`enable_defender_event_delivery` default to false. Enabling the event
delivery requires `defender_public_topic_exception_approved=true`,
**an explicit external security exception**, and an actual publisher
delivery test; public delivery is not silently enabled.

The current definition assumes it can create the new private DNS zones.
If shared DNS zones are owned by the corporate hub, reconcile/import
them before apply; never create duplicate authoritative zones.
Azure Monitor Private Link, subscription Defender pricing and policy,
managed TLS certificate issuance, enterprise DNS forwarding, enterprise
identity claim mappings, Search index schemas, Cosmos container item
semantics, Worker code, and complete UAT evidence remain external/open.

No public ingress exists for Web/API or Container Apps. Optional private
App Gateway requires regional/feature support and IPAM and certificate
approval. Private Endpoints alone do not prove end-to-end reachability.

## Commands: source review / offline validation only

~~~bash
terraform -chdir=infra/terraform/workload fmt -check
terraform -chdir=infra/terraform/workload init -backend=false -input=false
terraform -chdir=infra/terraform/workload validate -no-color
python3 scripts/check_workload_static.py
~~~

A credentialed plan/apply/destroy requires separate change approval and
environment-specific values; never use the *.example file unchanged.
No GitHub Action here authenticates to Azure or applies resources.

## Source and TDD traceability

- Actor and REST contract source: T97/T101 actor-driven TDD code, PR #4.
- Source pin/acceptance: T95-T100, 8 P0 semantic ST crosswalk candidates.
- Foundation: draft PR #1, commit f0076ce33c2f9f3d641ea0615924eb487d677f94.
- Existing actual Azure service code and images are **not included**.
- Real-SUT/real-device Green = **0**. Release remains **NO-GO**.

Reference:
https://learn.microsoft.com/en-us/azure/defender-for-cloud/introduction-malware-scanning

## T103 code review repair: test-first changes, not an Azure release

- Offline contract tests were committed BEFORE the repair and produced 5/5
  expected Red results in CI (no Azure interaction).
- Defender publisher requires a tenant-verified service principal object ID
  and dedicated EventGrid Data Sender assignment, with no anonymous publishing.
- Service Bus remains private-only by default; approved scan event delivery
  selects a default-Deny public network surface with trusted Microsoft services
  bypass and system-assigned Event Grid topic MI. This is an explicit
  security exception requiring an external policy decision and live testing.
- The Worker is fail-closed at Terraform rollout unless Defender, event
  delivery, publisher and exception flags are provided. The Worker application
  MUST also independently verify each current blob scan result, version and
  digest. Infrastructure variables alone are not a malware oracle.
- ACR Private Endpoint is now isolated from Web/API endpoints to avoid
  graph dependency cycles; Web/API/Worker wait for this resource before image
  deployment. This does NOT prove DNS reachability, Private Link
  availability or image digest existence.
- Application Insights connection string is injected into Web/API/Worker;
  instrumented traces and correlation still require application code.
- Real authenticated plan/apply, RBAC/SSO, untrusted publisher tests, event
  delivery evidence, scan-result semantics and browser acceptance remain OPEN.

## T104: API bearer gate and publish-credential review

- Both Web and API explicitly disable FTP and WebDeploy basic publishing
  credentials. Disabling FTPS transport alone was not sufficient.
- Web and API set the AzureRM VNet image-pull property directly.
- API now uses App Service AuthV2 with required Entra authentication,
  401 for anonymous calls, a tenant-specific issuer endpoint and
  externally provided exact client-app and audience allowlists.
- No tenant IDs, application client IDs, token audiences, or bearer
  credentials are generated or embedded; authenticated plan requires
  formally approved values.
- API platform health_check_path was removed because a global 401 gate
  would make an unauthenticated application-probe assumption unsound.
  Approved authenticated readiness, probes and UI sign-in remain OPEN.
- Web interactive SSO, full departmental RBAC, token roles/scopes,
  API-to-Web delegation, Worker business-level authorization and
  denial tests remain P0 OPEN. This is an API network-edge AuthV2
  candidate, not proof of actual authenticated sessions or token checks.

## T106: Web user interaction SSO - code candidate, actual Entra sign-in NOT VERIFIED

- A Web-only Entra client registration is a required, externally approved
  configuration input, distinct from the existing API registration.
- Web AuthV2 requires an interactive redirect to Azure Active Directory,
  HTTPS and authenticated sessions. API continues to return 401 on
  unauthenticated REST calls; do NOT make API endpoints redirect to login.
- Web avoids a raw client secret using an App Service-managed-identity
  federation assertion: the app setting OVERRIDE_USE_MI_FIC_ASSERTION_CLIENTID
  contains ONLY the existing Web user-assigned identity CLIENT ID (not a
  credential); active_directory_v2 uses its setting name. Microsoft's
  required matching Entra Federated Identity Credential (FIC), redirect URI,
  client permissions, consent and actual end-user sign-in are EXTERNAL.
- ENTRA_FIC_NOT_VERIFIED: an approved service principal FIC is not managed
  or attested by these HCL resources; the Web SSO approval input defaults
  to false and Web client ID must differ from API client ID.
- The Web App unauthenticated /healthz probe is removed to avoid pretending
  a protected login page is an anonymous health endpoint. A separate approved
  health/readiness monitor still needs design and application implementation.
- WEB_TO_API_DELEGATION_NOT_VERIFIED: a Web browser session is not proof of
  an API access token with the API's approved audience, delegated scope,
  azp/client, roles or correct user subject. Web-to-API token acquisition,
  signed actor mapping and resource-level authorization require the actual
  Web/API sources, formal contracts and 401/403/IDOR end-to-end tests.
- If deploying a private Application Gateway, externally review origin Host,
  forwarded headers, permitted redirect hosts, private Entra callback URI,
  corporate DNS and TLS. Do not add an open redirect allowlist.
- T106 Step1 matrix describes 42 provisional actors x 3 emulated browser
  profiles x 3 operation families = 378 design cases. No real browser or
  physical device was executed. T106 source tests were committed first
  and intentionally Red in CI before this HCL change.

## T107 Web-to-API user delegation HCL candidate (NOT real SUT Green)

- Web AuthV2 requests an exact Entra delegated API scope at interactive
  login. The downstream API app must expose user_impersonation and a
  security owner must grant and verify user or admin consent.
- App Service Web token store is enabled for provider-token retrieval, but
  rollout is BLOCKED by default through web_to_api_delegation_approved=false
  and the existing externally reviewed deployment restrictions.
- Client application allowlist must include the Web application client ID;
  API audiences must include the API Application ID URI.
- DELEGATED_ACTOR_SUBJECT_REQUIRED: the actual user-bound bearer must
  preserve oid, tid, aud, scp, azp and subject as applicable.
- NO_CLIENT_CREDENTIALS_AS_USER: never treat a managed identity or daemon
  token as authorization to a human user's document.
- NO_RAW_TOKEN_IN_LOGS: never record access/refresh/ID tokens in telemetry,
  Playwright traces, HTTP logs, or GitHub Actions.
- AUTH_ME_BROWSER_EXPOSURE_REVIEW_REQUIRED: the enabled App Service token
  store can expose provider tokens via an authenticated /.auth/me response.
  Approve cookie/session security, CSRF protections, CSP, logout, consent,
  token refresh, incident handling, and client token exposure prevention.
- An operator setting a Terraform boolean is NOT formal security approval.
  Real sign-in, Federated Identity Credential, exact registered scope,
  application token delegation and document-level 401/403/IDOR are P0 OPEN.
- Step1 contains 42 provisional actors x three emulated browser profiles x
  four operation families (504 design-only scenarios), with real SUT
  browser executions 0. T107 tests are offline source assertions only.

## T108 DLQ operations and evidence retention: REVIEW ONLY

- Both document-jobs and scan-results Service Bus queues have optional
  DLQ metric alerts using the official DeadletteredMessages metric with
  EntityName dimensions and 15-minute observation windows.
- The destination is an externally approved existing Action Group ARM ID.
  No arbitrary email address, webhook URL, callback secret or account
  credentials are embedded in Terraform. Enable both alerts only after
  approval of incident ownership, routing, budgets and notification tests.
- A Workload Worker rollout requires both the Defender event path and
  approved DLQ-alert routing. A metric alert definition does NOT prove an
  email/SMS/on-call notification was actually delivered.
- The audit-evidence Blob container has an OPT-IN container immutability
  policy with explicitly reviewed retention. Neither enable_audit_worm
  nor audit_worm_lock_approved is true by default.
- A locked container WORM policy is IRREVERSIBLE and may prevent deleting
  the container and entire Foundation storage account. It is not enabled
  by source-only CI and may not be enabled without a separate retention
  authority decision, permanent-storage design and legal-hold planning.
- A configured Azure Monitor diagnostic setting does not prove private
  telemetry ingestion. AMPLS Private Link Scope, secure AMPLS DNS and
  private-only ingestion/query remain OPEN and require hub DNS owner input.
- Microsoft confirms Event Grid custom TOPIC managed identity (parent)
  is granted Service Bus Data Sender for delivery_identity SystemAssigned.
  T108 regression explicitly preserves the correct topic identity.
- Real Azure alert/scan delivery, WORM persistence/destroy, data-plane
  RBAC, threat/recovery scenarios, and all REST/Playwright tests remain OPEN.

## T109 deployed Foundation prerequisites: candidate HCL gate, NOT Azure proof

- The Foundation->Workload Terraform gate checks **deployed** subnet ARM
  data sources: both App Service and Container Apps subnets must have a
  reviewed NSG ID, a nonempty route-table ID and the SAME route table.
  This requires the Foundation's secure data, monitoring, egress route,
  Firewall and NSG opt-ins to be deployed under separate change approval.
- The App integration, Private Endpoint, Container Apps and Gateway subnet
  IDs must be distinct. The Container Apps subnet must be IPv4 /27 or
  larger for the intended workload profiles environment, subject to
  actual IPAM, region, environment mode and quota review.
- Web, API, Container Apps environment, Worker and private DNS zone creation
  depend on the verified source-level Foundation contract.
- T109_SUBNET_DELEGATION_LIVE_ATTESTATION_REQUIRED: AzureRM 4.81.0
  data.azurerm_subnet DOES NOT expose delegation. An independent authorized
  ARM inventory must confirm the actual service delegation, the selected
  Container Apps workload mode and subnet delegation requirements.
  The Foundation source DOES define the intended delegated subnets.
- The gate does NOT read UDR route entries or firewall policy rules; a
  nonempty route table and NSG ID cannot certify forced egress, private
  DNS resolution, Service Bus event delivery or data access. A separately
  approved read-only control-plane inventory and actual TCP/DNS tests
  remain a release blocker.
- T109_NO_AZURE_PLAN_APPLY: source tests, fmt and Terraform validate were
  executed without Azure credentials. No real backend, plan, apply, destroy,
  SSO login, Web/API authorization or Worker execution took place.
