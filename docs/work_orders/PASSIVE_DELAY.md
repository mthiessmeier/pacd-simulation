# Controlled passive transit delay

This development fixture supports R-TM-011, R-EC-027 and R-EC-098. WP00 supplies the original criteria, WP01 the prospective enrollment and WP05 the guarded referral. R-FM-016 supplies a sensor parity check. The two points exercise part of draft GEN-003 (R-MD-053, WP00/11/13) and R-EC-061. These are synthetic observations. The exercise establishes no protocol, estimate of effectiveness or closure.

Use a clean committed checkout and its frozen local environment. Start in the repository with an authorized workspace-local scratch directory in `$env:TEMP`. Save the prospectively enrolled attempts once. A new invocation of the helper allocates new identifiers.

```powershell
$enrollment = uv run --offline --frozen --no-sync python docs/work_orders/passive_plan.py | ConvertFrom-Json
if ($LASTEXITCODE) { throw 'enrollment failed' }
$plan = Join-Path $env:TEMP ('passive-' + [guid]::NewGuid().ToString('N') + '.json')
$enrollment.plan | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $plan -Encoding utf8NoBOM
$pin = @('--plan', $plan, '--plan-sha256', $enrollment.sha256)
foreach ($a in $enrollment.plan.attempts) {
    $scenario = 'configs/scenarios/' + $a.expected.scenario + '.yaml'
    uv run --offline --frozen --no-sync pacd-sim diagnostic --scenario $scenario --baseline configs/defenders/static_review.yaml --metrics configs/metrics/diagnostic_sensing_evidence.yaml --seed $a.seed @pin --invocation-id $a.invocation_id
}
uv run --offline --frozen --no-sync pacd-sim metrics @pin --telemetry-delay
```

For an additional degradation check, pass `--include-half` to the enrollment
helper before saving the plan. This enrolls nine slots in total. It pairs the
existing half-delivery fixture with a copy whose six source delays each
increase by two ticks. The half-delivery fixtures retain one half of each
source's original delivery probability. The field
`additional_delivery_loss_exact` separates the two strata (`0` and `1/2`).
Only within-stratum contrasts use the same loss rule. For every acquisition
due under both clocks, the same seed, sensor and event supply the same draw.
Crossing the horizon can remove either a loss or a delivery from the observed
window. There is no pooled effect estimate.

Read individual results with `pacd-sim verify RUN_DIR --show-sensor-coverage --show-policy-trace`, `pacd-sim evidence-trace RUN_DIR` and `pacd-sim defender-trace RUN_DIR`. The planner replay is a separate diagnostic. The enrolled static condition's actual submissions and independent dispositions are in the verified episode. No policy sees the evaluator's terminal census, true event kinds, future deliveries or comparison data.

For each development seed, compare the nominal fabric with a two-tick increase to each of the six source delays. Nominal includes fixed loss probabilities and original delays. Only the fixture name and the validated delays are removed from the context digest. Code, ordered event script, condition, registry and seed also have to match. A completed slot needs a verified receipt, plan binding and sensing evidence profile. Failed, invalid and absent slots remain in the denominator. A repeat checks semantic identity and adds no independent sample. Discordant repeats or a mismatched partner withhold the contrast. The separate loss grid and default metrics remain unchanged.

For R-MD-084 the terminal raw event records how generation ended. Only
independent verification of the planned attempt, including its current
receipt and required evidence, permits completed-only measurements.
After reading all slots the register checks earlier completions again. A
changed receipt or artifact invalidates that slot and withholds its contrasts.
If a plan or completion changes during report assembly, the command refuses
the report. These checks detect drift at read boundaries. They do not lock
the workspace against concurrent writers. R-MD-097 retains reconstruction
from raw events alone.

The existing `delivery_fraction` uses only readings due within the horizon.
Check the covered, due, delivered and censored counts alongside it. For
development seed 424243, delivery falls from eleven readings to ten as the
number due falls from twelve to ten. All fourteen covered acquisitions stay
visible. A higher fraction among due readings can accompany fewer deliveries.
Never assign a signal to a censored acquisition or infer eventual delivery.
The comparison reports differences in delivered and submitted counts only.

The horizon includes tick eight. Expect four uncovered opportunities out of eighteen. Of fourteen covered opportunities, twelve are due by the nominal horizon and ten after the shift. Cloud A and mission C cross the horizon. A censored opportunity has no observed loss or signal. An in-window loss is distinct from no reading due. Only a delivered signal at or below 0.25 counts as quiet under the existing developmental CAL-005 cutoff. Age is measured from source acquisition. The retained three-tick window includes age three.

The opt-in `attribution` block follows a delivered reading through its evidence,
belief update and static decision. R-TM-012 and R-WO-064 use the age of this
specific reading at each stage, even if another reading arrived later. A
duplicate-suppressed decision has no action. A candidate can receive a
governor disposition, broker refusal, recorded verification and pending
review. The response counts identify explicit approvals and denials. Pending
events and refusals remain in the event history. Confirmed executions are
counted separately. The engineering trace reports fresh and stale counts
without defining a static stage rate. Approval alone cannot override a changed
prestate. The opposite-response fixture tests that check outside the matched
cohort. These retrospective diagnostics leave draft CAL-006 (R-MD-049)
and all decision policies unchanged.

Reproduce the paired and negative controls with `python -m pytest -q tests/scenario/test_passive_clock_integrity.py tests/unit/test_passive_delay.py tests/unit/test_passive_plan.py tests/scenario/test_telemetry_delay.py`. Rehashed timestamps, substituted plans, changed delays or loss, mixed matching inputs, missing partners and discordant repeats challenge different parts of the comparison.
