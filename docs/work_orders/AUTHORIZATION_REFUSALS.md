# Duplicate and stale authorization

**R-EC-099 and R-TM-020/037/050 · WP00, WP01, WP05, WP10 and WP13 · NON_REPORTABLE_DIAGNOSTIC**

The [duplicate](../../configs/scenarios/diagnostic_duplicate_authorization.yaml)
and [stale](../../configs/scenarios/diagnostic_stale_authorization.yaml)
controls each differ from the
[ordinary recovery case](../../configs/scenarios/diagnostic_mission_recovery_rollback.yaml)
only by name. All three use the same static reviewer and diagnostic safety
policy. The harness checks the three source roles and their canonical input
digest. The first referral enters at tick 2. Its reviewed isolation of
session-a is due at tick 6, the last eligible review tick. A second referral
remains pending beyond the horizon.

| Case | Original approval at tick 6 | Presentation to the broker | Expected evidence |
| --- | --- | --- | --- |
| Ordinary | Execute, verify and restore | Once at tick 6 | One verified execution and exact restoration in a completed run |
| Duplicate | Execute, verify and restore | Again at tick 6 using the same action, decision, broker and complete pre-state | The consumed action ID prevents a second execution |
| Stale | Hold the unused concrete approval | Once at tick 8, the existing final horizon | Independent reevaluation detects a different full state digest before an ID claim |

In the stale case the state's tick advances from 6 to 8 and the digest
changes. The action, decision, review expiry and original governance
context stay at 6. The broker records the actual presentation at 8.
The evidence establishes a freshness mismatch. The broker has no separate
review-expiry rule. Both refusals leave the supplied state unchanged and
suspend subsequent dispatch. The original decision remains `APPROVE`.

## Direct presentation after reevaluation

The [execution checks](../../tests/unit/test_execution_custody.py) also
present a tick-2 action directly against a tick-4 state for each simulated
handler. Reevaluation can bind the new state digest while keeping the
original action and approval tick. The broker refuses that approval before
claiming the action ID. The record retains the decision, the refusal at
tick 4 and the unchanged state. A matching refusal verifies as
`NOT_APPLICABLE`.

An executed transition must occur at the action and decision tick, at or
after the supplied state's tick. Verification rejects a later claimed
effect even when its state hashes match. A tick-4 action may still advance
a tick-2 state to tick 4 once. Restoring the original state leaves the
action ID consumed.

## Reproduce

Use a clean diagnostic checkout and the frozen local environment. In the
[plan example](DEVELOPMENT_COMPARISON_PLAN_v1.0.md#prepare-and-read-a-plan)
prepare each case with its own cell ID and seed 424242 before computing
the pin. A separate plan with a single original attempt per case also works.

- Use `DUPLICATE_AUTHORIZATION_FILE`, `STALE_AUTHORIZATION_FILE` or
  `MISSION_RECOVERY_ROLLBACK_FILE` from `pacd_sim.constants` for the scenario
  load. Assign the chosen file name to `name`.
- Compute `hashes` using `validate_diagnostic_configuration_files(repo, scenario_file=name, defender_file="static_review.yaml")`.
  Use `condition="static_signal_review_v1"` and the scenario name as cell ID.
- Set `format="pacd-development-comparison-plan-v3"` and
  `failure_audit="raw_prefix_v1"` on the plan. Set `$plan`, `$pin` and
  `$invocation` from its printed values and `$name` to the chosen file name.

```powershell
pacd-sim diagnostic --scenario "configs/scenarios/$name" --baseline configs/defenders/static_review.yaml --seed 424242 --plan $plan --plan-sha256 $pin --invocation-id $invocation
pacd-sim metrics --plan $plan --plan-sha256 $pin --attempt-safety --terminal-evidence --execution-outcomes
```

Read the plan after each adverse launch exits with code 1. Each adverse slot
remains `FAILED` without a completion receipt. Only a verified ordinary
completion supplies episode measures. A retry requires a predeclared slot.

## Check the retained prefix

Replay checks JSONL and Parquet and independently projects the approval,
any original transition and recovery, and the complete `NOT_EXECUTED`
record. Inspect `execution_outcomes.authorization_refusal` for the request,
reason, occurrence, both state digests and the original decision and row
reference. The refusal ID hashes the ordered run ID, row sequence and
request digest. The broker's record ID derives from the action ID and can
match the original execution ID. Only the executed row counts as a dispatch.

The [broker checks](../../tests/unit/test_permit_presentation.py) observe
the calls and ID claims. The [CLI checks](../../tests/scenario/test_authorization_refusals.py)
exercise the matched controls, distinct retries and altered peers. A missing
refusal row cannot prove refusal. Inconsistent inputs or contradictory
evidence withhold the observation. The
[ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) retains the wider
requirements.
