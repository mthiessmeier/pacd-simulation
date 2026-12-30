# Finding controlled counterparts for two review rules

Use the existing [pinned comparison plan](DEVELOPMENT_COMPARISON_PLAN_v1.0.md)
and the same clean producer checkout for every read.

```text
pacd-sim metrics --plan PLAN --plan-sha256 PIN --controlled-counterparts
```

This opt-in diagnostic adds `controlled_counterparts` and the existing
[resource audit](RESOURCE_AUDIT.md) to the report digest. It reads synthetic
`NON_REPORTABLE_DIAGNOSTIC` episodes. R-FM-036 asks for a reconstructible
control or a bounded explanation of its absence. WP00, WP01 and the WP10
review rules supply that evidence here. Broader WP10 coverage, WP11–14
protocol choices and an independent fairness review remain open.

## Enroll four separate occurrences

Use a v3 plan with one of `diagnostic_guarded_adverse.yaml` or
`diagnostic_guarded_benign.yaml`, the same development registry and seed,
and `configs/metrics/diagnostic_comparison_contracts.yaml`. Use the preflight
values for each condition's native contract. Assign each slot its own cell,
attempt and invocation. Pin the whole plan before launching any slot.

| Mode | Defender file | Condition |
| --- | --- | --- |
| system_level | static_review.yaml | static_signal_review_v1 |
| system_level | pacd_corroborated_review.yaml | pacd_corroborated_review_v1 |
| controlled | pacd_corroborated_review.yaml | pacd_corroborated_review_v1 |
| controlled | static_review.yaml | static_signal_review_v1 |

Each rule can request human review under the common policy, oversight
settings and duplicate gate. [Static review](../../src/pacd_sim/defenders/baselines/static.py)
can act on the first elevated reading. [Corroborated review](../../src/pacd_sim/defenders/pacd/corroboration.py)
waits for a later elevated tick for that subject. Follow the condition's
`definition_sha256` and producer revision for the versioned difference
(R-FM-032). The separate [specialist pair](SPECIALIST_INPUT_PARITY.md)
runs **both** rules in each arm and changes arbitration. Its successful
POL-007 match cannot replace either ordinary review condition.

## Read the comparison

1. Join all three attempt lists by `attempt_id`. The registered rows supply
   status, reason, mode, observed inputs and retry lineage. The resource audit
   links each verified occurrence to the manifest, both physical raw files,
   decision rows and proposal counts. A missing or invalid occurrence has
   no measured deliveries.
2. `system_pairs` enumerates every two system-level attempts with distinct
   native conditions and a common declared context. That context includes
   all governed inputs except the condition, plus scenario, script, revision,
   seed, registry and calculation identity. This is a reconstruction from
   pinned membership. The plan does not declare a statistical pairing.
   An original failure and a retry keep separate places. Legacy declarations
   and singletons retain an `unpaired_reason`. Check `matched_system_pairs`
   and `declared_system_pairs` separately. With no declared pair both counts
   are zero.
3. `controlled_attempts` maps each system attempt to **all** its verified
   controls. Each control must reproduce the original full inputs, condition
   and ordered deliveries. Both rules must share access and deliveries.
   Each expected decision emitter must cover every delivery. Recompute the
   delivery digest from the ordered list of `tick`, `subject_id` and `signal`
   objects. The read uses the same verified snapshot as the resource audit.
4. When the mapping is null, inspect the pair's `reason`, each slot's
   `exclusion` and its `excluded_controls`. A slot may have a same-rule
   control while its partner lacks one. A change of script or seed can
   preserve all visible readings and still invalidate the correspondence.
   Incompatible calculation identities withhold the comparison.

For R-FM-034 and R-FM-053–055, read per-attempt proposal counts, process
nanoseconds and peak resident bytes with their measurement status.
The governed four-reading fixture can produce four static offers and two
corroborated offers even though both submit one. Offers record observed
work. Capacity requires a separate allocation. `budget_review` names missing
limits and recorded differences
across the linked attempts. Hardware assignment, decision CPU and memory
quotas and a dedicated planning allowance remain unmeasured here.
`capacity_parity` stays null. A correspondence establishes only the bounded
input and action checks. It supplies no causal effect or fairness verdict.

Run `python -B -m pytest -q tests/scenario/test_counterparts.py` for the
pinned launch, replay, failed original, repeated controls, foreign peer,
legacy declaration and unequal access cases. The test fixtures retain
the pinned plans and selected reports in their isolated workspaces.
