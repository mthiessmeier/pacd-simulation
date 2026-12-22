# Retaining failed evidence across development retries

This note accompanies the [development comparison plan](DEVELOPMENT_COMPARISON_PLAN_v1.0.md).
It covers local, synthetic `NON_REPORTABLE_DIAGNOSTIC` runs. It makes no
acceptance or comparative performance claim.

## Reading the allocation

Pin a v3 plan before launch. Use a distinct attempt and invocation for each slot,
including each retry. Declare `retry_of` against an earlier slot in the same cell.
Retain the plan, its digest, and the original invocation directories. Read the
plan with `pacd-sim metrics --plan PLAN --plan-sha256 PIN`.

The denominator counts every declared slot. A failed original and its verified
successful retry contribute one completion across two slots. A successful single
run verification establishes the run's own evidence. The plan separately checks
its allocation, input identities and ancestry before including its measurements.
An invalid retry, a verified completion outside the allocation and an absent
invocation each keep their own row. Check `retained_status`, `status`, `reason`
and `exclusion_stage` together. Only verified in-cell completions contribute
ordinary measurements and observed counts.

## What a captured prefix binds

When the plan declares `failure_audit` as `raw_prefix_v1`, a captured failure
status records the digests of the raw JSONL and Parquet files. The child marker
binds the parent's status digest through the existing retry proof. The harness
checks every ancestor before allocating the child. The plan reader checks the
same evidence again before releasing the retry's measurements.

Both raw files must be readable within the existing bounds, match their
captured digests and agree row for row. The declared schema determines which
identity fields are present. Checks cover the run, seed, effective configuration,
one-based sequence and, where recorded, capture interval, producer revision,
scenario and condition. A retained failure manifest must agree with the capture.
The reader checks file identities again after observing the ancestry.

A missing captured peer results in `retry_parent_unavailable`. Contradictory
digests or incompatible records result in `retry_parent_binding_mismatch`.
The affected retry stays in its slot and its measurements are withheld. A
failure that explicitly recorded an unavailable pair before any raw data were
captured can still support a debugging retry. Its raw outcomes remain
unobserved. Plans without capture keep their existing custody rules.

These checks establish local file agreement and occurrence identity. They
do not reconstruct a failed trajectory. Failed-run safety and execution views
retain their independent replay and missingness checks. No new worker,
receipt, manifest, plan or report format is required.

## Reproducing the controls

Run `python -B -m pytest -q tests/scenario/test_mission_allocation.py` in the
project environment using the repository's isolated diagnostic fixtures.

* R-FM-015 checks a static and a corroborated condition under a common scenario,
  event script, seed, registry and producer. The baseline definitions and whole
  configuration digests differ. A substituted condition or producer is refused
  before ownership. A foreign verified completion remains outside the plan.
* R-MD-112 and R-MD-113 keep the full six-slot denominator through a failed
  original, verified retry, invalid sibling, foreign run and missing invocation.
  Withholding either the sibling's receipt or its seed registry leaves the two
  eligible completions. The test adds their counts independently.
* R-MD-117 checks occupied keys, retained parent files, missing or substituted
  peers, disagreement under freshly captured digests and a second retry whose
  earliest ancestor failed after writing a manifest. Restoring the original
  files reproduces the previous report.
