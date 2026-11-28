# WP02/WP12 work order · Defensive collateral mission cost

MIS-005 asks for weighted mission degradation attributable to defensive actions. Its source row MD-021 (requirement R-MD-021, SC-02/17) requires an explicit attribution assumption. The existing guarded replay can identify the particular request, approved action and verified execution that first made each binary mission unavailable. This development measure covers that mechanism. [Source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv)

## Measurement contract

Use `pacd-sim metrics --mission-collateral` with a run directory, a pinned plan or a pinned register. An eligible verified completion supplies `metrics.guarded_review.mission_collateral`. The view is opt-in and requires the guarded `required_dependencies_v1` timeline.

The model `guarded_outage_onset_v1` assigns a continuous outage to the defensive transition that opened it. Snapshot membership at reset establishes which missions are already down. Those ticks remain unattributed until restoration. A later action that leaves a mission down inherits none of the earlier outage. Restoration ends ownership. A subsequent new outage receives its own owner. A rollback is a transition of the same bound action. Actions with zero measured cost remain visible, including an isolation reversed within the same tick. A pending or denied request contributes no execution row.

For every half-open interval from reset to the verified horizon, multiply its duration by the scenario criticality of each unavailable mission. Sum the products for outages owned by verified defensive actions to obtain weighted cost. Report the remaining weighted loss separately. Together these account for the binary mission loss integral. The exposure denominator is horizon times the sum of the criticalities. The exact cost fraction is null for zero exposure. Per-mission ticks and per-action identities preserve which losses contributed. Failed, timed-out, invalid and incomplete attempts retain their dispositions and null metrics.

## Development checks

1. Compare the same scripted adverse observations under two review responses. The denial fixture differs from the existing approval fixture only in its name and review response. Both have a mission weighted 0.8 and horizon eight. Under static review the approved isolation interrupts four ticks (cost 3.2). Under corroborated review it interrupts three (cost 2.4). Denial costs zero in both.
2. Use the shared-cloud-down fixture to distinguish an initially unavailable command mission (four weighted ticks unattributed) from a later operations interruption (one weighted tick under static review). Check same-tick rollback, zero exposure, multiple actions and restoration. Verify that action identifiers match authenticated execution records.
3. Bind fixtures and controls to the exact candidate in the existing comparison plan using development seeds 424242 and 424243. Check episode, plan and register readers, missing measurements, same-seed replay, compatibility of prior output and store integrity.
4. Run the frozen project suite, reconstructed environment and separate review. This is a diagnostic development measure under the current author instruction. The observation script does not model independent adversary-driven mission transitions. Mixed causal mechanisms, graded degradation, calibrated harm weights and separate failed-episode safety remain open. [Remaining plan](../REMAINING_IMPLEMENTATION_PLAN.md)
