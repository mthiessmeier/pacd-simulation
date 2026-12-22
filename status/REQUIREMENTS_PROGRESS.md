# Requirements progress

[Owner](OWNER_ACTIONS.md) · [Queue](ACCEPTANCE_QUEUE.md) · [Progress](REQUIREMENTS_PROGRESS.md) · [Campaigns](CAMPAIGN_INDEX.md) · [PRs](INTEGRATION_STATUS.md) · [Controls](CONTROL_ASSURANCE.md)

Observed 2026-12-22 · main `9a67f63373a7` · CPU-only synthetic NON_REPORTABLE_DIAGNOSTIC

Of **339 governed requirements**, **46** are accepted on main and **0** are owner accepted pending integration. That leaves **293** without formal acceptance. **5** are recommended for a new owner decision.

| Category | Total | Accepted on main | Accepted off main | Recommended | Awaiting verification | Partial | Open |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Implementation | 147 | 34 | 0 | 4 | 0 | 97 | 12 |
| Acceptance/control | 192 | 12 | 0 | 1 | 2 | 139 | 38 |
| Total | 339 | 46 | 0 | 5 | 2 | 236 | 50 |

The main ledger has 242 partial, 50 open and
1 not yet evidenced before the overlay of pending
owner decisions and technical verification. The table puts the last category
under open. The [CSV](ACCEPTANCE_QUEUE.csv) retains each source status.
The 558 original units include 339 governed requirements, 119 draft definitions,
three deferred items and 97 contextual units including 23 cross-references.

An [integrity audit](../docs/work_orders/ACCEPTANCE_INTEGRITY.md) found no
loss of criterion text. The R-MD-082 clarification covers both enrolled
identities. All 62 focused checks passed at the
original main `0364cb5a7159` and on the clarification
branch. No new acceptance followed.

## Capabilities and validation

| Date and revision | Capability and mapped requirements | IDs | Validation and review | Limits | Source |
| --- | --- | --- | --- | --- | --- |
| 2026-12-21 · `69adc24d3821` | Passive telemetry delay and campaign recovery<br>R-EC-027, R-EC-061, R-EC-098, R-FM-016, R-MD-049, R-MD-053, R-TM-011, R-TM-012, R-TM-029, R-WO-064, R-WO-124, R-WO-126, R-WO-131, R-WO-132 | 14 | 1,286 passes, one Windows privilege skip, 88.46% branch-aware coverage Behavior — 106 passed after earlier ordering block Compatibility — 231 passed, one skip | Separate historical evidence access gaps. A later scan identified an affected plotting dependency. | Private delivery inventory |
| 2026-12-21 · `698599db1e03` | Observation quality, guarded failure, passive controls, calibration, uncertainty and resource accounting<br>R-EC-026, R-EC-027, R-EC-061, R-EC-094, R-EC-095, R-EC-096, R-EC-097, R-EC-098, R-EC-099, R-EC-106, R-FM-015, R-FM-016, R-FM-017, R-FM-022, R-FM-025, R-FM-026, R-FM-027, R-FM-029, R-FM-030, R-MD-004, R-MD-044, R-MD-045, R-MD-046, R-MD-047, R-MD-048, R-MD-049, R-MD-053, R-MD-066, R-MD-078, R-MD-079, R-MD-086, R-MD-089, R-MD-092, R-MD-102, R-MD-112, R-MD-113, R-MD-114, R-MD-116, R-MD-117, R-TM-011, R-TM-012, R-TM-020, R-TM-029, R-TM-030, R-TM-036, R-TM-037, R-TM-043, R-TM-048, R-TM-050, R-TM-051, R-TM-059, R-WO-062, R-WO-063, R-WO-064 | 54 | Focused checks include 55 sensitivity checks, 29 resource checks and 22 single-reading checks. Suites overlap. Behavior — Pending Compatibility — Pending | Active engineering checkpoint. Additional mapped IDs after the ledger update are evidence advances only. | Private checkpoint digest |
| 2026-12-21 · `5aa2889b4905` | Public passive delay and recovery projection<br>R-EC-027, R-EC-061, R-EC-098, R-FM-016, R-MD-049, R-MD-053, R-TM-011, R-TM-012, R-TM-029, R-WO-064, R-WO-124, R-WO-126, R-WO-131, R-WO-132 | 14 | Both hosted jobs passed in run 50972939858. The earlier projection failed its advisory gate. All 66 remaining third-party pins passed a fresh pre-publication audit. Behavior — Historical scope only. Compatibility — Blocked on receipt drift. Superseded. | Same implementation as the local passive campaign. The unused plotting stack was removed after an advisory failure. | Prior #49 projection · superseded by `dda95c021c29` |
| 2026-12-21 · `548f7b52cb10` | Fourteen existing owner decisions<br>R-FM-023, R-MD-070, R-MD-071, R-MD-075, R-MD-081, R-MD-082, R-MD-087, R-MD-088, R-MD-090, R-MD-094, R-MD-095, R-MD-096, R-MD-103, R-MD-107 | 14 | Original reconciliation passed. Both hosted checks passed on correction. Behavior — Passed. 102 focused checks, a separate recorder probe and seven substitutions. Compatibility — Passed. 166 cited files and 11 failure artifacts checked. | Earlier stale labels and README counts corrected. Verified both parents and the integrated tree. Closed the redundant PR without another merge. No hosted post-merge result was available for that integration. | [#48](https://github.com/mthiessmeier/pacd-simulation/pull/48) · integrated at `0364cb5a7159` |
| 2026-12-22 · `dda95c021c29` | Matched passive delay and consistent recovery checks<br>R-EC-027, R-EC-061, R-EC-098, R-FM-016, R-MD-049, R-MD-053, R-TM-011, R-TM-012, R-TM-029, R-WO-064, R-WO-124, R-WO-126, R-WO-131, R-WO-132 | 14 | 1,297 passed, one Windows directory symlink privilege skip. Both hosted jobs passed in 50978869766. Behavior — Passed. 113 scoped passes, one skip, one concurrency deselection. Compatibility — Passed. 322 scoped passes, one skip, one concurrency deselection. Earlier receipt and inventory drift findings corrected. | A cooperative head may advance after observation. Use full telemetry option names. Plotting libraries no longer install implicitly. | [#49](https://github.com/mthiessmeier/pacd-simulation/pull/49) · superseded by `762b374ef04c` |
| 2026-12-22 · `551374c667e9` | Quality and delay, evidence provenance, one-use dispatch, review, mission, resource and negative controls<br>R-EC-026, R-EC-027, R-EC-061, R-EC-094, R-EC-095, R-EC-096, R-EC-097, R-EC-098, R-EC-099, R-EC-102, R-EC-106, R-EC-107, R-FM-015, R-FM-016, R-FM-017, R-FM-022, R-FM-025, R-FM-026, R-FM-027, R-FM-029, R-FM-030, R-FM-055, R-MD-004, R-MD-026, R-MD-027, R-MD-044, R-MD-045, R-MD-046, R-MD-047, R-MD-048, R-MD-049, R-MD-053, R-MD-066, R-MD-078, R-MD-079, R-MD-086, R-MD-089, R-MD-092, R-MD-102, R-MD-112, R-MD-113, R-MD-114, R-MD-116, R-MD-117, R-TM-011, R-TM-012, R-TM-020, R-TM-029, R-TM-030, R-TM-036, R-TM-037, R-TM-043, R-TM-048, R-TM-050, R-TM-051, R-TM-059, R-WO-062, R-WO-063, R-WO-064 | 59 | Both hosted jobs passed against #49. Local focused engineering passes overlap. Full candidate validation pending. Behavior — Pending Compatibility — Pending | Dependent projection includes earlier increments. Controlled results remain synthetic. The full comparison family and scientific decisions remain open. | [#51](https://github.com/mthiessmeier/pacd-simulation/pull/51) · superseded by `c3a21be092ca` |
| 2026-12-22 · `762b374ef04c` | Matched passive telemetry delay, replay and campaign recovery on the integrated acceptance baseline<br>R-EC-027, R-EC-061, R-EC-098, R-FM-016, R-MD-049, R-MD-053, R-TM-011, R-TM-012, R-TM-029, R-WO-064, R-WO-124, R-WO-126, R-WO-131, R-WO-132 | 14 | 1,314 passed with 88.51% coverage and one Windows symlink privilege skip. Both hosted jobs passed before and after integration in runs 51002477835 and 51007715560. Behavior — Passed on the exact head, base, preview and tree. Nine verified CLI slots and deterministic comparison retained. Compatibility — Passed on the same objects. Both unchanged boundary repetitions verified. | Initial boundary failure on Git timeout retained. A cooperative checkout may move after the final probe. Use full telemetry option names. Plotting dependencies no longer install implicitly. | [#49](https://github.com/mthiessmeier/pacd-simulation/pull/49) · integrated at `9a67f63373a7` |
| 2026-12-22 · `c3a21be092ca` | Routine comparison projection on integrated passive delay<br>R-EC-026, R-EC-027, R-EC-061, R-EC-094, R-EC-096, R-EC-097, R-EC-098, R-EC-099, R-EC-102, R-EC-106, R-EC-107, R-FM-007, R-FM-008, R-FM-015, R-FM-016, R-FM-017, R-FM-021, R-FM-022, R-FM-025, R-FM-026, R-FM-027, R-FM-029, R-FM-030, R-FM-032, R-FM-034, R-FM-036, R-FM-045, R-FM-053, R-FM-054, R-FM-055, R-MD-026, R-MD-027, R-MD-044, R-MD-045, R-MD-046, R-MD-047, R-MD-048, R-MD-049, R-MD-053, R-MD-066, R-MD-078, R-MD-079, R-MD-084, R-MD-089, R-MD-092, R-MD-097, R-MD-102, R-MD-112, R-MD-113, R-MD-114, R-MD-116, R-MD-117, R-TM-011, R-TM-012, R-TM-019, R-TM-020, R-TM-029, R-TM-030, R-TM-036, R-TM-037, R-TM-043, R-TM-048, R-TM-049, R-TM-050, R-TM-051, R-TM-059, R-WO-062, R-WO-063, R-WO-064 | 69 | Hosted run 51007929325 passed. Local regression failed on a changed raw snapshot. Behavior — Blocked on retry admission with contradictory parent evidence. Compatibility — Blocked on loss of a verified failure during audit recheck. | Preserve both failures and all adverse outcomes. Superseded by the corrected candidate. | [#51](https://github.com/mthiessmeier/pacd-simulation/pull/51) · superseded by `f8d6845796f5` |
| 2026-12-22 · `f8d6845796f5` | Observation quality, verified completion, one-use dispatch and retry evidence on matched plans<br>R-EC-026, R-EC-027, R-EC-061, R-EC-094, R-EC-096, R-EC-097, R-EC-098, R-EC-099, R-EC-102, R-EC-106, R-EC-107, R-FM-007, R-FM-008, R-FM-015, R-FM-016, R-FM-017, R-FM-021, R-FM-022, R-FM-025, R-FM-026, R-FM-027, R-FM-029, R-FM-030, R-FM-032, R-FM-034, R-FM-036, R-FM-045, R-FM-053, R-FM-054, R-FM-055, R-MD-026, R-MD-027, R-MD-044, R-MD-045, R-MD-046, R-MD-047, R-MD-048, R-MD-049, R-MD-053, R-MD-066, R-MD-078, R-MD-079, R-MD-084, R-MD-089, R-MD-092, R-MD-097, R-MD-102, R-MD-112, R-MD-113, R-MD-114, R-MD-116, R-MD-117, R-TM-011, R-TM-012, R-TM-019, R-TM-020, R-TM-029, R-TM-030, R-TM-036, R-TM-037, R-TM-043, R-TM-048, R-TM-049, R-TM-050, R-TM-051, R-TM-059, R-WO-062, R-WO-063, R-WO-064 | 69 | Local full suite passed 1,771 of 1,772 collected cases, with one Windows directory-symlink privilege skip and 89.61% branch coverage. Both hosted jobs passed in run 51010489283. Behavior — Blocked. Independent qb2 reproduced twelve contradictory retry-parent decisions, eleven releasing a counted child. Its 137 inherited cases passed. Compatibility — Pending separate final-head review. | Do not integrate this revision. Twelve retained behavior counterexamples need remediation, all mandatory gates and both independent reviews on a replacement SHA. The original failed run and prior corrections remain in evidence. | [#51](https://github.com/mthiessmeier/pacd-simulation/pull/51) · superseded by `c60bfae37e56` |
| 2026-12-22 · `c60bfae37e56` | Observation quality, verified completion, one-use dispatch and retry evidence on matched plans<br>R-EC-026, R-EC-027, R-EC-061, R-EC-094, R-EC-096, R-EC-097, R-EC-098, R-EC-099, R-EC-102, R-EC-106, R-EC-107, R-FM-007, R-FM-008, R-FM-015, R-FM-016, R-FM-017, R-FM-021, R-FM-022, R-FM-025, R-FM-026, R-FM-027, R-FM-029, R-FM-030, R-FM-032, R-FM-034, R-FM-036, R-FM-045, R-FM-053, R-FM-054, R-FM-055, R-MD-026, R-MD-027, R-MD-044, R-MD-045, R-MD-046, R-MD-047, R-MD-048, R-MD-049, R-MD-053, R-MD-066, R-MD-078, R-MD-079, R-MD-084, R-MD-089, R-MD-092, R-MD-097, R-MD-102, R-MD-112, R-MD-113, R-MD-114, R-MD-116, R-MD-117, R-TM-011, R-TM-012, R-TM-019, R-TM-020, R-TM-029, R-TM-030, R-TM-036, R-TM-037, R-TM-043, R-TM-048, R-TM-049, R-TM-050, R-TM-051, R-TM-059, R-WO-062, R-WO-063, R-WO-064 | 69 | Both hosted jobs passed on preview da2acf6d in run 51028857897. Exact-head local lock, audit, formatting, lint, hooks, typing, static, detector adjudication, boundary and regeneration checks passed. The first full gate hit a reused scratch directory; an unchanged five-shard complete regression is in progress. Behavior — Independent exact-head review in progress. The retained twelve retry-parent contradictions and positive controls passed on this revision; the final receipt is pending. Compatibility — Independent exact-head compatibility review in progress. | Keep the original twelve counterexamples and the failed infrastructure attempts visible. Complete full regression and both independent receipts before any integration decision. No formal acceptance follows. | [#51](https://github.com/mthiessmeier/pacd-simulation/pull/51) |

Count evidence updates within a revision range once per ID. A projection,
another campaign or an administrative decision can touch the same ID again.
Do not sum those columns as new requirements or acceptances. Full-suite growth
from the mission candidate to the local passive delivery was 1,260 to 1,286
passes, with one Windows privilege skip in each. The reviewed passive
projection reached 1,297 passes with the same exception. Focused suites overlap.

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

- R-MD-109 — Disposition of the original failed occurrence

Generated by `python tools/owner_queue.py --write`. Verify with `--check`.
