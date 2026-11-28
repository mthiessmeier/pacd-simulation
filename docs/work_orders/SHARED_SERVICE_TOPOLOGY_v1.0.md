# WP02 work order · Shared service dependencies and mission continuity

R-EC-022 calls for endpoints, SaaS systems, cloud services and mission-critical applications. R-WO-076 and R-TM-013 connect enterprise state to deterministic reset and mission effects under SC-01, SC-02 and SC-15. The current loader accepts typed assets and required dependencies. The derived graph should retain the configured asset kind so a reader can identify the entities that support each mission. [Requirement ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv)

## Topology

Operations can use either a local endpoint service or a SaaS service. Command depends on one application service. The SaaS system and the command application share a cloud dependency. Session A supplies the local endpoint. Represent each asset, service and mission separately with the existing records and relationship types. The graph shows the configured kind. The existing binary evaluator computes availability from the asset states, required edges and alternative supporting services.

The charter names the systems but leaves provider behavior and degradation rates unspecified. Use three synthetic fixtures with identical topology, two benign events and an eight-tick horizon. The two adverse fixtures each change one intrinsic Boolean and the scenario name. The static guard isolates session A at tick six. The corroborating guard has no matching dispatch in this fixture.

| Initial condition | Static guard, command / operations available ticks | Corroborating guard, command / operations available ticks |
|---|---|---|
| Nominal | 8 / 8 | 8 / 8 |
| SaaS down | 8 / 6 | 8 / 8 |
| Shared cloud down | 0 / 6 | 0 / 8 |

## Acceptance

1. Inspect the four asset kinds and positive dependencies in the derived graph. Both graph modes must expose each configured kind. Check the complete unavailable membership under individual and simultaneous asset faults. Isolate and restore session A and verify the original state digest.
2. Use the governed diagnostic and verified metrics readers to check mission-specific numerators, eight-tick denominators and outage intervals. Distinguish an outage present at reset, a tick-six interruption, and continuous availability. A missing attempt has null metrics.
3. Pin both conditions and both development seeds (424242 and 424243) across the three scenarios. Include a distinct same-seed replay, a legacy control and an unlaunched attempt. Reconcile raw transitions, episode, plan and register results. Retain configuration and code identities and verify store integrity across reads.
4. Run the frozen suite and quality checks. Record independent review of the exact public draft. Owner authorization covers the PR #29 merge and this development increment under AGENTS.md, DEC-038 and D-017.

The fixtures exercise deterministic binary faults at initialization and guarded session changes. Provider-internal behavior, graded degradation, asset-specific repair actions, privilege and trust semantics, calibration, failed-episode safety and the separate H6 human study retain their existing acceptance criteria. Classification `NON_REPORTABLE_DIAGNOSTIC`. [Remaining plan](../REMAINING_IMPLEMENTATION_PLAN.md)
