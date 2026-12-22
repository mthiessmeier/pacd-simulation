# Execution and recovery of one simulated action

**WP05 development slice · NON_REPORTABLE_DIAGNOSTIC**

The [source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) retains each
original criterion. WP00 supplies the diagnostic scope and source controls.
WP01 supplies invocation identity, failure retention and replay. WP05 supplies
the existing action, governor, broker and verification contracts. This work
uses the current isolation and sensing handlers, including their
[guarded review](GUARDED_REVIEW_ISOLATION_v1.0.md) path.

## One use per episode

The harness creates one broker for each serial episode. An action ID already
determines its policy decision ID and its execution ID. The broker now uses
that same action ID to identify one attempt across both handlers.

1. Re-evaluate the current action, policy, context and complete pre-state on
   every call. A mismatched decision, escalation or prohibition cannot reserve
   an action.
2. After the existing authority, reversibility and handler checks, claim the
   approved action ID once. The broker protects the lookup and insertion with
   one lock. It releases the lock before target checks and handler entry.
3. Keep the claim after an ineligible target, handler error or exact rollback.
   A newly computed approval for changed content under that ID still refers to
   the same occurrence. A distinct proposal needs a distinct ID and its own
   matching approval.
4. Return a duplicate refusal through the existing execution record. It retains
   the submitted decision, the refusal reason, and identical before and after
   states and digests. The original execution record stays immutable.

Each new broker starts with an empty set. The harness owns that lifetime.
There is no cross-process or persistent authorization service. The lock
protects the claim only. Episode scheduling and state transitions remain
serial. Normal successful event shapes, identifiers and replay rules are
unchanged.

## Verification and recovery

The verifier checks that the execution ID derives from the action ID. It
requires a synthetic source, the action schema, a typed disposition and an
integer tick consistent with the action, decision and pre-state. Failed records
retain the execution tick when valid. If that field is malformed, the failure
record uses the later of the action and pre-state ticks. The verifier checks
the complete before and after states against the expected handler transition.

The review queue checks the nested result ID, execution and action IDs,
source, policy version, schema and tick before accepting a verification or
restoration. A positive verification requires both explicit boolean checks.
Recovery independently checks the execution again. A faulty first verification
can therefore end with a genuine restoration. The attempt still fails.

When recovery returns, the queue compares both the resulting state and the
reported digest to the actual dispatch pre-state. An unbound restoration
record leaves the attempt failed even if the returned state matches. The
queue retains the state returned by recovery and suspends later dispatches.
Fault tests also keep a boolean tick visible in failed evidence when the
model serializer would otherwise convert it to an integer.

## Criteria and checks

| Original IDs | Bounded checks |
| --- | --- |
| R-TM-020, R-TM-050, R-EC-099 | Reject identical, copied, re-evaluated and overlapping attempts on one broker. Challenge reuse after restoration, target refusal and handler error. Preserve current expiry checks. |
| R-TM-037, R-WO-062 | Require independent approval after review. Mutate target, pre-state, mission, policy or decision context and check refusal without a state change. |
| R-WO-063, R-TM-051, R-TM-036 | Compare the full handler transition, retain failed recovery and distinguish exact restoration from a reported success. |

Run the focused checks in the frozen local test environment.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_execution_custody.py tests/unit/test_simulated_execution.py tests/unit/test_guarded_review.py tests/property/test_authorization_binding.py tests/negative/test_simulation_execution_boundary.py
.\.venv\Scripts\python.exe -B -m pytest -q tests/unit/test_recovery_bindings.py tests/scenario/test_recovery_custody.py tests/negative/test_guarded_failures.py tests/scenario/test_execution_outcomes.py
```

Additional action classes, approval thresholds, authority tiers, fault
probabilities, elapsed recovery and unrecovered loss in failed episodes remain
open. This slice grants no new authority or formal requirement closure.
