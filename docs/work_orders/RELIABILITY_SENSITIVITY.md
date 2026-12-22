# What can a fresh reading change?

This WP03 diagnostic addresses R-WO-064 and R-TM-012/029/030/043 in the
[original criteria](../../status/REMAINING_SCOPE_RECONCILIATION.csv). It asks
how far the two competing beliefs could move if a reading could receive
anything from zero reliance to full reliance. The simulator has no measured
source accuracies. These bounds describe the declared arithmetic only.
They supply no statistical interval, fitted probability, authority or
frozen estimator. Keep all inputs synthetic and `NON_REPORTABLE_DIAGNOSTIC`.

## Inspect the inputs

Use a verified run in the frozen project environment.

```powershell
$run = pacd-sim diagnostic --scenario configs/scenarios/diagnostic_sensor_fabric.yaml --baseline configs/defenders/static_review.yaml --metrics configs/metrics/diagnostic_sensing_evidence.yaml --seed 424242 | ConvertFrom-Json
pacd-sim evidence-trace $run.run_dir --show-sensitivity
```

Read `evidence_trace`, [evidence support](EVIDENCE_SUPPORT.md) and
`reliability_sensitivity` together. Their digests bind each layer to its
inputs. The verifier joins each observation to its adjacent integrity mark.
The sensitivity calculation uses only that mark and the opaque reading
fields. The source and observation numbers are local to this invocation.
No scripted kind, truth label, confidence from normalization, future
reading, scenario identifier or evaluator outcome is an input.

Each step concerns only the delivered subject. A missing subject has no
projection. At the horizon the view expires old support for every previously
observed subject. An empty stream supplies no invented subject. A new episode
resets every key and hypothesis. The original decision and [native belief
replay](BELIEF_REPLAY.md) remain unchanged.

## Calculate both extremes

Start again from the existing compromise prior of 1/10 at each prefix.
The benign value is its complement. Keep only sources measured at most
three ticks ago. An older or duplicate observation never refreshes a
source. Within a source keep the newest measurement time and treat any tied
readings as alternatives. When the signals conflict the range retains
both possible directions.

Use the two existing developmental conflict bands as a sensitivity case.
Let `p` be the current compromise value, `s` the delivered signal, `i`
its verified integrity and `r` the unknown reliance in [0, 1]. Apply these
[bounded operations](../../src/pacd_sim/hypotheses/sensitivity.py).

| Signal | Possible update |
| --- | --- |
| At most 1/4 | Multiply p by 1 − r × i × (1 − s) / 2 |
| Above 1/4 and below 3/4 | Retain p |
| At least 3/4 | Add (1 − p) × r × i × s to p |

These use the existing positive and benign arithmetic with a visible band
in place of the scripted category. A missing reliability value stays null.
Integrity limits a contribution. It cannot certify sensor accuracy.

For `one_source_total` allow at most one contribution across the entire
subject. For `one_per_source` allow at most one per opaque source, without
any assertion of independence. All maps are monotone in p. A minimum
can discard all increasing steps, then apply the strongest remaining
decreases. Their factors commute. For the maximum apply the same reasoning
to the complementary value. Either case includes zero reliance and the prior.
Compute in exact rational arithmetic, then round the lower and upper endpoints
outward to multiples of 1/10¹². The strings represent these enclosing fractions.

At tick five, subject B in the fabric case has high signals 0.85 and 0.90
opposed by a low signal 0.15. The minimum is 23/400. The upper limit is
91/100 with one contribution or 1973/2000 with both high sources.
[Finite enumeration](../../tests/unit/test_reliability_sensitivity.py)
checks orders, ties and partial reliance. The [command checks](../../tests/scenario/test_reliability_sensitivity.py)
exercise hidden-label twins, adversarial metadata, expiry and replay.

Keep empirical reliability, actual shared upstream dependencies, the meaning
of a signal as evidence for a particular subject state, and any decision to
use a new estimate for action or scientific analysis open.
