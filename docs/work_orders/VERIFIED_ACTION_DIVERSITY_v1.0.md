# POL-002 work order · Verified action diversity

MD-025 defines action diversity over verified polymorphic actions. R-MD-025 (SC-07/17, WP07/WP08/WP12) requires two hand-computed distributions, an empty episode, repeated no-op proposals and separate churn reporting. The draft leaves the index open. This development increment selects the empirical Gini–Simpson index by concrete action type. The owner authorized this simulator increment and a public review draft after PR #35. [Source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) · [POL-001 work order](POLYMORPHISM_CLASS_COVERAGE_v1.0.md)

## Measurement

Use the accepted POL-001 mapping and verified request/action match. Every qualifying execution contributes one observation of its concrete action type. Execution IDs distinguish occurrences. Two executions of the same type remain one histogram bin even if their targets or execution IDs differ. The option `metrics --action-diversity` applies to verified guarded completions through the installed episode, pinned-plan and pinned-register readers. The default and the existing POL-001 view retain their bytes.

For N verified executions with type counts nᵢ, report the probability that two independent draws with replacement have different types. The numerator is N² − Σnᵢ² and the denominator is N². Report both integers and the quotient. N = 0 gives an undefined value. One or more executions from a single type give a measured zero.

Separately report verified applications, applications beyond the first of each type, verified restorations and their total state transitions (applications plus restorations). Bind each restoration to the request, concrete action and execution that was verified. Restoration preserves the historical action sample. These counts describe activity and do not score its necessity. Legacy unguarded completions omit the view. Incomplete, failed, invalid and timed-out slots retain null metrics.

## Acceptance

- Verify two type histograms by independent ordered-pair enumeration, including equal and unequal counts. Scaling all frequencies must preserve the index while increasing the activity count. Check zero observations, repeated no-ops, ordinary containment, denied, expired, unverified and restored actions.
- Verify opt-in composition and old reader bytes, failed-attempt accounting, deterministic replays, and identity binding on both pinned readers at development seeds 424242 and 424243. Check frozen suites and obtain independent reviews at the published head.
- The production catalog currently admits one polymorphic action type, the sensing-profile switch. Mixed-type arithmetic uses test inputs. Additional operators, coordination, calibrated costs and the separate H6 study retain their scope. Classification `NON_REPORTABLE_DIAGNOSTIC`.
