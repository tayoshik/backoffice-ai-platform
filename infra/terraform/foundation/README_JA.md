# Azure Terraform Foundation (Phase 1 / review only)

**Status: DRAFT / NOT PLANNED AGAINST AZURE / NOT DEPLOYED / NOT APPROVED.**

This is a minimal Terraform skeleton for a resource group, one workload VNet and four future-workload subnets. It deliberately does **not** provision a public IP, Application Gateway, Private Endpoint, App Service, Container Apps environment, AI, Azure Storage, Key Vault, monitoring or secured traffic paths. It is **not** a working private AI platform. Resource Group + VNet alone do not guarantee closed-network traffic.

## Intended subnet roles

| Key | Example | Future role |
|---|---|---|
| app_gateway | 10.240.0.0/24 | Private WAF_v2; feature registration, network isolation and routing review are still OPEN |
| app_integration | 10.240.1.0/26 | App Service outbound integration; not an inbound App Service Private Endpoint |
| private_endpoints | 10.240.2.0/27 | PaaS Private Endpoints; no PEs or Private DNS zones created here |
| container_apps | 10.240.4.0/23 | Container Apps workload-profiles environment; actual environment pending |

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
- BackOffice AI: docs/ARCHITECTURE_JA.md, docs/STATUS_JA.md and infra/azure-resource-inventory.json.
- Local T35 isolation tests (1,097 passed) are not Azure resource acceptance.
