# T135 -- Event Grid / Service Bus IAM route audit (offline only)

**Scope: deterministic static IAM policy and fake evidence only. No real Azure; no authenticated publisher; formal ST 0/20; Release NO-GO.**

## Inherited source and security boundary

The T134 baseline is commit f6395916b72b681816ace10878b445f11390ff2c in Draft PR #12, which remains unmerged. T131 Event Grid event claims, T132 mutable Blob tags, T133 synthetic log records and T134 fake Monitor REST query responses cannot independently authenticate the true Defender publisher. T135 reviews the identity and authorization chain as an offline policy model, not a production attestation.

Frozen Terraform source file Git blob SHA-1s:

- infra/terraform/workload/scan_events.tf: d3e2dd13ee1b55e7e142e85d6519942f7bbc9f14
- infra/terraform/workload/data_services.tf: db7b836f011d95f0f3a31e3c622c7a1e88bcb57f
- infra/terraform/workload/identities.tf: 3120b784762f18571111491775404753474ff388
- infra/terraform/workload/rbac.tf: f5d2e6d176c315fba04e392b3eca8da3a75b92ca

GitHub CI verifies these immutable *source* Git hashes. They say nothing about an Azure plan, environment, real IAM snapshots, subscriptions, or managed identities.

## Trust route and roles

1. Defender for Storage publishing service principal -> Event Grid topic: EventGrid Data Sender, role d5a91429-5739-47e2-a06b-3470a27159e7.
2. Event Grid topic system-assigned delivery identity -> Service Bus scan-results queue: Azure Service Bus Data Sender, role 69a216fc-b8fb-44d8-bc22-1f3c2cd27a39.
3. Worker user-assigned identity -> Service Bus scan-results queue: Azure Service Bus Data Receiver, role 4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0.

The Python stdlib module product/boai/event_route_audit.py implements RoutePolicy and audit_delivery_route. A synthetic policy pins distinct principal object IDs, topic and queue ARM IDs, the subscription ID and management-group ancestry. It then checks *provided* scoped identity mappings, built-in role IDs, names, permission actions, data actions, and exact assignments.

Azure built-in roles have documented bounded wildcard operations, so the code compares complete known permission lists instead of rejecting any wildcard by string. Unknown or custom role definitions, Owner/Contributor alternatives, extra senders, oversized grants, role conditions, duplicate grants, missing roles, mistaken identities, and changed endpoint settings are held. All management-group, subscription, resource-group, Service Bus namespace, Event Grid topic and queue scopes must be explicitly present in the synthetic coverage assertion. Unresolved group memberships, deny assignments, PIM eligibility and delegations also cause HOLD.

The current reviewed Terraform design sets topic local auth to false and uses a system-assigned topic identity, queue-scoped sender/receiver roles, separately gated public Event Grid publishing exception, and Service Bus local auth disabled. The static policy tests those stated properties. The design is conditional and requires environment-specific approval, which is not available.

## Maximum conclusion and test coverage

Even a perfect synthetic snapshot yields STATIC_ROUTE_CONSISTENT_UNATTESTED. A simulated snapshot may be forged or incomplete; export_complete is only a fixture assertion, never Azure-sourced evidence. In particular, no live inherited grants, management group hierarchy, Entra token claims, group graph, custom role effectiveness, credential lifetime, PIM or Defender settings are queried. A conservative HOLD may reject valid inherited read-only access. No application runtime integration or document release is performed.

All result branches preserve publisher_attested=false, defender_verified_clean=false, document_release_authorized=false, azure_environment_verified=false, document_state=PENDING_SCAN.

The standalone suite includes 81 tests for role IDs and permissions, scope coverage, inherited grants, group/PIM ambiguity, identity swapping, overprivileged assignments, missing or duplicate grants, Event Grid and Service Bus local auth configuration, endpoint substitution, missing policy fields, and never-release behavior.

Run in the repository checkout:

    cd product
    python3 -m unittest discover -s tests -p 'test_t135_event_route_audit.py' -v
    python3 -m unittest discover -s tests -q

## Next priority: T136

Perform an offline effective-risk analysis of Blob Index Tag modification permissions. Include Service scanner and application principals, inherited Storage Blob Data Owner/Contributor and custom tags/write actions, shared-key/SAS alternatives, preservation of immutable Blob identity, and negative tests. Do not enable automatic publication based on scan tags.

## Official Microsoft references

- https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/integration
- https://learn.microsoft.com/en-us/azure/event-grid/deliver-events-using-managed-identity
- https://learn.microsoft.com/en-us/azure/event-grid/authenticate-with-microsoft-entra-id
- https://learn.microsoft.com/en-us/azure/role-based-access-control/role-assignments
- https://learn.microsoft.com/en-us/azure/role-based-access-control/custom-roles
