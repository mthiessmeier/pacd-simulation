# WP03 work order · Verified evidence age and source context

**Development scope.** Give a future WP08 selector a reproducible account of what a synthetic defender could have known at each delivery. This increment implements the retrospective input contract. WP08 still needs a prospective consumer, contextual utility, admissible portfolios and fallback. The owner authorized this increment after PR #15. The merged plan lists WP03 among WP08's start dependencies.

## Input and clock

Use the public `pacd-sim evidence-trace RUN_DIR` command on one completed diagnostic. The existing verifier authenticates the run, replays its governed inputs and checks the receipt before releasing the context. Derive every reading from that same snapshot. Join each delivered observation to its configured measurement tick. The v1 sensor has a fixed delay. Its script tick models an acquisition timestamp available with that delivery, with no clock error. Keep the actual delivered signal, including any applied sensing precision. Expose the shared nullable subject and opaque per-episode observation and sensor keys. Assign keys on first appearance in verified delivery order. Source labels, event IDs, script kinds, latent values, hypotheses and actions stay on the evaluator side.

For `evidence_context_v1`, fix a development window of three ticks inclusive. At each delivery, age equals the current delivery clock minus the measurement tick. Age three is fresh and age four is stale. Record the reading, decision clock, age, freshness, source relation and number of distinct eligible sensors for that subject. Eligibility means a fresh reading with an attributable subject. Both low and high signals provide source presence. A missing subject has zero attributable sources. A sensor with several readings supplies one distinct source. Two distinct sensors establish source diversity only. The built-in episodes use one sensor.

A repeated observation with identical contents cannot refresh its support. A conflicting reuse of a key, a new out-of-order delivery or a measurement later than its delivery invalidates the input. A delayed reading cannot displace more recent evidence from its sensor. Reset all state between traces. Include the input count and a digest over the versioned trace content. Equal visible streams share that digest across runs. The enclosing verifier supplies the episode identity. An empty input to the domain function has zero decisions. The current governed diagnostic requires at least one event. An invalid run supplies no trace or denominator.

## Acceptance

1. Check strict field bounds, the inclusive freshness boundary, equal-tick readings, delayed readings, independent subjects, source expiry, duplicates after expiry, conflicting key reuse and reset.
2. Discriminate repeated readings from distinct sources using synthetic unit inputs. Show that the production replay uses the governed measurement clock and delivered signal. Challenge the receipt boundary and retain invalid attempts.
3. Read matched benign/adverse episodes with the same visible signals and compare trace digests. Read switched and disabled sensing episodes, including their differing delivered follow-up. Verify that repeated reads are byte-identical and leave retained stores unchanged.
4. Reconstruct from the frozen environment, run existing compatibility and reportable-denial tests, and hand an exact unmerged commit to a separate review-only session. Record development seed, configuration, invocation and command evidence.

## Traceability and remaining behavior

| Original source | Contribution and open behavior |
|---|---|
| WO-064, TM-011, TM-012 | Measurement time, delivery time, source continuity and freshness advance the evidence schema. Source reliability, provenance across relays, integrity degradation, dropout and contradiction adjudication remain open. |
| FM-016, FM-017 | A single projection defines shared observable fields. Preserve future controls for sensor access, hidden information and fairness across conditions. |
| MD-048 / CAL-005, MD-049 / CAL-006 | Retain both definitions as draft. Distinct-source counts do not measure contradiction. Candidate and dispatch reliance on stale evidence require additional decision bindings and separate denominators. |

Full WP03 also requires broader telemetry, competing beliefs and calibration. WP08/WP09 retain all six variation classes, portfolios and coordination. The [remaining plan](../REMAINING_IMPLEMENTATION_PLAN.md) and [source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) carry every residual. The output remains `NON_REPORTABLE_DIAGNOSTIC`. H6 retains its separate human-study requirement.

## Passive synthetic source coverage

Launch `diagnostic_sensor_fabric.yaml` or `diagnostic_sensor_outage.yaml` with the governed `static_review.yaml` defender and `diagnostic_safety.yaml` policy. Each fixture declares identity, endpoint, SaaS, cloud-service, deception and mission measurements of three synthetic events. These source models use declared event eligibility, delay, delivery probability and signal levels. They provide development controls for data routing and replay. Their parameters do not carry empirical reliability estimates.

```powershell
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_sensor_fabric.yaml --baseline configs/defenders/static_review.yaml
pacd-sim verify RUN_DIR --show-sensor-coverage --show-event-sequence
pacd-sim evidence-trace RUN_DIR
```

The evaluator reconciles all source/event pairs at the guarded horizon. An uncovered event has no scheduled delivery. An eligible reading due beyond the horizon is censored. In-window eligibility splits into delivered and lost. Only an actual delivery enters normalization, the defender's chronological input and any review brief. Acquisition order breaks ties in delivery time, followed by event and sensor IDs. Sender names and source-script labels stay in evaluator records. The defender receives the measured signal, delivery time and visible subject. The retrospective evidence trace also carries the acquisition clock and opaque source and observation keys.

The fully degraded fixture retains every opportunity and releases an empty evidence trace. Original source events remain visible to the evaluator when no measurement arrives. `tests/scenario/test_passive_sources.py` checks source identities, both development seeds, simultaneous deliveries, rehashed malformed records, and replay after total in-window loss.

## Reproduction

Use the frozen environment from a clean checkout in the PACD workspace. Replace `RUN_DIR` with the directory printed by the diagnostic.

```powershell
uv sync --frozen --offline --python 3.13.15
uv run --frozen --no-sync pacd-sim doctor
uv run --frozen --no-sync pacd-sim diagnostic --scenario configs/scenarios/diagnostic_sensing_nominal.yaml --baseline configs/defenders/sensing_adaptive.yaml --seed 424242
uv run --frozen --no-sync pacd-sim evidence-trace RUN_DIR
```

## Event-level source conflict

For either verified passive sensor fixture, request `pacd-sim verify RUN_DIR --show-source-conflict`. The evaluator joins each real event/sensor opportunity to its delivered measurement and normalized evidence reference. Each distinct originating sensor gets one vote on that event. A normalization or repeated reference to the same observation adds no second vote. The packet keeps the sensor and observation identifiers, raw sequence, linked reference sequences and opportunity status for inspection.

The CAL-005 developmental rule classifies two distinct origins as materially contrary when one signal is at or below 0.25 and the other is at or above 0.75. It compares only sources observing the same scripted event by the verified horizon. The event rate divides events with at least one contrary pair by events with at least two observed origins. The pair rate divides contrary pairs by distinct observed pairs. Insufficient events, delivery loss, censoring and excluded coverage stay visible. A population with no comparisons yields a null fraction. Intermediate signals stay in the observed population. These cutoffs and the event sampling unit are diagnostic engineering choices. Source independence, arbitrary shared upstream sensors, empirical calibration and approval of the draft definition remain outside this evidence.

The existing sensor-fabric and outage inputs provide nine and zero deliveries respectively at the governed default seed. The source-fabric regression checks 2/3 events and 3/9 pairs. The outage retains all 18 opportunities. A changed physical reading or missing completion receipt withholds the projection. `tests/scenario/test_source_conflict.py` also checks both inclusive threshold endpoints and repeated references.

Before releasing the assembled verification report, the CLI checks the same physical completion snapshot again. Withdrawing the receipt, raw events or episode summary during assembly yields an invalid result with no verified hashes, event sequence, sensor coverage or source conflict. Restoring the original files restores the original report. This check covers the release boundary only. It provides no lock on subsequent filesystem changes.

## Controlled loss study

GEN-003 and R-EC-027 use a three-point passive-sensor loss grid. Prospectively enroll `diagnostic_sensor_fabric.yaml`, `diagnostic_sensor_half_delivery.yaml` and `diagnostic_sensor_outage.yaml` with the static review condition, controlled comparison mode and `diagnostic_sensing_evidence.yaml`. Retain all declared invocations and the plan digest. Read `pacd-sim metrics --plan PLAN --plan-sha256 DIGEST --telemetry-degradation`. Each numeric seed has its own curve. No confidence interval or population estimate is calculated.

At the nominal point the study applies zero additional loss. Some nominal sensors already have incomplete coverage or a nonzero chance of delivery loss. The midpoint halves every source's declared nominal delivery probability. The outage sets all six to zero. All three use the same event/sensor random streams, scripted measurements and acquisition clocks. The verified reader checks the exact probability vector and binds the remaining configuration, including the review policy, metric profile, sensor delays, scenario events and mission model. The plan binds code, seed registry, condition and seed. Differences in any remaining controlled input withhold the comparative change. A different raw semantic trace for the same level and seed withholds that point even if its counts happen to match.

Each observed point gives in-window, delivered, lost, censored and uncovered opportunities, submitted candidates and the observed conflict fraction. An actual outage can have zero delivered readings and an undefined conflict fraction. An unobserved level has no measured value. Repeats remain identified and every failed, invalid or absent slot retains its disposition. Levels without a qualified nominal comparison can still expose their own verified observations. Changes from nominal cover delivered readings and candidate counts only. This loss study leaves other degradation axes, security effectiveness, holdouts and reportable generalization open.

A completed repeat with an incompatible measurement profile makes its entire seed and loss level `unqualified`. The report retains each invocation, its reason and any verified measurement identity. If this happens at the nominal level, all differences from nominal are unavailable. An incomplete repeat remains in the census and contributes no measurement. The scenario tests exercise both nominal and midpoint profile changes through the pinned plan and independent verification.
