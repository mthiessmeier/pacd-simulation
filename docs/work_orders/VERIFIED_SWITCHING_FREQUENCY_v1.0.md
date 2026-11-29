# POL-003 work order · Verified switching frequency

MD-026 defines policy or operator changes per unit simulated time and requires companion costs. R-MD-026 calls for the prior and next state, timing, exposure and unchanged-choice controls. The active policy is fixed for each governed episode. The executable sensing contract currently admits one default-to-alternate profile change and its exact restoration. Measure these changes under the owner's continuation authority after PR #36. [Source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) · [Remaining plan](../REMAINING_IMPLEMENTATION_PLAN.md)

## Development definition

Add `metrics --switching-frequency` to the verified episode, pinned-plan and pinned-register readers. Count each verified profile application and each successfully matched restoration. Retain their audit order, tick, prior and next profile, request digest, concrete action and execution IDs. A switch and restoration at the same tick count twice and occupy zero ticks in the alternate profile. Choices that preserve state, unsuccessful transitions and ordinary containment contribute zero.

Exposure runs from tick zero through the episode's verified manifest horizon. Divide transition count by elapsed simulation ticks. Positive exposure with no transitions yields a measured zero. Zero exposure yields a null rate with the observed numerator retained. Incomplete, failed, timed-out and invalid attempts retain null metrics. A legacy unguarded completion omits the view.

Accompany the rate with the existing modeled sensing switch charge and realized episode mission unavailability. The charge applies once per verified application under the current contract. The mission measure covers all unavailable mission-ticks in the episode, including pre-existing outages. Each cost keeps its units and missing measurement stays null. No causal attribution or common cost scale is assumed.

## Acceptance

- Check the timing and direction of forward and return changes, including same-tick rollback. Check positive exposure with a withheld choice, ordinary isolation and zero exposure.
- Assert costs for nominal and costly switches, zero spend on withheld choices, measured mission loss on isolation and null for an unavailable cost model.
- Exercise all three installed readers, a pinned repeat, an unlaunched slot, the failure statuses and compatibility with earlier options. Record the frozen tests, command and input identities, and independent review evidence for the published branch.
- Policy portfolios, five further classes, coordinated changes, calibrated costs, failed-episode safety and H6 retain their registered scope. This definition supports `NON_REPORTABLE_DIAGNOSTIC` use.
