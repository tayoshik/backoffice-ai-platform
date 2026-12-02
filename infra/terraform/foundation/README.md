# Azure Terraform Foundation (Phase 1 / review only)

**Status: DRAFT / NOT PLANNED AGAINST AZURE / NOT DEPLOYED / NOT APPROVED.**

This Phase 1 Terraform skeleton defines a resource group, one workload VNet, four workload subnets, and **opt-in** Azure Firewall and workload NSG resources. Both new controls are **disabled by default**. Without explicit enablement, it does **not** provision a public IP, Application Gateway, Private Endpoint, App Service, Container Apps environment, AI, Azure Storage, Key Vault, monitoring or secured traffic paths. It is **not** a working private AI platform. Resource Group + VNet alone do not guarantee closed-network traffic.

## Intended subnet roles

| Key | Example | Future role |
|---|---|---|
| app_gateway | 10.240.0.0/24 | Private WAF_v2; feature registration, network isolation and routing review are still OPEN |
| app_integration | 10.240.1.0/26 | App Service outbound integration; not an inbound App Service Private Endpoint |
| private_endpoints | 10.240.2.0/27 | PaaS Private Endpoints; no PEs or Private DNS zones created here |
| container_apps | 10.240.4.0/23 | Container Apps workload-profiles environment; actual environment pending |
| AzureFirewallSubnet | 10.240.3.0/26 | Dedicated optional Azure Firewall subnet; reserved only when enabled |

**All CIDRs are unapproved examples.** They must be checked against corporate IPAM, existing Hub/Spoke, on-premises route propagation, and DNS. A separate offline Python check catches accidental example overlaps; only Azure-connected validation can confirm the chosen target topology.

## ChatGPT/GitHub Actions offline checks (no credentials)

From repository root:

    python3 scripts/check_network_example.py
    python3 -m unittest discover -s tests -v
    terraform -chdir=infra/terraform/foundation fmt -check
    terraform -chdir=infra/terraform/foundation init -backend=false -input=false
    terraform -chdir=infra/terraform/foundation validate -no-color

GitHub Actions executes only these static checks. It will NOT run terraform plan/apply or authenticate to Azure. Terraform provider download requires network access; failure to download is an environment issue, not a pass.

## Gate before any authenticated plan

1. Human approvers fix region, subscription, approved IPAM CIDRs, naming, cost/quota and target environment.
2. Establish a separate Terraform state Storage Account, Azure AD/OIDC, private endpoint/DNS access and lock/retention controls. Never use shared secrets or commit state.
3. Use a self-hosted, approved private CI runner, not an arbitrary public hosted runner, to test private endpoint reachability and run credentialed plan.
4. Record change control reference in local ignored tfvars. The Terraform lifecycle precondition checks only that a reference string exists; it **does not verify approval validity**, which is an external human gate.
5. Follow two-person review and security signoff; the branch or draft PR itself does not authorize an apply.
6. For the private App Gateway, ensure required feature registration, delegation, policy routing and backend connectivity are designed before a WAF deployment. No claim that this Phase 1 skeleton is deployable in the production topology.

The backend.hcl.example file has only placeholders. It cannot be used unchanged. Never run a credentialed init or apply by copying demo parameters without validation.

## References

- Terraform Registry: AzureRM provider v4, Resource Group, VNet and Subnet resources.
- BackOffice AI: docs/ARCHITECTURE.md, docs/STATUS.md and infra/azure-resource-inventory.json.
- Local T35 isolation tests (1,097 passed) are not Azure resource acceptance.

## Azure Firewall and NSGs (review-only, opt-in)

- `firewall.tf` defines a Premium Azure Firewall, dedicated `AzureFirewallSubnet` (/26 or larger), Standard/Static public egress IP, and Standard Firewall Policy. Nothing is created unless `enable_azure_firewall=true`; the Firewall also requires `firewall_public_ip_approved=true` and the existing non-empty change-reference gate.
- The Firewall policy intentionally has **no allow-rule collection**. Application and network rule collections, a reviewed routing table (UDR), DNS proxy, diagnostic settings, costs and approved egress destinations are not yet defined. No workload traffic is routed through this Firewall as-is, and compliance is not claimed.
- `nsg.tf` defines opt-in NSGs for the four **workload** subnets and permits explicitly reviewed `approved_nsg_rules`. At least one custom rule is required for each associated subnet; this gate does **not** prove that the resulting rule set is sufficiently restrictive.
- `AzureFirewallSubnet` must not have a subnet NSG. The Azure Firewall service does not support subnet-level NSGs there.
- NSG association to the Application Gateway subnet has an additional `enable_appgw_nsg_association` toggle and `appgw_isolation_reviewed` gate. Private-only App Gateway network isolation has different service-tag requirements from a traditional gateway; design appropriate client, probe and control-plane rules **before** enabling.
- App Service integration, Private Endpoint and Container Apps subnets require individually approved inbound/outbound rules. Never assume the NSG default rules implement least privilege.
- `terraform.tfvars.example` keeps all new opt-ins false. Its IP ranges are illustrative only, not approved IPAM.
- Running `terraform validate` or offline CI does not prove security compliance. Apply requires explicit change control, human review, Azure connectivity and independent checks of NSG effective rules, Firewall Policy, UDRs, diagnostics and actual traffic.

Microsoft references:
- https://learn.microsoft.com/en-us/azure/firewall/deploy-terraform
- https://learn.microsoft.com/en-us/azure/firewall/firewall-faq
- https://learn.microsoft.com/en-us/azure/application-gateway/application-gateway-private-deployment
- https://learn.microsoft.com/en-us/azure/container-apps/firewall-integration


## Secure target architecture (review-only)

Additional components are defined in secure_egress.tf, secure_data.tf,
secure_private_link.tf and secure_monitoring.tf. ALL new flags are false by
default. They are not a deployment, and the example credentials/addresses
are not approved.

- App integration and worker subnets can receive 0.0.0.0/0 UDRs to Azure
  Firewall, with only explicitly reviewed HTTPS FQDNs allowed.
- AzureFirewallSubnet remains dedicated and must never receive an NSG.
  Application Gateway NSG association still requires separate review.
- Private Blob Storage forbids Shared Key, public access and insecure HTTP;
  enables infrastructure encryption, versioning and soft delete.
- Premium Key Vault requires RBAC, purge protection and private access.
- Private Endpoints and DNS are supplied for Blob Storage and Key Vault.
- Dedicated Log Analytics collects Firewall, Key Vault audit and blob read,
  write and delete diagnostics. It has 365-day hot retention, not an
  immutable long-term archive.
- Create private DNS zones only after ownership and corporate forwarding
  design approval. Existing shared hub zones may require an alternate model.
- When enabling all components, supply unique service names, tenant ID,
  reviewed IPAM, DNS, explicit Firewall FQDN allowlist and NSG rules.
  Firewall routes without sufficient allowlists can break app dependencies.
- All service access RBAC, private-only Application Gateway WAF, inbound
  App Service Private Endpoints, Container Apps, Service Bus, Cosmos DB,
  AI Search, Azure OpenAI, Container Registry, certificate lifecycle,
  HA/DR, Defender subscription plans, Azure Policy assignment, Activity Log
  export, alerting, immutable evidence and production acceptance remain OPEN.
- App Service outbound VNet integration and ingress Private Endpoint are
  separate controls; an outbound UDR cannot secure inbound access.
- Nothing in offline terraform validate establishes Azure deployment or
  Defender for Cloud compliance.

Cited references:
https://learn.microsoft.com/en-us/azure/networking/design-guide/azure-firewall
https://learn.microsoft.com/en-us/azure/networking/design-guide/private-platform-as-a-service
https://learn.microsoft.com/en-us/azure/storage/common/secure-storage
https://learn.microsoft.com/en-us/azure/application-gateway/application-gateway-private-deployment

Security-hardening update: Azure Firewall Premium includes IDPS Deny and threat-intelligence Deny. TLS interception remains disabled until an approved CA and exception review. Log Analytics has no daily ingest cap (configured -1), with resource-only query permissions and local authentication disabled. Cost controls must use monitoring and budgets, not logging suppression. Premium Firewall creation requires enabling security diagnostics, egress routing and workload NSGs together. These are opt-in and not evidence of deployment.
