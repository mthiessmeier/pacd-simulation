# Requirements progress

[Owner](OWNER_ACTIONS.md) · [Queue](ACCEPTANCE_QUEUE.md) · [Progress](REQUIREMENTS_PROGRESS.md) · [Campaigns](CAMPAIGN_INDEX.md) · [PRs](INTEGRATION_STATUS.md) · [Controls](CONTROL_ASSURANCE.md)

Observed 2026-12-22 · main `0364cb5a7159` · CPU-only synthetic NON_REPORTABLE_DIAGNOSTIC

Of **339 governed requirements**, **46** are accepted on main and **0** are owner accepted pending integration. That leaves **293** without formal acceptance. **0** are recommended for a new owner decision.

| Category | Total | Accepted on main | Accepted off main | Recommended | Awaiting verification | Partial | Open |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Implementation | 147 | 34 | 0 | 0 | 2 | 99 | 12 |
| Acceptance/control | 192 | 12 | 0 | 0 | 2 | 139 | 39 |
| Total | 339 | 46 | 0 | 0 | 4 | 238 | 51 |

The main ledger has 242 partial, 50 open and
1 not yet evidenced before the overlay of pending
owner decisions and technical verification. The table puts the last category
under open. The [CSV](ACCEPTANCE_QUEUE.csv) retains each source status.
The 558 original units include 339 governed requirements, 119 draft definitions,
three deferred items and 97 contextual units including 23 cross-references.

## Capabilities and validation

| Date and revision | Capability and mapped requirements | IDs | Validation and review | Limits | Source |
| --- | --- | --- | --- | --- | --- |
| 2026-12-21 · `69adc24d3821` | Passive telemetry delay and campaign recovery<br>R-EC-027, R-EC-061, R-EC-098, R-FM-016, R-MD-049, R-MD-053, R-TM-011, R-TM-012, R-TM-029, R-WO-064, R-WO-124, R-WO-126, R-WO-131, R-WO-132 | 14 | 1,286 passes, one Windows privilege skip, 88.46% branch-aware coverage Behavior — 106 passed after earlier ordering block Compatibility — 231 passed, one skip | Separate historical evidence access gaps. A later scan identified an affected plotting dependency. | Private delivery inventory |
| 2026-12-21 · `698599db1e03` | Observation quality, guarded failure, passive controls, calibration, uncertainty and resource accounting<br>R-EC-026, R-EC-027, R-EC-061, R-EC-094, R-EC-095, R-EC-096, R-EC-097, R-EC-098, R-EC-099, R-EC-106, R-FM-015, R-FM-016, R-FM-017, R-FM-022, R-FM-025, R-FM-026, R-FM-027, R-FM-029, R-FM-030, R-MD-004, R-MD-044, R-MD-045, R-MD-046, R-MD-047, R-MD-048, R-MD-049, R-MD-053, R-MD-066, R-MD-078, R-MD-079, R-MD-086, R-MD-089, R-MD-092, R-MD-102, R-MD-112, R-MD-113, R-MD-114, R-MD-116, R-MD-117, R-TM-011, R-TM-012, R-TM-020, R-TM-029, R-TM-030, R-TM-036, R-TM-037, R-TM-043, R-TM-048, R-TM-050, R-TM-051, R-TM-059, R-WO-062, R-WO-063, R-WO-064 | 54 | Focused checks include 55 sensitivity checks, 29 resource checks and 22 single-reading checks. Suites overlap. Behavior — Pending Compatibility — Pending | Active engineering checkpoint. Additional mapped IDs after the ledger update are evidence advances only. | Private checkpoint digest |
| 2026-12-21 · `5aa2889b4905` | Public passive delay and recovery projection<br>R-EC-027, R-EC-061, R-EC-098, R-FM-016, R-MD-049, R-MD-053, R-TM-011, R-TM-012, R-TM-029, R-WO-064, R-WO-124, R-WO-126, R-WO-131, R-WO-132 | 14 | Both hosted jobs passed in run 50972939858. The earlier projection failed its advisory gate. All 66 remaining third-party pins passed a fresh pre-publication audit. Behavior — Pending Compatibility — Pending | Same implementation as the local passive campaign. The unused plotting stack was removed after an advisory failure. | [#49](https://github.com/mthiessmeier/pacd-simulation/pull/49) |
| 2026-12-21 · `548f7b52cb10` | Fourteen existing owner decisions<br>R-FM-023, R-MD-070, R-MD-071, R-MD-075, R-MD-081, R-MD-082, R-MD-087, R-MD-088, R-MD-090, R-MD-094, R-MD-095, R-MD-096, R-MD-103, R-MD-107 | 14 | Original reconciliation passed. Both hosted checks passed on correction. Behavior — Passed. 102 focused checks, a separate recorder probe and seven substitutions. Compatibility — Passed. 166 cited files and 11 failure artifacts checked. | Earlier stale labels and README counts corrected. Exact tree now on main. The PR endpoint still showed open. No post-merge checks were returned. | [#48](https://github.com/mthiessmeier/pacd-simulation/pull/48) |

Count evidence updates within a revision range once per ID. A projection,
another campaign or an administrative decision can touch the same ID again.
Do not sum those columns as new requirements or acceptances. Full-suite growth
from the mission candidate to the local passive delivery was 1,260 to 1,286
passes, with one Windows privilege skip in each. Focused suites overlap.

## Remaining work

80 requirements are routed through the standing engineering controls.
These obligations recur. Reserve protocol decisions and keep R-EC-061 draft.
See [all scheduled families](../docs/AUTONOMOUS_PHASES.md) for the entire
backlog. The following dependencies are explicit blockers. Ordinary package
dependencies appear separately in the CSV.

- R-EC-073 — Requires implementation and fairness review before a seed decision.
- R-WO-124 — Requires evidence across R-WO-126 through R-WO-135 or explicit disposition.
- R-WO-132 — Needs complete fairness, sensitivity and exposure evidence before freeze review.
- R-WO-135 — Requires a complete declared diagnostic roster and independent regeneration.

### Owner decisions affecting engineering

- R-MD-084 — Meaning of raw completion versus verified outcome
- R-MD-109 — Disposition of the original failed occurrence

Generated by `python tools/owner_queue.py --write`. Verify with `--check`.
