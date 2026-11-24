# Proposed Azure Resource Architecture (Not Approved)

Baseline date: **2026-11-24**. This document describes a **hypothetical target architecture**, not an inventory of deployed Azure resources.

## Logical Topology

~~~text
PC / iPhone / Android (42 test personas)
       | Corporate VPN / ExpressRoute (existing shared gateway or new)
       v
Private Application Gateway (WAF_v2)
       | HTTPS / private route
       v
Linux App Service: Web UI and API
       |-- Azure Blob Storage  : Original documents and derivatives
       |-- Cosmos DB for NoSQL : Metadata, access-control lists and jobs
       |-- Azure AI Search     : Authorization-filtered search
       +-- Azure Service Bus   : Asynchronous queues
                    |
                    v
           Azure Container Apps Worker
                    |-- Document Intelligence : OCR and document parsing
                    +-- Azure OpenAI          : Summarization and embeddings

Supporting components: Key Vault / Managed Identity / Private Endpoints
                       Private DNS / Log Analytics / Application Insights / Azure Monitor
~~~

## Required Security Properties

- Prefer private connectivity for Azure PaaS data planes. Separately design and approve exceptions for public network communication, the management plane, identity services, and monitoring.
- Configure App Service Private Endpoint **inbound** access separately from outbound **VNet Integration**.
- Use Microsoft Entra ID for users and Managed Identity for Azure-to-Azure connections as a default. Enforce user, department, and role document ACLs consistently in applications, APIs, and search.
- The canonical confidentiality classification model (REQ-073) is **not approved**. Do not treat the T35 v3.5 mock labels as an approved production model.
- Enforce authorization across search hits, originals, summaries, caches, and access following ACL revocation for the same document.
- Never write document bodies, tokens, or confidential credentials into access or operational logs.
- The decision to use customer-managed keys (CMK), retention schedules, disaster recovery, RTO/RPO, Azure region, SKUs, and model quotas is still pending.

## Deployment Separation Policy

- The initial proposal uses App Service for the Web UI and API and Container Apps for summarization workers. AKS is not needed at this stage.
- Prioritize separation of accountability and data across dev, uat, and prod. Reuse of shared networking or monitoring requires explicit review.
- Infrastructure as Code (Terraform) is a separate implementation phase. This repository's JSON resource inventory is **not** the output of Terraform plan or apply.

## Source and Approval Scope

This document consolidates the previously discussed Azure resource list, the 78 system test requirements including REQ-073 and REQ-074, and the 2026-11-10 **Azure Private Web/AI Platform Build and Security Verification Runbook**.

The source runbook and resource list are **design references**, not evidence of formal architecture approval or actual Azure provisioning.
