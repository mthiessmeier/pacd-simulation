# Where mission model errors cancel

The static review fixture loses two ticks of mission A and four of mission B.
One alternative omits A’s dependency and gives B a higher weight. Both models
show a loss fraction of 1/3. A’s weighted loss falls by one tick and B’s rises
by one. The optional breakdown preserves both errors and marks the cancellation.

This local `NON_REPORTABLE_DIAGNOSTIC` check addresses R-EC-095 and R-MD-086.
It uses the [governed model study](MISSION_LOSS_INTEGRAL_v1.0.md) and
[binary recovery record](MISSION_RECOVERY_v1.0.md). The four alternatives
evaluate the same realized trajectory. The evaluator receives the alternative
models after replay. They cannot affect defender observations, decisions or
the reference state. R-MD-054 / GEN-004 remains draft.

## Read the breakdown

Use the existing diagnostic profile in a clean checkout with its frozen local
environment. Run the same inputs with `pacd_corroborated_review.yaml` for the
second governed condition. Retain each invocation and its receipt.

```text
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_service_interruptions.yaml --baseline configs/defenders/static_review.yaml --metrics configs/metrics/diagnostic_mission_model_error.yaml --seed 424242
pacd-sim verify RUN_DIR
pacd-sim metrics RUN_DIR --mission-discrepancies --recovery-distribution
pacd-sim metrics --plan PLAN_FILE --plan-sha256 PLAN_DIGEST --mission-discrepancies
pacd-sim metrics --register REGISTER_FILE --register-sha256 REGISTER_DIGEST --mission-discrepancies
```

For a [planned run](DEVELOPMENT_COMPARISON_PLAN_v1.0.md), enroll the profile
and condition before launch and supply the original plan, digest and invocation
ID to `diagnostic`. A register identifies occurrences by invocation and seed.
Only a plan verifies that each occurrence belongs to its declared comparison
cell. Both multi-run readers require the corresponding pin for this view.

Each qualifying `metrics` object gains `mission_discrepancies` in format
`pacd-mission-discrepancies-v1`. The source digest covers the verified
`mission_model_sensitivity` object. Study, scenario and variant digests
identify its inputs. The report omits the breakdown for a verified run
without that study. Failed, invalid and missing attempts retain their slots
and have null episode metrics. The option leaves raw events, summaries and
the ordinary report unchanged.

## Interpret signed errors

All differences use alternative minus reference. Each mission contributes
its unavailable ticks multiplied by its own criticality to weighted loss.
For each model separately, possible weighted ticks equal the horizon times
the sum of that model’s criticalities. A mission’s fraction contribution is
its weighted loss divided by that model’s possible weighted ticks.

| Field | Interpretation |
| --- | --- |
| `unavailable_ticks_error` | Signed difference in simulated ticks unavailable during the observed window. |
| `weighted_loss_error_exact` | Signed difference in criticality-weighted ticks for a mission or their sum for an alternative. |
| `loss_fraction_contribution_error_exact` | Difference between a mission’s two normalized contributions. The sum equals `loss_fraction_error_exact`. |
| `weighted_loss_cancellation`, `loss_fraction_cancellation` | `complete` means opposite signs sum to zero. `partial` means opposite signs leave a nonzero net difference. `none` means no opposing signs, including all zeros. |

Exact values are rational strings. If either denominator is zero, the
normalized differences and their cancellation are null. Absolute tick and
weighted-tick differences remain observable. A mission still down at the
horizon contributes its observed time, with its restoration and full recovery
duration unknown. The breakdown does not estimate effects of deploying a
different mission model.

The unit checks exercise unequal and zero denominators, malformed alternatives
and contradictory arithmetic. The scenario checks use raw source transitions,
physical CSV and Parquet peers, both review conditions and adverse custody cases.

```text
python -m pytest -q tests/unit/test_mission_discrepancies.py tests/scenario/test_mission_discrepancies.py tests/scenario/test_mission_model_error.py tests/scenario/test_native_mission_summary.py tests/unit/test_metrics_isolation.py
```
