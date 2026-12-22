# Mission losses hidden by averages

Two missions can have opposite errors even when their combined loss is
unchanged. In the static review fixture, omitting support for A and
emphasizing B reduces A’s measured loss by one weighted tick and increases
B’s by one. The mean error is zero. The two observations, their frequencies
and the missions at both extremes remain visible in the distribution.

This `NON_REPORTABLE_DIAGNOSTIC` view addresses the mission examples for
R-MD-004, R-MD-086 and R-EC-095. The failed and missing episode checks also
exercise the distinction between recorded events and whole-episode values in
R-MD-089 and R-MD-116. The evaluator reads the [binary mission records](MISSION_RECOVERY_v1.0.md)
and the optional [fixed-trajectory study](MISSION_DISCREPANCIES.md) after
verification. It leaves the simulation and its inputs unchanged.

## Reproduce the check

Use a [prospective comparison plan](DEVELOPMENT_COMPARISON_PLAN_v1.0.md)
with the service interruption scenario, static or corroborated review and
the native mission or mission-model study metric file. Pin the plan digest
before invoking a diagnostic. Keep the same plan and digest for the reader.

```text
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_service_interruptions.yaml --baseline configs/defenders/static_review.yaml --metrics configs/metrics/diagnostic_mission_model_error.yaml --seed 424242 --plan PLAN_FILE --plan-sha256 PLAN_DIGEST --invocation-id INVOCATION_ID
pacd-sim verify RUN_DIR
pacd-sim metrics --plan PLAN_FILE --plan-sha256 PLAN_DIGEST --mission-distribution
```

The following command reproduces the arithmetic and the custody challenges
using temporary fixture checkouts in the frozen development environment.

```text
python -B -m pytest -q -p no:cacheprovider tests/unit/test_mission_distribution.py tests/scenario/test_mission_distribution.py
```

A single retained run, retrospective register or unpinned plan cannot establish
the required declared population. The new flag adds only the root
`planned_mission_distributions` view in format
`pacd-planned-mission-distributions-v1` and updates the report digest.
Existing flags work independently. Ordinary per-attempt metrics and their
digests stay unchanged.

## Identify the denominator first

Each group retains its declared slot count, invocation and cell identities,
statuses and reasons. The grouping key covers the exact comparison inputs,
mode and seed, including the condition, script, code, configuration, registry
and any metric dictionary. Two matching deterministic completions under
different cell labels contribute two verified slots and **one** description.
A different seed yields a separate description. These observations establish
neither independent draws nor a sampling distribution.

`mission_slots` and `model_error_slots` report observed and withheld counts
against all slots in the group. A verified completion may lack a native
profile, explicitly have no modeled missions or supply measurements without
a study. A missing profile carries no profile digest. The digest for a present
profile covers the validated native record and its optional source study.
Conflicting verified replays, including disagreement about profile presence,
withhold the group distribution. The original attempt rows remain available.
No group pools horizons, weights, alternative definitions or conditions.

| Quantity | Observations and units |
| --- | --- |
| `unavailable_ticks` | One downtime value per modeled mission during the observed window. |
| `weighted_loss` | Each mission’s downtime times its declared criticality. The sum is the episode loss in weighted ticks. |
| `recovery` | One duration per spell with an observed onset and restoration. Spell ordinals start at one within each mission. |
| `model_errors` | One series per alternative and endpoint. Values use alternative minus reference for downtime, weighted loss and normalized contribution. |

Each mission series gives named observations, total, observed and unobserved
mission counts, an ordered histogram, exact sum and mean, and all missions tied
at either extreme. Histogram fractions and means use the observed unit count.
Each normalized contribution divides a mission’s weighted loss by that
model’s own possible weighted ticks. If either model has zero exposure, the
normalized differences are unknown for every mission. They remain null alongside
the absolute differences. An empty observed series has null sum, mean and
extrema. A measured zero remains zero.

For the nine-tick service fixture, B is down on `[1, 3)` and `[7, 9)`.
Only static review also interrupts A on `[7, 9)`. Static downtime is 2 and 4
ticks, with a mean of 3. Corroborated downtime is 0 and 4 ticks, with a mean of
2. Equal weights of 1/2 give total weighted losses of 3 and 2 respectively.
Each condition has one completed recovery of two ticks. Static review has
two unresolved restorations and corroborated review has one. Completed spell
frequencies use only completed spells. A missing onset, missing restoration
or both contributes a named lower bound. Any censoring leaves the exact
maximum across all spells unknown.

## Distinguish failed evidence from completed measurements

With `--attempt-safety --execution-outcomes --terminal-evidence`, the
governed refusal example retains one verified rollback failure and one
interrupted mission at tick 6. The failed slot supplies no whole-episode
loss or recovery value. Losing a raw peer leaves the independent failure
marker in place and removes the unverified prefix facts. Missing receipts,
missing or corrupt summary peers and foreign completions cannot contribute
measurements. The original plan denominator stays fixed. No severity
threshold, uncertainty estimate, policy effect or catastrophic classification
is inferred.

The retry fixture preserves the failed original alongside two completed
retries. Both describe the same two missions and one completed recovery.
Withdrawing a required raw peer from the original makes both retries
ineligible. The denominator remains three and the distribution is withheld.
