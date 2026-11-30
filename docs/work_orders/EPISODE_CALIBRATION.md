# Staged synthetic calibration

R-MD-092 and draft dictionary entries CAL-001 through CAL-004 use the evaluator-only `diagnostic_episode_calibration.yaml` profile with the governed repeated-readings scenario. The campaign selected this diagnostic staging and these calculation rules under delegated engineering authority. The source dictionary remains a draft. Protocol adoption, validation against observed compromise, independent study populations and reportable analysis require separate authority.

Each delivered observation produces a distinct stored forecast of the subject's compromise at that delivery tick. The developmental evaluator declares the synthetic binary reference separately from the sensor and defender. It identifies the event, subject, issue tick and label-release tick. It scores an issued forecast only when the label is available by the verified episode horizon. Labels scheduled beyond the horizon and forecasts without declarations stay in the issued population with separate reasons and null outcomes. Tied forecasts retain order and occurrence identity. No denominator assumes these repeated forecasts are independent samples.

The `episode_calibration_v1` raw terminal declaration binds the metric and scenario sources. The verifier replays the whole episode. Both native episode files retain a canonical `calibration_json` field and the public verified reader exposes `calibration` for eligible attempts. Each forecast names its source and forecast sequence and semantic row digest. The receipt binds the original physical peers. The episode binds its study, configuration, seed, condition, code revision and full raw semantic hash. The harness keeps the evaluator labels out of sensor and defender inputs.

| Draft measure | Calculation for this fixture |
|---|---|
| CAL-001 | Mean squared error against the eligible binary labels. Preserve the exact sum and mean. |
| CAL-002 | Count each eligible forecast in a lower-inclusive probability bin, including 1 in the final bin. Weight the absolute per-bin calibration gap by its eligible share. Keep empty bins with null means. |
| CAL-003 | Clip probability to the declared interval before natural logarithm. Report the clip count and mean, rounded with 34 decimal digits and ties to even. |
| CAL-004 | Confidence equals the larger binary class probability. Predict positive at a probability of at least one half. Include equality at each confidence threshold. Record covered, abstained, correct and eligible counts, coverage and conditional accuracy. This is a hypothetical threshold rule. |

The five-occurrence fixture has two different forecasts at tick 3 for the same subject. One later forecast is unlabelled and one has a release after the horizon. `tests/scenario/test_native_calibration.py` checks the full verified views, physical regeneration, independent calculations, endpoint clipping, threshold and bin ties, empty populations and tampered raw forecasts. `NON_REPORTABLE_DIAGNOSTIC`.
