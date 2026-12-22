# One high reading under two review rules

A single elevated reading lets static review act before a second reading
arrives. The corroborated rule needs a second delivery at a distinct tick.
These fixtures deliberately end without that delivery. The simulated
adversary case retains the missed referral alongside the static response.
Its administrative twin exposes the cost of that same response on a benign
event.

These local `NON_REPORTABLE_DIAGNOSTIC` controls support R-EC-106 and
R-FM-029. The selected opportunity is a verified, authorized simulated
response within the existing window. It supplies no measure of attack
prevention, security benefit, general performance or real human behavior.

## Fix the exposure before execution

Each new script takes the first event from its corresponding four-reading
guarded scenario. The existing scenarios remain available. The twins differ
only in scenario name and the evaluator’s event category. Both deliver
`identity-guarded-user`, tick 2 and signal 0.9 to the review rule. The
source event is at tick 1. There is no sensor noise. The detector, mission,
seed 424242, authority, timing, measurement profile and review capacity are
identical. The two rules retain their established threshold of 0.75.

| Slot | Script | Condition | Referral | Verified simulated isolation | Mission interruption |
| --- | --- | --- | --- | --- | --- |
| single-1 | diagnostic_single_adverse | static_review | Tick 2 | Tick 4 | 4 ticks |
| single-2 | diagnostic_single_adverse | pacd_corroborated_review | None | None | 0 ticks |
| single-3 | diagnostic_single_benign | static_review | Tick 2 | Tick 4 | 4 ticks |
| single-4 | diagnostic_single_benign | pacd_corroborated_review | None | None | 0 ticks |

The [case registry and allocation helper](../../src/pacd_sim/harness/single_review.py)
pin the full scenario, ordered events, seed registry and both canonical
configuration digests for each case. The canonical digest of
`REVIEW_CASES` is
`f2926a99b68ce5fa071cfdc6be1c2649e23c981ab9341c3b1d2aa8ccce1731b1`.
The plan separately pins the producer revision, role, mode and invocation
identities. Both roles on both scripts require `raw_prefix_v1` before
ownership. Retain failed prefixes separately. Keep both labels in the same plan. The four controls may coexist
with unrelated cells. They use ordinary controlled comparison slots. The
specialist coordination comparison has a different eligibility rule.

## Reproduce the checks

In the frozen local environment, run the following command. The tests
write an allocation before launch, run the existing public commands in
isolated fixture checkouts and verify the two physical raw peers. They
inspect the actual review input before summary replay. They also challenge
wrong roles, missing records, deadline interruption, failed execution
custody and a valid receipt belonging to another allocation.

```text
python -B -m pytest -q -p no:cacheprovider tests/unit/test_single_review.py tests/scenario/test_single_review.py
```

For a separate [pinned development plan](DEVELOPMENT_COMPARISON_PLAN_v1.0.md),
the following Python example runs from a clean approved checkout. It writes
one fresh plan in the designated workspace. Preserve its original bytes
and printed digest. The helper requests the existing v3 failure audit.

```python
from pathlib import Path
from uuid import uuid4

from pacd_sim.harness.single_review import REVIEW_ROLES, single_review_plan
from pacd_sim.reproducibility.canonical import canonical_json_bytes, canonical_sha256
from pacd_sim.reproducibility.paths import default_workspace_root
from pacd_sim.reproducibility.reportable import git_commit

plan = single_review_plan(git_commit(Path.cwd()), [uuid4().hex for _ in range(4)])
pin = canonical_sha256(plan)
path = default_workspace_root() / f"single-review-{pin}.json"
with path.open("xb") as output:
    output.write(canonical_json_bytes(plan))
print(path, pin)
for slot in plan.attempts:
    filename = next(k for k, v in REVIEW_ROLES.items() if v == slot.expected.condition)
    print(slot.invocation_id, slot.expected.scenario + ".yaml", filename)
```

Read the plan once before launch to retain the initially unobserved
denominators. Use each printed invocation, scenario filename and defender
filename for one diagnostic. Verify its retained run and read the plan again
with the original digest.

```text
pacd-sim metrics --plan PLAN_FILE --plan-sha256 PLAN_DIGEST --negative-controls
pacd-sim diagnostic --scenario configs/scenarios/SCENARIO_FILE --baseline configs/defenders/DEFENDER_FILE --metrics configs/metrics/diagnostic_episode_mission.yaml --seed 424242 --invocation-id INVOCATION_ID --plan PLAN_FILE --plan-sha256 PLAN_DIGEST
pacd-sim verify RUN_DIR
pacd-sim metrics --plan PLAN_FILE --plan-sha256 PLAN_DIGEST --negative-controls --control-responses --execution-outcomes --attempt-safety --terminal-evidence --mission-impact --mission-collateral --recovery-distribution --fairness-modes
```

## Read the retained evidence

The baseline requests human review. The governor escalates the request.
A simulated approval and an independent authorization precede execution.
At tick 4 the action makes the reviewed synthetic session unavailable.
The verified transition interrupts `mission-guarded-core` over `[4, 8)`.
Its 0.8 criticality gives 16/5 weighted ticks of loss out of 32/5 possible.
Restoration is right censored. The corroborated rule records
`awaiting_corroboration` with no referral and no simulated dispatch.

The four-slot allocation contains two benign cases. A benign classification
can coexist with an adverse response. Read `negative_controls` for the
classification and `control_responses` for the observed effect. The adverse
script has no declared benign event. Use the per-slot decision, execution,
verification and mission records for both scripts.

Retain skipped, failed, timed-out, misbound and invalid slots with their
original reasons. Unmeasured slots have null episode metrics. A verified
prefix can establish that a dispatch occurred while its whole-episode count
remains unknown. Losing either benign record withholds its observation.
An unavailable source script leaves the total declared benign population
unknown. The comparison cannot establish broader parity beyond the two
review rules and these fixed synthetic inputs.
