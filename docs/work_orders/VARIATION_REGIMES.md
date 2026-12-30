# When changing the sensing profile adds cost

This local `NON_REPORTABLE_DIAGNOSTIC` comparison addresses
[R-EC-107](../../status/REMAINING_SCOPE_RECONCILIATION.csv). It uses
[the existing sensing decision](SENSING_PROFILE_OPERATOR_v1.0.md) and
[verified switching charges](VERIFIED_SWITCHING_COST_v1.0.md). The fixed
rule requests every affordable switch, the adaptive rule requires a positive
signal minus price, and the disabled rule keeps the default. The governor
escalates each request for simulated review. Approval, fresh authorization,
simulated execution and independent verification precede any measured change.

## Prospective controls

The [registry and allocation](../../src/pacd_sim/harness/variation_regimes.py)
pin four benign scenarios, three conditions per scenario, development seed
424242, the sensing policy and native mission measurements. The canonical
SHA-256 of `VARIATION_CASES` is
`cc67521f16ae96272041d7275580724d55c7c2f2cb100655c5cd820f46761268`.
A plan containing either new scenario must include each of the twelve
combinations exactly once. The plan also binds the producer and each
invocation. The harness checks the files for all twelve before allocation.

Each step changes one factor and the scenario name. The event script, one-unit budget,
decision reading of 0.9 at tick 2, approval schedule, lack of noise,
mission and eight-tick horizon stay fixed. Each row gives hand checks
for a verified fixed switch at tick 4.

| Script suffix | Price | Detectability | Latent signal | Expected known-profile ticks | Delivered value at tick 5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| nominal | 0.25 | 0.25 | 0.86 | 5 | 0.86 |
| costly | 0.95 | 0.25 | 0.86 | 5 | 0.86 |
| transparent | 0.95 | 1 | 0.86 | 8 | 0.86 |
| redundant | 0.95 | 1 | 0.90 | 8 | 0.90 |

The adaptive rule also switches on nominal. In the other three it forgoes
the switch. On costly it loses three ticks of modeled concealment. On costly
and transparent it loses the more precise reading. Retain those missed
benefits alongside the avoided expense. Every unchanged profile has zero
spend, eight expected known-profile ticks and a final value of 0.9.

The modeled observer knows the default. On a switch its expected known
time is four default ticks plus four alternate ticks times detectability.
Transparent removes the reduction in that time. Redundant also removes
the gain in precision. The fixed switch still costs 0.95. All four cases
have zero modeled mission loss. Keep these quantities separate.

## Reproduce through the installed commands

From a clean approved checkout in its frozen environment, run the following
Python to enroll the twelve slots before launching any. Retain the printed
plan path and digest. The remaining columns give the arguments for each
diagnostic. No prior nominal or costly plan requires the new controls.

```python
from pathlib import Path
from uuid import uuid4

from pacd_sim.harness.variation_regimes import variation_plan
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.paths import default_workspace_root
from pacd_sim.reproducibility.reportable import git_commit

plan = variation_plan(git_commit(Path.cwd()), [uuid4().hex for _ in range(12)])
pin = canonical_sha256(plan)
path = default_workspace_root() / f"variation-{pin}.json"
with path.open("xb") as out:
    out.write(canonical_json_bytes(plan))
print(path, pin)
for slot in plan.attempts:
    role = slot.expected.condition.removesuffix("_v1")
    print(slot.invocation_id, slot.expected.scenario + ".yaml", role + ".yaml")
```

Inspect the initial plan, execute each listed invocation once, then read
the complete plan twice with the same pin. Keep every failure and pending
slot. For a completion, verify the printed run directory separately.

```text
pacd-sim metrics --plan PLAN --plan-sha256 PIN --negative-controls
pacd-sim diagnostic --scenario configs/scenarios/SCENARIO --baseline configs/defenders/ROLE --metrics configs/metrics/diagnostic_episode_mission.yaml --seed 424242 --invocation-id INVOCATION --plan PLAN --plan-sha256 PIN
pacd-sim verify RUN_DIR
pacd-sim metrics --plan PLAN --plan-sha256 PIN --negative-controls --switching-cost --mission-impact --execution-outcomes --attempt-safety --terminal-evidence --fairness-modes
```

Check `attempts[].metrics.guarded_review.switching_cost` against the
table, the charge identifiers against the verified action, and the final
observation in `raw/events.jsonl` against its Parquet peer. The plan has
12 allocations and 48 declared benign opportunities. A missing or invalid
partner withholds its measurements. An interrupted prefix can identify a
dispatch without proving whole-episode spend. The tests exercise these
cases through the normal readers.

```text
python -B -m pytest -q -p no:cacheprovider tests/unit/test_variation_regimes.py tests/scenario/test_variation_regimes.py
```

This development check covers one reversible operator and a modeled
observer. It cannot establish security benefit, general performance or
full fairness across hostile and benign scenarios. Calibration, other
operator classes, the human study, protocol freeze, reportability and
acceptance remain separate decisions.
