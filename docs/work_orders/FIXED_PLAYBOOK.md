# Fixed playbook for guarded synthetic review

[FM-007, line 23 and EC-043, line 79](../../status/REMAINING_SCOPE_RECONCILIATION.csv)
describe deterministic automation in the draft comparison matrix and charter.
This WP10 diagnostic uses the WP00 scope, a [WP01 development plan](DEVELOPMENT_COMPARISON_PLAN_v1.0.md)
and the existing [WP05/06 simulated review contract](GUARDED_REVIEW_ISOLATION_v1.0.md).
Every slot is `NON_REPORTABLE_DIAGNOSTIC`.

## When a reading triggers review

The [fixed playbook](../../src/pacd_sim/defenders/baselines/playbook.py)
counts consecutive delivery ticks with signal at least 0.75 for each identified
subject. The third consecutive tick and each subsequent qualifying tick offer
a referral. A second elevated reading on the same tick cannot advance the count
or make another offer. A low reading clears that subject's count. After a
missing tick the next elevated reading starts at one. Unknown subjects produce
no offer. A delivery earlier than the previous tick is invalid. Each episode
starts with empty history.

The [static control](../../src/pacd_sim/defenders/baselines/static.py) offers
a referral on every elevated reading with a subject. The existing corroborated
planner can offer on a second distinct elevated tick within its three-tick
window. It has no slot here. The threshold, streak length and selected cases
are engineering fixtures with no calibration claim.

| Both controlled conditions | Access and settings |
| --- | --- |
| Observation | Exactly `tick`, `subject_id` and `signal` on each delivery. One full-coverage sensor, one tick of delay, zero noise, signal 0.9, seed 424242. No event kind, truth label, hidden state or review outcome. |
| Mission fields visible to either rule | None. The evaluator holds the same synthetic service and session dependency, `mission-guarded-core`, weight 0.8 and horizon 8. |
| Available proposal | Abstain or request `require_human_review` with human authority for the observed identity. The common episode gate admits the first eligible referral and records duplicate suppression. |
| Review and action | One queue place, fixed two-tick delay and four-tick validity. The script selects `approve` or `deny`. Approval requires a separate, fresh policy check for the bound reversible isolation of `session-guarded-user`. Only the existing simulated broker can apply it. |

All three scripts contain benign administrative events. The trigger and denial
scripts differ only in their names and fixed review response. The gap changes
the last two delivery times relative to the trigger. These are hand checks
for each of the two occurrences in every cell.

| Script suffix | Delivery ticks | Static request / effect | Playbook request / effect | Unavailable mission ticks, static / playbook |
| --- | --- | --- | --- | --- |
| `trigger` | 2, 2, 3, 4, 5 | 2 / 4 | 4 / 6 | 4 / 2 |
| `gap` | 2, 2, 3, 5, 6 | 2 / 4 | None / none | 4 / 0 |
| `denied` | 2, 2, 3, 4, 5 | 2 / denied at 4 | 4 / denied at 6 | 0 / 0 |

An approved intervention interrupts the benign mission through the horizon.
A denied request consumes simulated review time. A non-trigger has no request.
A zero count requires observed evidence. Missing attempts retain their slots
and have no complete episode measures.

## Reproduce and inspect

Use an approved, clean checkout and its frozen local environment. The
[allocation helper](../../src/pacd_sim/harness/playbook.py) binds all six
script and role combinations, including the original policy, detector,
mission, event order, seed registry and native mission measurements.
It repeats the six cells under fresh attempt and invocation identities.
These are same-seed replays. Keep the original bytes, digest, producer
revision and every disposition.

```python
from pathlib import Path
from uuid import uuid4

from pacd_sim.harness.playbook import PLAYBOOK_ROLES, playbook_plan
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.paths import default_workspace_root
from pacd_sim.reproducibility.reportable import git_commit

plan = playbook_plan(git_commit(Path.cwd()), [uuid4().hex for _ in range(12)])
pin = canonical_sha256(plan)
path = default_workspace_root() / f"playbook-{pin}.json"
with path.open("xb") as handle:
    handle.write(canonical_json_bytes(plan))
print(path, pin)
for slot in plan.attempts:
    role = next(k for k, v in PLAYBOOK_ROLES.items() if v == slot.expected.condition)
    print(slot.invocation_id, slot.expected.scenario + ".yaml", role)
```

Read the pinned plan before launch. For each printed row, use its invocation,
scenario and defender filenames once, then verify the returned run directory.
Read the same pinned plan again after launch.

```text
pacd-sim metrics --plan PLAN --plan-sha256 PIN --resource-audit --terminal-evidence
pacd-sim diagnostic --plan PLAN --plan-sha256 PIN --invocation-id ID --seed 424242 --scenario configs/scenarios/SCENARIO --baseline configs/defenders/DEFENDER --metrics configs/metrics/diagnostic_episode_mission.yaml
pacd-sim verify RUN_DIR --show-policy-trace
pacd-sim metrics --plan PLAN --plan-sha256 PIN --negative-controls --control-responses --execution-outcomes --approval-burden --mission-impact --mission-collateral --resource-audit --terminal-evidence
```

Compare the verified access context within each script, the actual delivery
hashes and the `baseline_decision` rows in both raw peers. The playbook
emitter is `defenders.baselines.playbook`. Its `consecutive_ticks` field
stops at three. On the trigger it records 1, 1, 2, 3, 3. Both the trigger
and denial have two playbook offers and one admitted request. Check the
second offer's `duplicate_suppressed` flag. The [independent replay](../../src/pacd_sim/reproducibility/playbook.py)
looks back across the available prefix to reconstruct each decision.
Compare the raw and summary semantic hashes within each repeated cell.

The [unit checks](../../tests/unit/test_fixed_playbook.py) and
[scenario checks](../../tests/scenario/test_fixed_playbook.py) exercise the
mapping and the CLI in isolated synthetic workspaces. They also challenge
substituted roles, changed readings, an absent peer, false offers, altered
raw records, late failures and missing receipts. The older
`diagnostic_guarded_benign.yaml` also supports the standalone playbook
definition check outside this allocation.

The resource audit records offers, suppressions and submissions. This
profile has no measured decision CPU or memory budget. The controls do
not establish full WP10 or WP11 coverage, resource parity, human response,
effectiveness, safety or protocol approval.
