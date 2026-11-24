# BackOffice AI: Zero-Trust Security Target (design contract)

Status: DRAFT / PARTIALLY CODED / NOT DEPLOYED / NOT CERTIFIED.
Scope: 78 requirements, 42 role actors, PC/iPhone/Android and 84 summaries; confidentiality model REQ-073 is not approved.
Evidence: Defender for Cloud recommendations CSV SHA256 5c869f399e786c4a48c28a8c17d8188ee9b5365ddc1351037c7244e0664ebab3.

## Target network and trust boundaries

1. Corporate clients connect over approved VPN/ExpressRoute or existing private enterprise network. No anonymous public ingress.
2. Private-only Application Gateway WAF_v2, WAF Policy in Prevention mode, TLS 1.2+ and approved certificates terminate HTTPS. Feature/region support and App Gateway subnet delegation require independent validation.
3. Two Linux App Services (Web and API): private inbound endpoints, separate VNet integration for outbound traffic, HTTPS-only, FTPS disabled, Managed Identity, managed TLS, restricted SCM. Inbound Private Endpoint and outbound VNet Integration are distinct.
4. Internal Container Apps worker environment in delegated subnet; image digest pinning, no privileged containers, managed identity, restrictive outbound rules and job isolation.
5. Route approved public egress from app integration and worker subnets to Azure Firewall Premium with IDPS Deny and threat intelligence Deny through UDRs. Firewall rule collections allow only reviewed exact HTTPS FQDNs; default deny remains. Private Endpoint data paths resolve to private IPs.
6. NSGs cover workload subnets with only reviewed application and platform flows; AzureFirewallSubnet has no NSG. Application Gateway subnet policy depends on approved private-only network isolation.
7. Private DNS zones and on-premises DNS forwarding are explicit dependencies; avoid duplicating shared hub zones without ownership review.

## Target private PaaS controls

- Blob Storage: public access off, Shared Key off, TLS 1.2+, Entra data-plane RBAC, infrastructure encryption, versioning, soft delete, private endpoint, audit. Approve immutability, retention, ZRS and CMK by data policy.
- Key Vault: Premium, RBAC authorization, public network off, purge protection, private endpoint, audit, least-privilege identities and key/certificate rotation.
- Cosmos DB: private endpoint, public network disabled, local auth disabled if supported, Entra data-plane RBAC, backup/restore, TTL and change feed design, diagnostics.
- Azure AI Search: private endpoint, public network disabled, local key auth restrictions, least-privilege index/data access, per-document ACL filter and query authorization, logs.
- Azure OpenAI and Document Intelligence: appropriate private endpoints, public network disabled, Entra/Managed Identity where supported, model/content safety, inference log minimization and region residency.
- Azure Service Bus Premium and Container Registry Premium: private endpoints, local key/admin access disabled where supported, RBAC and network restrictions; image scanning and signature policies.
- Managed identities for Web/API/worker are separate. Avoid global contributor roles; document departmental authorization is enforced in APIs and search, not just UI.
- Dedicated diagnostic and security workspaces, resource-specific logging, subscription Activity Log export, alerts, incident routing, retention and immutable archive appropriate to approved data policy.
- Defender for Cloud subscriptions and Azure Policy assignments are management/subscription-scope controls and are not silently enabled by application Terraform.

## Code implementation status at 2026-11-24

CODED_AND_GATED: RG, VNet, app/worker/PE/AppGateway subnets, optional Firewall, Firewall Policy, Firewall public egress IP, opt-in NSGs, egress UDRs/FQDN allowlist, private Blob Storage, private Premium Key Vault, DNS/PEs and monitored diagnostics.
NOT_CODED: private-only Application Gateway WAF, running App Services, internal worker, Cosmos DB, Azure AI Search, Azure OpenAI, Document Intelligence, Service Bus, ACR, service-level identities/RBAC, Defender subscription plan, Azure Policy, certificate issuance, alerting, private runners, disaster recovery and production UAT.
CONDITIONAL: global resource naming, tenant/subscription, approved IPAM/VNet topology, peered Hub/Spoke routing, DNS resolver, trusted FQDNs, NSG effective rules, RTO/RPO, legal retention, cost/quota, service SKU/regional availability.

## Mandatory gates to plan and apply

1. Architecture/security approval of target network and high-priority Defender recommendation scope.
2. Authoritative IPAM ranges, DNS ownership, certificate provenance and Key Vault policies.
3. Approved resource names, tenant/subscription, Entra RBAC, public egress exception and reviewed firewall/NSG rules.
4. Remote Terraform state in approved private Storage, identity federation, encryption, lock and separation of environments.
5. Terraform plan run on approved private runner with complete dependency graph and no orphan public data-plane endpoints.
6. Independent 2-person security review, negative connectivity tests, credential/role tests, diagnostic export and incident alert validation.
7. Application REQ-073 and 78-requirement acceptance and actual PC/iOS/Android UAT independently approved.

Passing GitHub Actions terraform validate only checks syntax and provider schema. It does not assess risk of actual routes, identity binding or Defender recommendation compliance.

## Source guidance

- https://learn.microsoft.com/en-us/azure/application-gateway/application-gateway-private-deployment
- https://learn.microsoft.com/en-us/azure/networking/design-guide/azure-firewall
- https://learn.microsoft.com/en-us/azure/networking/design-guide/private-platform-as-a-service
- https://learn.microsoft.com/en-us/azure/storage/common/secure-storage
- https://learn.microsoft.com/en-us/azure/app-service/networking/private-endpoint
- https://learn.microsoft.com/en-us/azure/defender-for-cloud/connect-azure-subscription

## Premium Firewall and lossless audit design

Firewall Premium is selected for IDPS Deny and threat intelligence Deny. TLS inspection is **not enabled** because an enterprise-approved issuing CA, certificate lifecycle and exception policy are not yet supplied. The Log Analytics security workspace disables local authentication and resource-only permissions; daily ingestion cap is set to unlimited (-1) to avoid silent loss at a fixed 5 GB cap. Budget and anomaly alerts must be approved separately; ingestion volume and cost remain unbounded without those controls.
