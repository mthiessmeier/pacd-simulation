# MIS-006 work order · Session isolation and service interruption

Source MD-022 (R-MD-022) calls for modeled user/service friction from weighted interruptions, reauthentication, isolation or access denial. The guarded replay already reconstructs session isolation and dependency-propagated service availability at reset, execution and rollback. This WP02/WP12 increment measures these two observed components. Reauthentication and access-denial events remain open requirements. H6 retains its separate human-study gate. [Requirement ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv)

## Measurement

Expose `--user-service-friction` on the existing episode, pinned-plan and pinned-register metrics readers. Only a verified guarded completion with `required_dependencies_v1` supplies this view. Use all configured sessions and services, including ones unaffected through the horizon. At each point, read actual isolation flags from the replayed session state and unavailable services from its dependency evaluation.

The denominator is the horizon in ticks multiplied by the number of sessions plus services. Use equal development weights of one per isolated-session tick and one per unavailable-service tick. Sum these two distinct exposures, including coincident session and service disruption. For each component, identify affected entities at reset and at the horizon, count observed onsets and recoveries, and integrate the affected duration. An initial outage contributes ticks from zero and has unknown onset. Consecutive reports of the same state contribute no new onset. Execution and rollback in the same tick can produce both an onset and a recovery with zero elapsed burden. An event at the horizon changes the final state but consumes zero time.

The aggregate describes observed disruption from all causes. The development weights give both entity classes the same scale for a reproducible hand calculation. A positive denominator permits a measured zero. Zero exposure gives a null fraction. Unavailable reauthentication and access-denial measurements are explicit. Failed, timed-out, incomplete and invalid attempts retain their existing dispositions and null metrics.

## Acceptance

- Independently integrate an initial service outage, repeated state, isolation, overlapping interruptions, restoration at the horizon, and same-tick rollback. Check each identity, numerator, denominator and exact fraction.
- In the guarded adverse fixture, a verified static isolation at tick four gives four isolated-session ticks and four unavailable-service ticks over eight ticks. A denied review yields zero for both. In the nominal shared topology, losing the local service for two ticks still leaves both missions available. With the cloud already down, two services start unavailable and the local service can fail later.
- Compare both guards at seeds 424242 and 424243. Pin episode identity before launch and retain a same-seed replay, a legacy control and an unlaunched attempt. Verify old readers, previous producer checkouts and missing-data handling. Run the frozen suites and obtain independent review on the exact candidate.

Classification `NON_REPORTABLE_DIAGNOSTIC`. Calibration, reauthentication and access-denial events, failure safety and human burden retain their existing scope. [Remaining implementation plan](../REMAINING_IMPLEMENTATION_PLAN.md)
