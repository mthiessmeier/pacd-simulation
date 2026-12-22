# Matched passive observation quality

## Prospective scope

WP00 supplies the original acceptance criteria for R-TM-011 and R-EC-098.
WP01/10 supply matched enrollment for R-FM-016. WP05 supplies static review
for the telemetry portion of R-EC-027. WP03, WP11 and WP13 supply the draft
freshness and degradation measures R-MD-049 and R-MD-053. R-EC-061 remains
draft. This small synthetic check carries the label `NON_REPORTABLE_DIAGNOSTIC`.
Every named input below is a development fixture. No model parameter, threshold,
probability or decision rule receives scientific approval here.

Run the same three events, six sources, review clock and denial policy with the
same two development seeds as the passive delay campaign. Use a clean checkout,
a pinned comparison plan and the normal diagnostic, verify, evidence-trace and
metrics commands. Include one repeat under a distinct invocation. A repeated
execution is a reproducibility check. Each seed has its own comparison.

The reference covers fourteen of eighteen source and event combinations. The
four uncovered combinations stay uncovered throughout. For every covered
combination start with delivery probability one, zero delay, zero noise and
no alteration. Preserve source means, event eligibility, stream identifiers and
all other inputs. These fixtures have the prefix `diagnostic_sensor_`.

| Suffix | Only intervention | Expected check |
| --- | --- | --- |
| clear | None | Fourteen deliveries with two quiet endpoint readings. |
| boundary | Three ticks of transit | Fourteen deliveries at the last fresh age. The final event arrives at tick eight. |
| late | Four ticks of transit | Event C has four covered opportunities beyond the horizon. Ten in-window deliveries are stale. |
| lossy | Halve all delivery probabilities | Preserve every in-window miss. Each retained signal matches its reference. |
| blackout | Set all delivery probabilities to zero | Fourteen known losses. No delivered quiet signal, candidate or executed action. |
| noisy | Set the signal standard deviation to 0.2 | Apply the existing seeded normal draw and clipping. Preserve arrival times and delivery counts. |
| inverted | Invert the delivered identity signal | Three altered signals. Unchanged integrity metadata models an undetected value error. |
| untrusted | Mark the integrity of identity readings zero | Three explicit integrity failures with untouched signals. No confidence or delivery probability is used as a substitute for integrity. |

The two fault cases are isolated diagnostic controls. They involve no external
inputs. An invalid, misplaced or combined fault must fail before allocation.
Neither fault supplies the defender with the event kind, impairment label,
source name, eligibility census, future readings or evaluator truth. The static
review condition still sees exactly the tick, subject and signal. A diagnostic
with unchanged decisions despite lost integrity illustrates a limitation.
Guarded authority, independent dispatch and refusal remain in force.

Reconstruct the observations separately from their producer. Challenge tampered
signals, integrity and clocks even after checksum refresh. Check that the
original passive files still have their prior semantics and canonical bytes.
Require source, script and stream parity before computing any paired change.
Do not infer eventual loss from censoring. Withdraw a contrast when the
reference or its partner lacks a qualified repeatable measurement. Keep
all declared slots, adverse outcomes and incomplete evidence in the report.

## Reproduce the comparison

Start in a clean checkout inside the dedicated workspace with its frozen
environment and a private workspace-local temporary directory. Use the
[passive enrollment commands](PASSIVE_DELAY.md) with these two changes.

1. Pass `--quality` to `python docs/work_orders/passive_plan.py`. Save the
   returned plan and digest before any launch. This option is exclusive with
   `--include-half`. It enrolls eight controls for each of 424242 and 424243,
   plus one repeat of the noisy condition at 424242. Use a distinct invocation
   ID from the saved plan for each cell. The same scenario, baseline and
   metric arguments in the launch loop apply to every entry.
2. Read the resulting plan with
   `pacd-sim metrics --plan PLAN --plan-sha256 DIGEST --telemetry-quality`.
   The comparison requires the plan pin. The separate delay and additional
   delivery loss grids retain their existing enrollment rules and wire shapes.

The `telemetry_quality` section contains `pacd-passive-telemetry-quality-v1`.
Within each producer, seed, seed registry and event script, inspect
`points` for attempt status, configuration, raw semantic identity and
a repeat check. Only matching verified completions contribute observations.
A completed attempt lacking a qualified input or two different verified
results for the same arm withhold the entire point. Failed, invalid, timed-out
and missing attempts keep their identity and status even alongside a successful
retry. A condition outside this controlled study stays in `outside_grid`.

The common digest covers the full configuration except the scenario name
and the checked dose parameters. The scheduled stream digest covers component
names and their seed identities for all covered acquisitions. The schedule
does not assert consumption of a random draw. A contrast needs the same
common inputs and stream identities. One absent partner withholds its own
change. An absent reference withholds every change in that group.

Each change subtracts the clear reading count or outcome count from the
corresponding intervention count. The signal-change fraction compares
the same sensor and event only when delivered in both cases. Its value is
undefined for a blackout. The per-sensor loss fraction uses in-window
opportunities. The quiet fraction uses deliveries. A tick with nothing
due is separate from a due reading lost before delivery.

The attribution rows bind the exact delivery, evidence, decision and
candidate history. In the shipped denial controls no approved execution
occurs. The resulting stale execution fraction is undefined. Absence of
a candidate or an execution does not establish use of fresh evidence.

### Independent arithmetic

For each seed the half-delivery fixture retains seven observations.
Seed 424242 retains two quiet readings. Seed 424243 retains none.
The inversion turns three high readings quiet and reduces submitted
candidates from four to one at both seeds. The integrity control preserves
four candidates and shows three marked readings. These are deterministic
fixture checks only. Use the [per-source tests](../../tests/unit/test_source_impairments.py),
[matching checks](../../tests/unit/test_telemetry_quality.py) and
[CLI controls](../../tests/scenario/test_telemetry_quality.py) to verify
stream identity, rejection, eligibility and arithmetic.
