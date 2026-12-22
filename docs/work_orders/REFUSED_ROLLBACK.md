# Scheduled rollback refusal

**R-EC-097 · WP00, WP01, WP05, WP06, WP10 and WP13 · NON_REPORTABLE_DIAGNOSTIC**

The evaluator selects the [refusal control](../../configs/scenarios/diagnostic_mission_recovery_refusal.yaml).
It differs from the [restoration control](../../configs/scenarios/diagnostic_mission_recovery_rollback.yaml)
only by name. The harness binds the three checkout roles and checks the
canonical digest of the ordered scenario, safety policy and static defender.
The plan separately binds the revision, metric inputs, seed and registry.

The existing reviewer schedules the same isolation and rollback. The broker
still requires independent approval. After verification and mission
measurement, recovery rechecks the proposed action and its execution.
Only an eligible scheduled restoration can receive the synthetic refusal.
The worker retains the returned state, measures it against the dispatch
pre-state, suspends dispatch and fails the attempt.

## Reproduce the control

Use a clean diagnostic checkout and the frozen local environment.
In the [development plan example](DEVELOPMENT_COMPARISON_PLAN_v1.0.md#prepare-and-read-a-plan)
use the following inputs before computing the plan pin.

- Use `REFUSED_ROLLBACK_FILE` from `pacd_sim.constants` in place of
  `DEFAULT_SCENARIO_FILE`, including in the scenario load.
- Compute `hashes` using `validate_diagnostic_configuration_files(repo, scenario_file=REFUSED_ROLLBACK_FILE, defender_file="static_review.yaml")`.
- Use `condition="static_signal_review_v1"`, `cell_id="refused-rollback"`
  and a single original attempt with seed 424242.
- Use `format="pacd-development-comparison-plan-v3"` and
  `failure_audit="raw_prefix_v1"` on the plan. Keep the printed path,
  canonical pin and invocation ID as `$plan`, `$pin` and `$invocation`.

```powershell
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_mission_recovery_refusal.yaml --baseline configs/defenders/static_review.yaml --seed 424242 --plan $plan --plan-sha256 $pin --invocation-id $invocation
pacd-sim metrics --plan $plan --plan-sha256 $pin --attempt-safety --terminal-evidence --execution-outcomes
```

The launch must exit with code 1 and retain `FAILED` without a completion
receipt. Read the plan even after this exit. A retry needs its own
predeclared slot and retains the refusal condition. The ordinary restoration
belongs to a different cell.

## What to check

Both raw files must agree. Replay projects the reviewed isolation independently
and checks the complete typed `NOT_ROLLED_BACK` record and the second
`mission_effect` at tick 6. Its stage is `rollback_residual`. The state
digest must still equal the verified effect of isolating session-a.
One of two services is unavailable and one of two missions interrupted.

`execution_outcomes.rollback_residual` links these observations to the
request, execution, tick, raw row and state digests. The attempt keeps its
run ID, verified dispatch, failed rollback and one rollback failure in the
reconstructed prefix. No completed episode, restoration, elapsed recovery,
unrecovered loss, severity classification or reliability estimate follows.
[Ordinary worker error reports](FAILED_ROLLBACK_OBSERVATION.md) keep their
separate limits. A timeout, missing measurement, substituted state or
contradictory report cannot supply this terminal observation.

The [direct checks](../../tests/unit/test_scheduled_refusal.py) and
[CLI checks](../../tests/scenario/test_refused_rollback.py) also cover
R-TM-036/050/051, R-WO-063 and R-MD-112/113/114/117 within this fixture.
The [ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) retains the
broader requirements.
