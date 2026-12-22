# Failed rollback in a captured diagnostic attempt

**WP05 and WP13 development slice · NON_REPORTABLE_DIAGNOSTIC**

The [source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) retains
R-EC-097, R-TM-036 and R-TM-051. WP00 supplies scope and evidence controls.
WP01 supplies the pinned plan, occurrence identity, failed status and captured
raw peers. WP05 and WP06 supply the [execution records](EXECUTION_CUSTODY.md)
and review schedule. This work extends the [failed prefix reader](RAW_EVENT_PROVENANCE.md)
for one observed outcome.

## Which facts can be reconstructed

A planned diagnostic may stop after a simulated execution, independent
verification and mission measurement. The scheduled recovery can return
`NOT_ROLLED_BACK`. Its worker record uses the field
`restored_state_digest` for the digest of the state it returned, including
when restoration failed.

Use `metrics --plan PLAN --plan-sha256 PIN --execution-outcomes` on an existing
plan that requested `raw_prefix_v1`. The additional observation requires a
captured, unreceipted `FAILED` attempt with both raw peers and the original
controlled inputs. The reader must reconstruct every row before the last one.
The last row must be a guarded failure at exactly the scheduled restoration
step. The reader checks the row envelope and rebuilds the entire expected
refusal from the schedule and preceding execution effect. The action,
execution, rollback and request identifiers, versions, tick, disposition,
reason, explicit false restoration flag and residual digest must match.
An exception at that call keeps its existing, separate representation.

| Field in the execution outcomes | Interpretation |
| --- | --- |
| `evidence.replayed_row_count` | Number of independently reconstructed rows, excluding the terminal report. |
| `pre_recovery_mission_effect` | Source row, tick, state digests and interrupted and total mission counts at the preceding execution. |
| `worker_error.kind` | `worker_reported_rollback_refusal` for a typed refusal or `worker_reported_rollback_exception` for an exception. |
| `worker_error.reported_residual_state_sha256` | The refusal reports the same digest as the replayed post-execution state. |
| `rollback_effect_verified` | False. The final worker row cannot establish the actual state after recovery. |

The replayed prefix ends before recovery. Its rollback count therefore retains
`not_observed_in_prefix`. The worker observation stays beside the prefix. A
failed episode has no completed metrics or receipt. Safety totals remain
unknown. A successful retry occupies its own slot and leaves the failed
attempt visible.

## Diagnostic controls and limits

The [scenario checks](../../tests/scenario/test_failed_rollback_observation.py)
exercise the shipped mission-recovery rollback fixture with static review.
A test substitutes a failed verdict at the independent recovery recheck.
The normal rollback implementation then returns its typed refusal. The
earlier execution interrupts one of two synthetic missions. The matched retry
restores the state. Rehashed peers with contradictory identities, types,
digests, timing or status must withhold the observation.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/scenario/test_failed_rollback_observation.py tests/scenario/test_execution_outcomes.py tests/scenario/test_failed_prefix.py
```

The interruption count describes the last verified transition. It cannot
establish post-failure severity, recovery duration, unrecovered loss or
rollback reliability. No other partial restoration model, severity scale,
safety denominator, terminal authority decision or requirement closure
follows from this slice.
