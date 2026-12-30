# Event generation and attempt verification

The [December 22 architectural decision](../../status/DECISIONS.md) resolves how
to interpret R-MD-084. Its original line asks for completion status. The WP00
criterion challenges a failure after a normal-looking end to the raw stream.
R-MD-097 requires exact reconstruction from raw events alone.

## Reproduce the two observations

Use the normal local diagnostic environment and a retained run, predeclared
comparison plan or attempt register. Replace the placeholders with the same
paths and SHA-256 values used for enrollment.

```text
pacd-sim metrics RUN --completion-audit
pacd-sim metrics --plan PLAN --plan-sha256 PIN --completion-audit --terminal-evidence
pacd-sim metrics --register REGISTER --register-sha256 PIN --completion-audit
```

The `completion_audit` section has its own digest. For a plan or register,
inspect each attempt separately, including retries. Missing pins are refused.
A rejected single run still exits unsuccessfully and supplies no measurements.

| Observation | Meaning |
| --- | --- |
| Raw `EVENT_CHAIN_COMPLETED` | Observed a final generation marker after a contiguous sequence. The last event starts artifact generation. A writer can still fail. |
| Raw `INCOMPLETE` | Observed an attributable prefix without a terminal marker. |
| Raw `UNESTABLISHED` | Insufficient trustworthy observations to describe a boundary. This includes a missing or inconsistent pair. |
| Attempt `COMPLETED` | The receipt, occurrence, inputs, raw peers, regenerated derivatives and other required evidence all verified. This is the only eligible state. |
| Attempt `FAILED`, `TIMED_OUT`, `INCOMPLETE` or `INVALID` | Keep the reason. Withhold the attempt's completed-only values. A missing invocation supplies no observed run. |

The recorded status describes the local status file. A failed status with
an unexpected receipt remains visible even if verification reports an invalid
attempt. A recorded completion can coexist with a missing receipt.
For a completed attempt, compare the receipt digest with the verified file.
When verification fails, a present receipt is explicitly unverified. A missing
receipt stays absent when the owned directory can be established. Unknown
custody remains unknown. A bounded observation from paired files alone only
describes the files at that location. It carries no claim of successful
execution or complete replay. The separate failed-attempt reader can bind
a prefix under a pinned plan. It cannot fill missing tail measurements.

For R-MD-066/076/078/079 and R-MD-084 the paired-file fallback checks the
owned opening time, manifest interval, configuration components, row schema,
allowed emitter and recorded identities before attributing a raw marker.
The reader checks the configuration again after inspecting the peers.
A timestamp outside the interval can leave the semantic hash unchanged.
Such a row makes the raw boundary `UNESTABLISHED`. A missing derivative
alone can still leave the raw marker observable. Neither case supplies
a verified completion. Exercise both with
`python -B -m pytest -q tests/scenario/test_episode_occurrence.py`.

A raw summary retains its existing `completion_status` field and bytes. The
verification report holds the separate attempt decision. An intact summary
from a failed run is a reproducible derivative. It never grants eligibility.
An attempt that loses evidence during verification or while a later slot
is being read loses its completed measurements too. These local reads assume
cooperative storage. Later changes require a new verification.

## Checks

Run the scenario cases in `test_completion_release.py`,
`test_completion_audit.py` and `test_terminal_evidence.py`. Compare the
unchanged default CLI payload with the opted-in one. Exercise late failure,
prefix capture, unobserved membership, missing and invalid receipts, changed
ownership, extra files and invalid raw and derivative peers. Check both
individual rows and aggregate counts. No acceptance or scientific method is
adopted. All examples are synthetic CPU-only `NON_REPORTABLE_DIAGNOSTIC`.
