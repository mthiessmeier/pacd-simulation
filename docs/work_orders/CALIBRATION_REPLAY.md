# Replaying the staged calibration scores

The [calibration fixture](EPISODE_CALIBRATION.md) issues five forecasts in
delivery order. Three have a synthetic outcome by the five-tick horizon. One
has no declared outcome and one has a release at tick six. All five retain
their original observation, forecast and release identities. The two issued
at tick three remain distinct. The fixture is `NON_REPORTABLE_DIAGNOSTIC`.

## What the reader verifies

The producer and its typed record both use `score_forecasts`. An arithmetic
mistake shared by those calls can leave two matching physical summaries with
an incorrect score. The native reader first [replays the observations and
probabilities](BELIEF_REPLAY.md) and matches each delivery to the evaluator's
declared event, subject and tick. Only a label released by the horizon enters
the scored sequence.

The [calibration check](../../src/pacd_sim/reproducibility/evidence_validation.py)
recomputes the counts and Brier error. It supplies the eligible probability
and outcome pairs to a [separate calculation](../../src/pacd_sim/reproducibility/calibration_replay.py).
That calculation uses the declared rules and the order of the issued forecasts.
The reconstructed fields must match the whole canonical score object, including
nulls, exact fraction strings and the last decimal digit of log loss.

| Draft entry | Independent calculation |
| --- | --- |
| CAL-001 | Sum squared probability errors and divide by the eligible count. With no eligible forecasts the sum is zero and the mean is null. |
| CAL-002 | Check explicit intervals, include one in the final bin, and weight each absolute gap by the bin's eligible share. Keep empty bins with null means. |
| CAL-003 | First derive the probability assigned to the realized class. Clip it symmetrically with the enrolled limit. Preserve the exact complement before taking the natural logarithm. Use 34 decimal digits and ties to even for each logarithm, running total and mean. |
| CAL-004 | Abstain strictly between one minus the cutoff and the cutoff. Equality qualifies. Predict positive at one half. Zero covered with an eligible population gives zero coverage and null selective accuracy. Both fractions are null when no outcomes are eligible. |

## Reproduce the distinction

Use the local frozen environment in a clean, governed checkout. Follow the
[diagnostic and reader commands](BELIEF_REPLAY.md#run-and-inspect) with
development seeds 424242 and 424243. In each completed episode compare
`metrics.calibration` with the `calibration_json` column in both physical
summaries. The observation pairs and staged labels are recoverable from the
raw events and the terminal evaluator declaration.

The [arithmetic tests](../../tests/unit/test_calibration_replay.py) cover
endpoint probabilities, empty bins, threshold ties, missing labels and the
smallest positive clip. The [scenario tests](../../tests/scenario/test_calibration_reconciliation.py)
divide log loss by all five issued forecasts instead of the three eligible
ones inside a synthetic faulty scorer. Independent regeneration rejects
this calculation before writing summaries. A fresh failed attempt retains
its failure status without a completion receipt. The registered reader
separately accounts for an invocation that was never launched.

This addresses the development arithmetic for R-MD-092 and draft R-MD-044
through R-MD-047, and the calibration evidence portions of R-TM-030,
R-TM-043 and R-TM-059. The separate CAL-005 and CAL-006 populations keep
their own evidence and denominators. Repeated deliveries are dependent.
The diagnostic calculation establishes neither empirical label validity
nor approval of an estimator, threshold or scientific protocol.
