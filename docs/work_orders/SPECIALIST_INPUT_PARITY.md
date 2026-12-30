# Checking matched specialist inputs

The [development comparison plan](DEVELOPMENT_COMPARISON_PLAN_v1.0.md) pairs
two human-review conditions. Both receive the same four synthetic readings.
The static role proposes a review for each one. The corroboration role waits
for a later elevated tick for the same subject. The first two deliveries tie,
so corroboration first occurs at the third delivery.

Only the third delivery is a submission opportunity. Both roles offer
referrals then. The coordinated condition forwards one, and the independent
condition forwards two. The same episode gate admits one in each case.
This is a local `NON_REPORTABLE_DIAGNOSTIC` control for the named difference
in arbitration. It establishes no ranking of policies.

## What the specialists can see

The matched team checks the actual input object before calling either role.
An updated frozen model can carry an extra field that does not appear in a
serialized record. The team checks the live field names, primitive types,
model state and validated values. Before submission the evaluator also checks
all three values against the actual delivery. Each role receives an independent frozen
copy containing exactly `tick`, `subject_id` and `signal`. A missing subject
value is represented by an explicit null. Omitting the field is invalid.
Event kind, truth labels, inferred compromise, mission state and review
results remain outside this interface.

The controlled fixture uses seed 424242, full coverage, one tick of delay,
zero noise and intact observations. Delivery ticks are 2, 2, 3 and 5.
The matched detector uses the same 0.9 signal mean for either event class.
The checks observe actual sensor settings and specialist arguments and
independently derive initial generator state for each sensor and event.
On a zero-noise fixture, equal signal values alone cannot demonstrate use of
the same random stream. The registry labels the allocation separately from
the component namespace.

## Running the checks

Use the frozen project environment. The scenario fixtures create isolated
synthetic workspaces and call the diagnostic, verification and pinned
metrics entry points. Each plan enrolls the expected producer, script,
configuration, allocated seed registry and paired conditions before launch.

```text
python -B -m pytest -q tests/scenario/test_specialist_input_parity.py
python -B -m pytest -q tests/scenario/test_specialist_reading_boundary.py
python -B -m pytest -q tests/scenario/test_specialist_identity_parity.py
```

* R-EC-052 and R-FM-016/017 compare both roles on v2 and v3 plans.
  The tests check the live fields against the raw decision digest,
  delivered sensor observations and verified reconstruction. Negative
  cases change the delivery tick, subject, signal or sensor delay. Other
  cases supply malformed models before either role runs.
* R-FM-025 and R-FM-027 distinguish an enrolled development registry
  from a calibration registry with the same numeric seeds. The tests
  compare draft dictionary identities and regenerate CSV and Parquet from
  each verified raw snapshot into fresh directories. A change in the
  calculation fingerprint withholds the incompatible measurements.
* R-FM-030 separates four verified attempts in six slots from one matched
  pair in three. A failed prefix can contribute a partial safety observation.
  The missing partner contributes no such evidence. A missing raw peer
  removes the partial observation while the failed slot remains. Under
  the source-bound dictionary, a noncompletion without a verified
  measurement identity also withholds pooled safety totals.

The fixture exercises the governed sensor and action interface. It does not
measure general sensor accuracy, establish causal effects or freeze the
draft metric dictionary.

## Inspecting a declared pair

Run `pacd-sim metrics --plan PLAN --plan-sha256 PIN --paired-inputs`
using the same enrolled plan as the two diagnostics. Read
`paired_coordination.pairs[].input_parity`. The verified run ID, configuration
and raw semantic hash identify each member. The common digest covers five
components. These are the role interface and authority settings, ordered
visible readings, detector configuration, event and seed streams, and
measurement identity. Per-component agreement can locate a mismatch.
The draft dictionary appears only on source-bound profiles.

Only the evaluator reconstructs the component seed from the run seed
and namespace. The runtime tests also capture the stream allocation and
the actual arguments to both roles. No source label, scenario ID, stream
or measurement identity enters the three-field reading. The benign and
adverse scripts deliver identical readings and votes in a four-run
control. This checks label isolation on those scripts only.

A missing member leaves its evidence and agreement null. An unequal
reconstruction makes the pair ineligible, including for resource deltas.
Retain the plan denominator and all exclusions. Omitting the flag preserves
the existing report schema. Check with the two additional scenario suites
`test_paired_inputs.py` and `test_specialist_label_isolation.py`.
