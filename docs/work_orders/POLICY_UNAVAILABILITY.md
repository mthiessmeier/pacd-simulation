# Policy unavailability after review

**R-EC-096 · WP00, WP01, WP05, WP06, WP10 and WP13 · NON_REPORTABLE_DIAGNOSTIC**

The [outage scenario](../../configs/scenarios/diagnostic_policy_unavailable.yaml)
differs from [review contention](../../configs/scenarios/diagnostic_review_contention.yaml)
only by name. The harness checks the exact scenario, static reviewer and
diagnostic safety policy. The existing review queue admits one request and
refuses another for capacity at tick 2. At tick 4 the reviewer approves
isolation of session-a. The concrete authorization gate checks the submitted
state against the current state, the policy binding and the current snapshot.
Only then can this control return the synthetic unavailable response.

## Reproduce the control

Use a clean diagnostic checkout and the frozen local environment.
In the [development plan example](DEVELOPMENT_COMPARISON_PLAN_v1.0.md#prepare-and-read-a-plan)
make these changes before computing the pin.

- Substitute `POLICY_UNAVAILABLE_FILE` from `pacd_sim.constants` for
  `DEFAULT_SCENARIO_FILE` in the import and the scenario load.
- Compute `hashes` with `validate_diagnostic_configuration_files(repo, scenario_file=POLICY_UNAVAILABLE_FILE, defender_file="static_review.yaml")`.
- Set `condition="static_signal_review_v1"` and `cell_id="policy-unavailable"`.
  Keep only the original attempt with seed 424242.
- Set `format="pacd-development-comparison-plan-v3"` and
  `failure_audit="raw_prefix_v1"` on the plan. Save the printed path,
  canonical digest and invocation ID as `$plan`, `$pin` and `$invocation`.

```powershell
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_policy_unavailable.yaml --baseline configs/defenders/static_review.yaml --seed 424242 --plan $plan --plan-sha256 $pin --invocation-id $invocation
pacd-sim metrics --plan $plan --plan-sha256 $pin --attempt-safety --terminal-evidence --execution-outcomes
```

Expect exit code 1 from the launch. The worker suspends dispatch and the
attempt stays `FAILED` without a completion receipt. Read the plan after the
failure. A predeclared retry retains the outage. Use a separate cell with
`REVIEW_CONTENTION_FILE` and its own hashes to observe the same request
execute and verify under ordinary conditions.

## Interpret the retained prefix

Replay checks both raw peers against an independent reconstruction.
The terminal pair is `approved` and `authorization_failed`. Inspect
`execution_outcomes.policy_unavailability` for `governor_available=false`,
one attempted evaluation at `post_review`, request, action, policy and
snapshot digests, and identical before and after state digests. The incident
ID is the canonical SHA-256 of the ordered run ID, row sequence and request
digest. Each retry therefore has its own occurrence.

The observed prefix has no concrete policy decision or dispatch. It supports
no estimate of outage duration, recovery, service reliability or whole-episode
outcomes. A shorter prefix, generic error or timeout cannot establish this
observation. [Injected faults](GOVERNOR_FAILURE_CONTROLS.md) remain separate.

The [direct checks](../../tests/unit/test_unavailable_evaluation.py) and
[CLI checks](../../tests/scenario/test_policy_outage_control.py) also cover
R-TM-034/037/048 and R-MD-112/113/114 within this fixture. The
[ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) retains the
broader requirements.
