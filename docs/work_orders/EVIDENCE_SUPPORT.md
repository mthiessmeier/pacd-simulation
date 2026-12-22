# Fresh evidence for one subject at each delivery

This WP03 diagnostic uses the [verified evidence context](VERIFIED_EVIDENCE_CONTEXT_v1.0.md)
and the original WP00 criteria. It addresses freshness and provenance in R-WO-064,
correlation and contradiction in R-TM-012, and observation boundaries and reset in
R-TM-029. It exposes conflicting inputs for R-TM-030 and R-TM-043. The existing
belief update, decisions and authorization rules are unchanged. All inputs are
synthetic and the classification is `NON_REPORTABLE_DIAGNOSTIC`.

## Inspect a run

Use the frozen local environment and a completed, verified diagnostic. Replace
`RUN_DIR` with its run directory.

```text
pacd-sim evidence-trace RUN_DIR
pacd-sim evidence-trace RUN_DIR --show-support
pacd-sim verify RUN_DIR --show-source-conflict
```

The second command adds `evidence_support` alongside the original `evidence_trace`.
Both views use the same validated readings. Verification failure or a missing
completion receipt withholds both. Reading the report leaves the episode unchanged.
The last command supplies a separate retrospective comparison for passive fixtures.

## Read a step

Each step in `evidence_support_v1` describes one subject as of the current delivery,
including earlier deliveries at that tick. Follow each opaque `observation_key`
back to the original trace for its signal and clocks. The view uses no script
labels, source names, future readings, outcomes or census of missing deliveries.
The run verifier supplies episode identity. The trace digest binds the visible
stream and `support_sha256` covers the support object before that field is added.
An empty stream returns zero steps.

- A subject's source stays eligible through age three from its measurement.
  The next step for that subject lists expired keys. A stale observation cannot
  restore them. An exact duplicate cannot advance or rewind the clock. Conflicting
  key reuse and new deliveries out of order invalidate the input.
- Only the newest eligible measurement per subject and source contributes.
  An older arrival leaves it in place. A newer measurement lists the keys it
  supersedes. A tie retains every distinct observation key as one source group.
  Equal signals give one value. Differing values leave the group unresolved,
  even if they fall in the same band.
- The range spans all active observations, including unresolved ties. An empty
  group of sources has a null range. A missing subject has no attributable sources.
  Silence supplies no signal. The range describes observations only.
- The draft CAL-005 signal boundaries are inclusive. Values up to 0.25 are low,
  values from 0.75 are high and values between are intermediate. Count each
  pair of distinct resolved sources once, including intermediate sources.
  Each low/high pair appears in `contrary_source_pairs` in source-key order.
  Source independence remains unassessed.
- A contrary pair takes precedence in `comparison`. Other unresolved source
  groups stay visible. Without a contrary pair the result is `unresolved` if
  any group disagrees internally, `insufficient` for fewer than two resolved
  sources, and `no_observed_conflict` otherwise.

## Controls and limits

For development seed 424242 use `diagnostic_sensor_fabric.yaml`,
`diagnostic_sensor_delayed.yaml` and `diagnostic_sensor_outage.yaml` with
`static_review.yaml` and `diagnostic_sensing_evidence.yaml`. In the nominal
fixture, observation 4 opposes observation 1 for identity A at tick 4.
Observation 5 opposes observations 2 and 3 for identity B at tick 5.
The next delivery for A lists 1 and 4 as expired. The late cloud reading
at tick 8 cannot displace observations 6, 7 and 8.

The delayed endpoints arrive at age five. The evaluator still finds three
contrary pairs by scripted event at the horizon. No subject has a fresh
contrary pair at delivery. The outage has no support steps. These views answer
different questions and use different populations. Keep the existing CAL-005
event and pair denominators. Counting the steps as independent samples would
reuse the same measurements.

[Unit cases](../../tests/unit/test_evidence_support.py) cover ties, exact cutoffs,
duplicates, expiry, delayed older inputs, suffix changes, reset and malformed
readings. [CLI cases](../../tests/scenario/test_verified_support.py) include
matched benign and adverse worlds, replay at 424242, the separate development
seed 424243, missing receipts and rehashed substitutions. Shared upstream
dependence across different sensors, accuracy estimates, posterior updates,
forecast calibration and scientific adoption remain outside this projection.
