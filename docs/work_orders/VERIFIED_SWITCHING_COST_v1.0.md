# POL-004 work order · Verified switching cost

MD-027 defines switching cost as the sum of explicit costs from variation and leaves calibration open. R-MD-027 requires versioned accounting, hand-calculated repeated and distinct switches, and inspectable benefit and mission costs. The owner authorized the next simulator increment following PR #37. The current governed action is a reversible sensing-profile change with at most one application per episode. [Source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) · [Remaining plan](../REMAINING_IMPLEMENTATION_PLAN.md)

## Accounting

Expose `metrics --switching-cost` on the existing verified episode, development-plan and attempt-register readers. For each verified application, report the request digest, concrete action and execution IDs, simulated tick and two cost components. Match the retained action price in the pending binding to its verification. The wire field `mission_cost` holds the same normalized price used by sensing selection and the operational budget. Charge it once. A repeated choice, a withheld or unsuccessful application, and a successful restoration incur no additional charge. Restoration keeps the original charge.

For mission cost, join each switch to its verified MIS-005 outage-onset attribution by request, action and execution. Sum the matched criticality-weighted mission-ticks separately from normalized operational spend. Ordinary containment and pre-existing outages have their own attribution. A modeled empty sum is zero. An absent cost model or a missing component makes the corresponding total null. Report the existing alternate-profile duration, expected known-profile ticks and horizon alongside costs so exposure can be compared at equal modeled conditions. These quantities support development comparisons only.

## Acceptance

- Trace a repeated choice and two verified applications at distinct prices through the accounting projection. Compare against hand sums, including restoration, zero cost, a mismatched mission attribution and unrelated mission loss.
- Check the governed nominal and costly cases, disabled choices, same-tick rollback, legacy and all registered failure statuses. Check all three readers, previous options, a pinned repeat and the immutable run records. Retain both frozen test runs and independent exact-head review.
- Runtime observations use the existing single-opportunity contract. The multi-application arithmetic check uses a controlled stream. Multiple runtime opportunities, other operator classes, coordination, calibration, failed-episode safety and the separate H6 study retain their scope. Classification `NON_REPORTABLE_DIAGNOSTIC`.
