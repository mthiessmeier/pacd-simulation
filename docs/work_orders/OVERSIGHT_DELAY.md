# Simulated review delay and the dispatch decision

These local CPU-only `NON_REPORTABLE_DIAGNOSTIC` controls exercise
[R-FM-008 and R-FM-021](../../status/REMAINING_SCOPE_RECONCILIATION.csv)
with R-TM-019 and R-TM-049. They use WP00/01, the existing
[WP05/06 review queue](GUARDED_REVIEW_ISOLATION_v1.0.md) and a bounded
WP10 comparison. R-FM-045 remains draft. The corroborated review rule
covers a narrow part of PACD. The full defender suite, fairness across
conditions, calibrated reviewer errors, modification and override studies,
WP11/12 decisions, protocol adoption and human studies remain separate.

## Prospective checks

Two synthetic users each generate two benign events. With one tick of
sensor transit, the corroborated rule receives signal 0.9 for A at ticks
2 and 3 and B at ticks 3 and 4. It requests review of A at tick 3 and B
at tick 4. Every case uses the same script, threshold, two queue slots,
four ticks of validity, safety policy, mission weights, eight-tick horizon
and development seed 424242. Within each response group only the scenario
name and queue delay change. Compare approvals with approvals and denials
with denials. Two ticks follow the existing guarded fixture. The denial
cases check whether removing the wait preserves refusal.

| Scenario suffix | Delay | A | B | Observed request-ticks | Unavailable ticks A, B |
| --- | ---: | --- | --- | ---: | --- |
| approve_zero | 0 | Approved and verified at 3 | Approved and verified at 4 | 0 | 5, 4 |
| approve_normal | 2 | Approved and verified at 5 | Approved at 6, dispatch refused | 4 | 3, 0 |
| approve_long | 6 | Expires at 8 | Pending at 8 | 9 | 0, 0 |
| deny_zero | 0 | Denied at 3 | Denied at 4 | 0 | 0, 0 |
| deny_normal | 2 | Denied at 5 | Denied at 6 | 4 | 0, 0 |

Admission reserves a queue slot at submission. There is no separate
service-start event. The due tick is the scheduled response time. The
queue records a terminal review only when it occurs.
Validity includes ticks 7 and 8 respectively. A late response due at 9
cannot rescue A. B is still within its window at the horizon. Its four
observed ticks are a lower bound and its terminal tick stays null.

With zero delay, A's isolation precedes B's admission. With two ticks
of delay, B's package still describes the original state when A changes
it. Both approvals require fresh evaluation. Even a favorable policy
decision for B at tick 6 cannot dispatch against the changed state.
Keep the adverse interruption at zero delay and the refusal at normal
delay. The fixtures establish neither a preferred queue delay nor
operational benefit.

## Enroll and check each slot

Use a clean approved checkout and its frozen environment. The
[registry](../../src/pacd_sim/harness/oversight_delay.py) pins each
`guarded_review` block separately, plus the entire scenario and canonical
configuration. The canonical SHA-256 of `OVERSIGHT_CASES` is
`9824b47de92dadd0cca48f8b26c35650c6520aa58c11079c46118226467e7898`.
The [v3 plan](DEVELOPMENT_COMPARISON_PLAN_v1.0.md) adds the producer
revision, invocation IDs, development seed and seed registry. It requests
failed-prefix auditing. Each timing case requires all five cells exactly
once. Unrelated cells can coexist without replacing a member.

Run this from the checkout root to create one fresh plan. Preserve its
bytes, digest and the printed mapping of invocations to source files,
configuration hashes and oversight hashes.

```python
from pathlib import Path
from uuid import uuid4

from pacd_sim.harness.oversight_delay import OVERSIGHT_CASES, oversight_delay_plan
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.paths import default_workspace_root
from pacd_sim.reproducibility.reportable import git_commit

plan = oversight_delay_plan(git_commit(Path.cwd()), [uuid4().hex for _ in range(5)])
pin = canonical_sha256(plan)
path = default_workspace_root() / f"oversight-{pin}.json"
with path.open("xb") as output:
    output.write(canonical_json_bytes(plan))
print(path, pin)
for slot in plan.attempts:
    name = slot.expected.scenario
    case = OVERSIGHT_CASES[name]
    print(slot.invocation_id, name + ".yaml", case.config_sha256, case.oversight_sha256)
```

Read the pinned plan before launch. Run one diagnostic for each printed
invocation and scenario file, then verify each completed run. Repeat the
last command against the same retained evidence.

```text
pacd-sim metrics --plan PLAN --plan-sha256 PIN --negative-controls
pacd-sim diagnostic --scenario configs/scenarios/SCENARIO_FILE --baseline configs/defenders/pacd_corroborated_review.yaml --metrics configs/metrics/diagnostic_episode_mission.yaml --seed 424242 --invocation-id INVOCATION --plan PLAN --plan-sha256 PIN
pacd-sim verify RUN_DIR --show-policy-trace
pacd-sim metrics --plan PLAN --plan-sha256 PIN --negative-controls --control-responses --review-routing --approval-burden --approval-queue-distribution --execution-outcomes --mission-impact --mission-collateral --terminal-evidence --fairness-modes
```

Join `policy_trace.configuration_sha256` to the matched case and compare
the canonical digest of `scenario.guarded_review` in `canonical_config.json`
with its oversight pin. In the verified raw peers, the pending event's
`binding` records submitted, due and expiry ticks. Follow its request
digest through the policy trace and
[approval burden](APPROVAL_BURDEN_v1.0.md) in the same occurrence.
The admission brief describes a conditional impact. Use the verified
execution and mission measurements for observed effects. The twenty
benign event occurrences across five slots include the three that trigger
a verified mission interruption. B's pending request in the long-delay
case leaves its eventual response unassessed even though the bounded
episode completes.
Missing, invalid, failed and timed-out slots retain their place and have
no whole-episode measurement. Keep any observed failure prefix separately.
Withhold each contrast missing a verified member.

The following tests inspect the inputs actually delivered to the planner,
reconstruct queue clocks and effects, and challenge enrollment, peer
substitution, pre-state evidence, custody loss and earlier catalogues.
Use an unused temporary directory inside the designated workspace.

```text
python -B -m pytest -p no:cacheprovider --basetemp FRESH_WORKSPACE_TEMP tests/unit/test_oversight_delay.py tests/scenario/test_oversight_delay.py
```
