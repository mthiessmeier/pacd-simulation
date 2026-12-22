# Integrated refusal and policy evaluation controls

**WP05 and WP13 · NON_REPORTABLE_DIAGNOSTIC**

The [ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) retains R-EC-026,
R-EC-094, R-EC-096, R-TM-034 and R-TM-048. These controls exercise the current
governor through synthetic diagnostics. The evaluator supplies all test
inputs. Neither defender can inject faults or change the policy.

## Automatic request with no reversal

The [first test](../../tests/scenario/test_nonreversible_control.py) adds one
automatic isolation probe to the identity fixture in an isolated test checkout.
The probe precedes the reversible proposal for the same active session. The
governor must prohibit it specifically because the request is irreversible.
The existing external-action prohibition exercises a different rule.

The test retains both candidates, decisions and audit rows, checks the two
raw peers, and reads the policy trace and execution outcomes. The probe's
decision state digest must match the next approval and dispatch pre-state.
Only the reversible proposal may cause a verified change. The separate
[recovery control](EXECUTION_CUSTODY.md) checks exact restoration. A repeat
checks deterministic event content. Altered copies challenge reversibility,
the decision state and the refusal reason.

## Loss of policy evaluation

The [second test](../../tests/scenario/test_policy_unavailable.py) uses the
guarded adverse fixture with static and corroborated review. Each case
enrolls two attempts before launch. After approval it raises the test-only
`SimulatedPolicyUnavailable` once during either the queue's concrete
evaluation or the broker's independent recheck. A third case faults snapshot
construction before evaluation.

| Fault | Last reviewed event | Broker entered | State handler entered |
| --- | --- | --- | --- |
| Snapshot construction | `authorization_failed` | No | No |
| Post-review governor call | `authorization_failed` | No | No |
| Broker recheck | `execution_failed` | Yes | No |

The first case has no policy availability observation. Only the controlled
injection identifies an unavailable evaluation. Its exposure is one attempted
call at the recorded tick. Outage duration remains unknown.
Each incident is located by run, request digest and terminal row sequence.
The test checks capture digests, matching raw peers, the returned state,
absence of a completion receipt and a separately verified retry. The failed
attempt remains visible. Its unreconstructed episode measurements stay
unknown.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/scenario/test_nonreversible_control.py tests/scenario/test_policy_unavailable.py
```

The coverage is limited to these handlers and conditions. No new fallback,
service model, autonomy tier, irreversible execution or formal acceptance is
authorized.
