# POL-007 · Paired outcomes for the matched review conditions

R-MD-030 (MD-030, SC-09/14/17, WP09/WP11/WP12) defines coordination gain as a difference between matched coordinated and uncoordinated episodes. Its acceptance requires raw-derived outcomes, documented asymmetries and failed-partner handling. PR #41 supplies the two review conditions. The owner authorized this development increment after PR #41. [Requirement ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) · [Matched review contract](MATCHED_REVIEW_PROPOSALS_v1.0.md)

## Enrollment and comparison

### Matched worker resource observations

Pass `--metrics configs/metrics/diagnostic_worker_resources.yaml` at diagnostic launch with either matched review condition. Enroll that metric definition when computing each arm's expected configuration. Read a verified completed episode with `pacd-sim metrics RUN`. Its `metrics.worker_resources` record gives the actual run, condition and configuration, observed submission opportunities, offered proposals and each audited decision's sequence and row SHA-256. The planning allocation permits one submission opportunity at the third observation. The diagnostic defines no per-decision CPU quota.

Episode CPU uses the current process clock from after input validation through summary generation. Each decision interval covers the matched proposal, arbitration and gate before writing the decision audit row. Values use nanoseconds. A dedicated Windows worker reads the kernel's peak working-set bytes. Linux and macOS workers read their own peak resident set, converted to bytes using the producer's units. The peak covers process startup through the sample and includes interpreter and library memory. Shared-process test runs and unavailable kernel readings report null memory with the method. These are receipt-bound host observations. Replaying the decisions checks the identities and counts without regenerating the original clock or memory readings.

Extend the existing pinned development plan with a v2 format. Every matched-review attempt in v2 belongs to one named pair containing one coordinated and one independent attempt. Explicitly enroll retries in a new pair. Other diagnostic conditions may serve as standalone controls. Require the same controlled scenario, ordered exogenous script, revision, seed and seed registry. Each pair pins the coordinated arm's full configuration digest. For the independent arm, replace only the baseline name with the coordinated name and check that the entire canonical configuration now matches that digest. Apply the check before launch and to verified completion evidence. Preserve earlier plan, register and single-episode contracts.

At the pinned-plan metrics entry point, compare the verified decision-input traces, including the role offers and submission opportunity, across both completions. Report differences as independent minus coordinated. Positive values indicate fewer forwarded referrals or fewer unavailable mission ticks in the coordinated episode. Present both arms, both statuses, run/attempt identity, separate units and endpoint denominators. Average observed differences over eligible enrolled pairs with a measured endpoint. Keep incomplete, failed, timed-out, invalid and incomparable pairs visible. A missing endpoint yields a null difference; equal measured values yield zero. The pair is an enrolled comparison of attempts. The statistic weights each declared pair equally, including explicitly paired repeats.

## Using the plan

Set `format` to `pacd-development-comparison-plan-v2`. On the two enrolled attempt rows, set `coordination_pair.pair_id` to the same named pair and `coordination_pair.coordinated_config_sha256` to the coordinated attempt's existing `expected.config_sha256`. Keep each arm's own full digest in its `expected` record. Use a new invocation ID for every attempt. Hash the canonical plan and supply that pin to the existing diagnostic launch for each member.

Read the pair results with `pacd-sim metrics --plan PATH --plan-sha256 DIGEST`. The `paired_coordination.pairs` rows identify the two attempt IDs, statuses, checked trace digests, arm values and signed differences. Each `mean_independent_minus_coordinated` entry contains the signed sum, number of measured pairs, mean and unit. The ordinary attempt rows retain the exact expected and observed identities and per-episode metrics.

## Acceptance

- Reject malformed, reused or missing pair membership, role or scenario substitution, mismatched seed, revision, exogenous script, registry, plan pin or normalized configuration. Verify that enrollment and paired calculation use the established verifier, receipt and failure paths.
- Exercise plan-order independence of membership, retries, complete equal and unequal outcomes, missing mission data, divergent role traces and incomplete or failed partners. Verify unaffected single-episode, register and v1 plan output.
- Run the governed benign/adverse fixtures in both arms at development seeds 424242 and 424243. Retain a repeat, its unlaunched partner and a legacy control. Record the exact revision, configuration and invocation identities, full-suite results and separate reviews.

The sole intended asymmetry is the forwarding rule for eligible referrals. This scope covers the matched human-review conditions and these two endpoints. Additional operator classes, general arbitration, timing, calibration, safety-tail analysis, the full fairness freeze and the separate H6 study retain their registered scope. Classification `NON_REPORTABLE_DIAGNOSTIC`.
