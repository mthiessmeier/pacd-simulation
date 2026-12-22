# Reconstructing diagnostic beliefs and staged forecasts

The verifier now derives the expected wire values from delivered observations
without calling the producer's evidence normalizer, belief update or probability
accessor for those values. This checks the existing diagnostic rules. The
producer, decision thresholds, calibration population, estimator and output
formats stay unchanged. All inputs are synthetic and the classification is
`NON_REPORTABLE_DIAGNOSTIC`.

## Run and inspect

Use a clean checkout in the local workspace with its frozen environment. Replace
`RUN_DIR` with the directory printed by each successful diagnostic.

```text
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_repeated_readings.yaml --baseline configs/defenders/diagnostic_baseline.yaml --metrics configs/metrics/diagnostic_episode_calibration.yaml --seed 424242
pacd-sim verify RUN_DIR
pacd-sim metrics RUN_DIR
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_sensor_delayed.yaml --baseline configs/defenders/static_review.yaml --metrics configs/metrics/diagnostic_sensing_evidence.yaml --seed 424242
pacd-sim verify RUN_DIR --show-source-conflict
pacd-sim evidence-trace RUN_DIR --show-support
```

Repeat the calibration fixture with development seed 424243. A repeat of the
same seed can check replay. It contributes no new independent sample.

## Expected evidence and beliefs

The [reconstruction](../../src/pacd_sim/reproducibility/belief_replay.py) starts
an empty history for each episode. It derives evidence from the signal actually
delivered, including the sensing precision in effect at that time. When an
operator brief applies, the delivery commitment includes the observation and
its encounter ordinal. Duplicate observation identities, reversed delivery
clocks and more than 100 deliveries are invalid in a generated event chain.
The separate [support view](EVIDENCE_SUPPORT.md) can also describe an exact
duplicate in an observer's input without refreshing its contribution.

For each subject the legacy compromise probability starts at 0.1. Replay orders
the available evidence by delivery tick and then evidence ID. It recomputes
the affected subject when another delivery joins a tie. Earlier issued values
keep their own positions. The complementary benign probability is one minus
the compromise probability. The legacy rules use the following arithmetic.

| Delivered kind | Confidence | Change to compromise probability `p`, with weight `w = confidence × integrity` |
| --- | --- | --- |
| Benign administrative | One minus the signal | Multiply `p` by `1 − w/2` |
| Simulated adversary | Signal | Add `(1 − p) × w` to `p` |
| Passive measurement or other unknown signal | Twice the absolute distance from 0.5 | Retain `p` |

The original single-sensor diagnostic uses a scripted event kind in normalization.
The passive sensor stream uses the neutral measurement kind. Even a strong
passive signal leaves the probability at 0.1. A recorded `uncertainty_updated`
event can therefore retain the preceding value. The observer's freshness and
conflict view does not feed this forecast. No sensor accuracy or dependence
estimate follows from the signal, confidence or delivery probability.

## Expected calibration

The [native calibration contract](EPISODE_CALIBRATION.md) separately stages
synthetic outcomes. After raw replay the verifier checks one forecast for each
observation, its linked hypothesis, both sequence numbers and semantic digests,
the subject, event, probability, issue time, release time and outcome. It checks
the study and scoring rules, then independently accounts for issued, eligible,
unlabelled and late forecasts and the exact Brier sum and mean.

The repeated-readings fixture issues five forecasts, including two at tick
three. Three have eligible labels. One has no label and one releases after
the horizon. A release at the horizon is eligible. With no eligible forecasts
the Brier sum is zero and the mean is null. The [scenario checks](../../tests/scenario/test_belief_reconstruction.py)
derive the probabilities from observed signals and compare the resulting
Brier, binned calibration error, clipped log loss and confidence coverage
against the public report. They also substitute a wrong passive prior under
a matching producer error, rescore substituted forecast inputs and challenge
the denominator. A separate ordinary-profile case retains an authentic identity
receipt despite the producer error. Public verification, measurements and the
support view must all refuse the incorrect chain.
[Unit checks](../../tests/unit/test_belief_replay.py) cover
chronology, integrity, conflicting evidence, reset and bounds.

## Scope

R-WO-064, R-TM-012, R-TM-029, R-TM-030 and R-TM-043 use WP00 and the WP03
delivery and belief contracts. R-MD-092 depends on WP00 and WP03. R-TM-059
also requires WP11 through WP14 for its broader evaluation regime. Passes
here establish local reconstruction of the specified fixtures only. The public
report still requires a verified completion receipt. Raw-only reconstruction
checks consistency with the retained declaration and cannot establish custody.
Reliability-weighted estimates, shared upstream dependence, independent reference
labels, calibration of passive compromise predictions and frozen estimators
remain open.
