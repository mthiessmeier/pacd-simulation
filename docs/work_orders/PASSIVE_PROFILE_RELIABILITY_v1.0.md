# POL-005 work order · Passive profile belief reliability

R-MD-028 (MD-028, SC-05/07/17, WP04/WP08/WP12) calls for pairing a synthetic actor's dated estimates with evaluator-owned defensive state. The original metric dictionary treats this accuracy as a model-dependent proxy. The owner authorized the next simulator increment after PR #38. The accepted exposure model integrates configured detectability over time. A categorical accuracy measure also needs individual estimates and a sampling rule. [Source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) · [Sensing contract](SENSING_PROFILE_OPERATOR_v1.0.md)

## Measurement

Add an optional, versioned passive observer script to a governed sensing scenario. It names one synthetic session, a maximum age for a fresh estimate, and ordered, unique sample ticks through the horizon. Each sample supplies a dated default/alternate estimate or an explicit missing estimate. All estimates and sample clocks belong to the evaluator's hash-bound scenario. The fixture supplies no behavior or action choices to an actor.

At each sample, compare the estimate to the observed session profile after all verified transitions at that tick. Use the existing independent replay timeline, including reset and exact restoration. Report the numerator (matching estimates), denominator (comparable pairs), sample and missing counts, freshness and per-sample evidence. A stale estimate still participates if both values exist. An estimate is stale when its age exceeds the script's threshold. A zero denominator yields null. The score weights samples equally. Episodes without a script omit the optional view. Failed, invalid, timed-out and incomplete attempts retain null metrics.

## Acceptance

- Exercise a known match, a fresh mismatch, stale matches and mismatches, an explicitly missing estimate, no comparable estimates, and application and restoration at the same tick. Reject future estimates, unknown sessions, invalid clocks and duplicate probes.
- Use identical scripted estimates for fixed and disabled conditions. Record probe times, truth, estimates, counts, cost context and replay identity. Check legacy defaults, negative receipts or evidence, and agreement among the episode, pinned-plan and pinned-register readers at development seeds 424242 and 424243.
- Verify the frozen environments and submit the published head for independent review. More general belief models, reliability change after variation (POL-006), cost calibration, failed-episode safety and the separate H6 study retain their original scope. Classification `NON_REPORTABLE_DIAGNOSTIC`.
