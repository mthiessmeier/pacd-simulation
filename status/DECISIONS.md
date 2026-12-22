# PACD Environment Bootstrap — Decision Log

## December 22, 2026 · Owner instruction on consolidation

Keep main authoritative. Reconcile actual ancestry, content, PRs and
private recovery records under the [branch lifecycle](../docs/governance/integration/BRANCHES.md).
Preserve the running campaign and all previous limits. The owner conditionally
authorizes #49 and routine engineering from #51 after every applicable gate,
independent review, current-base check and evidence requirement. Keep reserved
governance and workflow changes separate. Retarget #51 only after #49
integrates. Reconcile #43 separately and assess historical material before
retirement. Submit one consolidated cleanup decision. No branch deletion,
formal acceptance or automatic integration follows from this instruction.

## December 22, 2026 · Owner interpretation of R-MD-084

Keep event generation and attempt verification separate. A terminal raw marker
records the end of event generation. It cannot establish successful completion
of the attempt. Completed-only measurements require independent verification of
the attempt, the valid parent receipt and all applicable evidence. Retain late
failures and refusals even when a raw chain ends normally. Missing and invalid
receipts and failed verification withhold these measurements.

R-MD-097 continues to require reconstruction of the derivative summaries solely
from raw events. Receipt and attempt information belongs in the verification
report. This architectural decision leaves formal acceptance open pending
demonstration against the full original criterion. The owner deferred R-MD-109
pending explicit disposition of the original failed invocation. Keep the
receiptless failure and its 91/92 cohort separate from later successful runs.

## December 21 · Local passive timing

The owner resumed one bounded local campaign. Use the original startup deadline, preserve the interrupted setup checkouts and use a fresh branch. At the start of that campaign, #48 was separate from the b409c1d9 ledger. The corrected decisions are now in the 0364cb5a main tree. Compare two extra transit ticks at fixed source-specific probabilities, with the existing CAL-005 low-signal boundary and three-tick evidence window. Only the retrospective evaluator receives the source census. Do not infer a negative observation from silence, a loss after the horizon, or any new decision authority.

## December 22 · Passive delay checkpoint

The local branch retains fixed scenario clocks at zero and two extra ticks
within each loss setting. A missing partner withholds the contrast. Source
ages follow the initiating acquisition through actual review and execution.
The end-of-window census is evaluator-only. The opposite-response control
is separate from both denial cohorts. These decisions leave GEN-003,
CAL-006 and R-EC-061 in draft.

The [campaign registry](../docs/CAMPAIGN_REGISTRY.md) is append-only.
An independently saved digest anchors recovery. A pending write supplies
no evidence of completion. Preserve historical records and withhold claims
that depend on inaccessible bytes. Only the external packet can bind the
actual delivered revision and independent review receipts.

### Local dependency remediation

Use [filelock 4.7.0](https://pypi.org/project/filelock/4.7.0/) from PyPI in
the project lock to resolve the advisory gate. Keep the earlier package
inventory and audit as dated historical records. Retain the earlier failed
result and the exact replacement lock digest with the private gate evidence.
Install only in campaign-created virtual environments.

## December 22 · Unused plotting dependencies

A fresh dependency audit of the public passive timing projection found
[CVE-2026-137940](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)
in Pillow 13.0.0. The [PyPI index](https://pypi.org/project/pillow/) did
not yet list the fixed 13.1.0 release. Earlier successful scans describe
their own observation times.

The [bootstrap work order](../docs/governance/PACD_Codex_Bootstrap_Work_Order_v1.0.md)
suggested Matplotlib for future analysis. No tracked Python code imports it
or its removed dependencies. Remove that unused runtime dependency and its
exclusive transitive packages from new simulator installations. This removes
Matplotlib, Pillow, contourpy, cycler, fonttools and kiwisolver. All other
distribution entries remain identical to the reviewed passive lock.

Existing environments are unchanged. A downstream script relying on the
implicit plotting installation would need a separately evaluated environment.
Retain the original inventory as history. A future plotting requirement needs
a safe distribution and fresh compatibility checks. Audit all 66 remaining
third-party distributions. No advisory is ignored.

## Earlier decisions

November 30 native evidence and terminal authority. A native benign status refers to an ordinal in the terminal source declaration and to the condition decision that submitted the recorded action. Raw-only regeneration checks the input occurrence, source identifiers, observed transition and mission counts. The parent verifies controlled inputs before issuing a receipt. Simulated burden uses observed candidates and the governed queue clock. The separate measured process window includes summary generation and cannot be inserted retrospectively into the source for that same summary. Historical early failure files that identify only a seed supply a path-local disposition. An independently bound failure prefix, failed manifest or completion receipt provides stronger occurrence evidence. See the two work orders and the private cumulative packet for original and corrected failures.

November 30 execution evidence. A retained terminal worker exception can identify the originating recovery call after every preceding row has been independently replayed. It cannot establish the resulting state or an episode total. The parent keeps the failed attempt. Native outcome rows require an actual dispatch, concrete approval, attributable verification and typed stage records. Simulated request ticks, process nanoseconds and bytes have separate sources. A benign event's classification and its observed downstream mission interruption are recorded independently.

November 30 local engineering decisions under the four-hour continuation. The parent now binds a planned worker's finalized inputs before receipt, including a prospectively selected external unit-validation record when specified. A valid record describes its actual fixed suite, including skips and failures. Diagnostic episodes retain their own NOT_RUN status. Native event and summary formats have explicit opt-ins. Single-episode occurrence IDs are physical provenance and remain outside the accounting format's repeatable semantic digest. Intrinsic mode comparisons bind declared access and original measurement context; final scientific fairness and new holdouts remain reserved. Fixture scope uses native model declarations, count of delivered observation events and last raw tick. Its parent validates governed semantic content before publication. These choices, independent challenges and historical compatibility evidence are recorded under `review/dictionary-campaign-20261130`. No scientific definitions were adopted.

November 30 owner disposition following integration PR #44. The owner accepted R-EC-025 (synthetic telemetry), R-TM-042 (bounded observation normalization and provenance), and R-MD-099 (draft charter reference) against their original source lines, operational criteria and both independent reviews of `e8894df06545fc0f4e422fb9dfc27a1f8265fbbf`. The full source mapping, gaps and exact-head evidence are in the private campaign addendum `review/campaign-20261130/ACCEPTANCE_AND_MERGE_READINESS_e8894df0.md`, SHA-256 `a4637f389d07002af606ace43abd3278da329f5fc51f9f18c897584b3cf8f6db`. The ledger retains the other 29 decisions and residuals. R-MD-099 records provenance of a draft. Its adoption, scientific methods and freeze remain owner decisions. The integration merge `ed1bea6aa020d4157c2570e3ab2357b0dd4f3166` has the reviewed tree and retains the approved candidate as its second parent.

November 29 raw-event decision. The owner delegated selection of the next diagnostic batch. The evaluator selects `provenance_v1` through a checkout-owned metrics file, which binds the format to the existing aggregate configuration digest before launch. Each event records local UTC wall time at emission. Receipts bind the physical bytes. Replay uses sequence and simulated tick for ordering. The work order documents the compatibility contract and limits of clock evidence. [Raw-event work order](../docs/work_orders/RAW_EVENT_PROVENANCE.md)

November 29 phase decision. The owner approved delivery by coherent local phase, including both independent reviews and in-scope remediation. R-MD-109 is the first authorized pilot. The routine handoff moves to the reviewed phase boundary. [Standing policy](../AGENTS.md) and [work order](../docs/work_orders/RUN_LIMITATIONS_PHASE.md).

| ID | Timestamp | Decision | Authority | Alternatives considered | Evidence impact | Status |
|---|---|---|---|---|---|---|
| D-001 | 2026-08-22T23:53:26.5645677-04:00 | Use the mandated root because it was absent; no versioned child needed | Work order §5 and guardrails | Existing-root inventory/versioned child (not applicable) | Establishes HS-01 boundary | Adopted |
| D-002 | 2026-08-22T23:53:26.5645677-04:00 | Treat the supplied package as immutable input and copy it only after all declared hashes passed | Work order §3 and AGENTS.md §3.1 | Continue on failed/incomplete package (prohibited) | Establishes package provenance | Adopted |
| D-003 | 2026-08-23T00:00:49.3529527-04:00 | Use versioned official portable GitHub CLI and uv archives inside var/cache, avoiding blocked WinGet and persistent PATH changes | Work order §§5, 7 and host guardrails | WinGet/user MSI (less isolated); browser-only GitHub (fails TC-02) | Minimizes host mutation while satisfying toolchain gates | Adopted |
| D-004 | 2026-08-23T00:00:49.3529527-04:00 | Treat the active Codex desktop task as the existing editing capability; install no separate editor | Work order §7.1 and current task context | Install VS Code (unnecessary host addition) | Preserves host and install budget | Adopted |
| D-005 | 2026-08-23T00:00:49.3529527-04:00 | Preserve bundled Git 2.53 and Python 3.12; do not alter WSL/Windows aliases | Existing-software guardrail | Upgrade/repair/reconfigure (prohibited) | Establishes HS-03 disposition | Adopted |
| D-006 | 2026-08-23T00:01:37.7847911-04:00 | Correct planned uv version from stale indexed 0.12.1 to official API latest stable 0.12.5 before download | Official astral-sh/uv releases API (prerelease=false) | Retain stale version (rejected) | Ensures current stable authoritative source | Adopted |
| D-007 | 2026-08-23T00:08:06.8274608-04:00 | Author approved E-002 official GitHub CLI OAuth web-device flow over HTTPS with no SSH key | Explicit Michael Thiessmeier instruction, 2026-08-23 | Remain blocked; alternate pre-authenticated environment | Permits repository/attestation preflight subject to secure storage verification | Approved |
| D-008 | 2026-08-23T00:12:24.1957399-04:00 | Targeted authenticated-account search found no PACD-named repository; create exact private pacd-simulation with GitHub minimal README initialization | Work order §6 and explicit repository authority | Choose different name (not authorized); create empty repo without default branch (cannot support required PR branch safely) | Establishes unambiguous GH-01/GH-02 and default base branch | Adopted |
| D-009 | 2026-08-23T00:15:30.2657082-04:00 | Select exact stable CPython 3.13.15 from uv catalog; install to unused default managed directory with no bin shim or registry registration and workspace cache | Work order §7.2; official release metadata | Python 3.14 (not needed); existing 3.12 (below target); prerelease (prohibited) | Establishes isolated TC-04 without host Python/PATH/registry mutation | Adopted |
| D-010 | 2026-08-23T00:28:56.7124118-04:00 | Explicitly map distribution pacd-simulation to governed Python module pacd_sim in uv_build configuration | Official uv build-backend module-name setting; architecture package layout | Rename the governed module (rejected); change build backend (unnecessary) | Corrects build inference without changing dependency resolution or architecture | Adopted |
| D-011 | 2026-08-23T01:34:39-04:00 | Treat every identified safety or integrity edge case as release-blocking until corrected and regression-tested | Work-order fail-closed rule; independent safety review | Document defects as limitations (rejected for safety-critical boundaries) | Produced closed-world verification, collision protection, exact action/config binding, rollback invariants, and clean final review | Adopted |
| D-012 | 2026-08-23T01:38:28-04:00 | Establish clean reconstruction in a new retained task-only environment using the exact lock and offline cache | TC-05 and no-deletion boundary | Delete/recreate primary `.venv` (unnecessary and destructive); network re-resolution (less deterministic) | Demonstrates frozen reconstruction while preserving primary state | Adopted |
| D-013 | 2026-08-23T01:42:20-04:00 | Validate the reportable interlock only through an expected denial with no approval record and no output creation | Work order §10; AR-07 | Create an approval record or execute reportable mode (prohibited) | Provides fail-closed evidence without authorizing an experiment | Adopted |
| D-014 | 2026-08-23T01:42:39-04:00 | Use seeds 424242, 424242, and 424243 for the one permitted diagnostic and its replay checks | Acceptance DR-06/DR-07; scenario seed registry | Additional scenarios or comparisons (unnecessary and potentially reportable) | Establishes exact same-seed replay and distinguishable different-seed output without a performance claim | Adopted |
| D-015 | 2026-08-23T01:48:38-04:00 | Retain run outputs, reconstruction environment, and private provenance evidence; do not clean them automatically | No-deletion guardrail; auditability | Delete task-created evidence after validation (not authorized) | Preserves rollback/audit evidence and avoids destructive cleanup | Adopted |
| D-016 | 2026-08-23T02:27:00-04:00 | Deliver only the reviewed feature branch and open PR #1 with the exact work-order title and required body sections; do not merge | Work order §12; verified private repository state | Merge, direct default-branch commit, workflow/release creation, or public visibility (prohibited) | Closes GH-02/GH-05 while preserving author review and default branch | Adopted |
| D-017 | 2026-11-21T19:54:38-05:00 (recorded) | Adopt Apache-2.0 for the covered simulator work, with Michael Thiessmeier as licensor; apply the scope in LICENSING.md and supersede the pending-license instruction | Explicit owner instruction confirming authority and selecting Apache 2.0 in the current conversation | MIT, MPL, AGPL and no-OSS-license alternatives were considered in the proposal; owner selected Apache-2.0 | Software licensing only; no empirical approval, visibility change, public release or grant over separate works | Approved |


## Mission campaign engineering decisions

The November 30 owner authorization covers cumulative engineering, hosted validation and owner-controlled setup. A separate dedicated PR carries the workflow bootstrap. The development credential observed at preflight still has owner powers. Enforcement depends on a separate owner environment, effective rules and readback. The local continuation packet preserves the verified hosted jobs and applies the owner's integration boundary.

The two native measurement choices preserve the binary mission model, seed governance and public legacy contracts. R-MD-086 keeps unknown onset and restoration distinct from an observed zero-duration return. R-MD-093 observes host CPU before the final raw event and memory over the worker's lifetime through that sample. The exact process reading has separate occurrence custody. Only the versioned observation contract contributes to the deterministic simulation comparison. The recorded weights, methods, clock units and limits have diagnostic scope.

### Hosted architecture finding on the mission model-error reader

The hosted Windows unit suite at 838cfa49 found two forbidden imports in the model-error metric. The governing test remains unchanged. The verifier now computes the declared hypothetical memberships from its replayed environment, retains source digests and passes only data to the metric. The reducer accepts ordered ticks, membership lists, source digests, the governed study and mission weights. Other mission consumers receive no environment object through the timeline. The corrective evidence includes the unchanged isolation test and both independently calculated model scenarios. The original failed hosted run remains in the private continuation packet.


### Diagnostic Git query observations

A legitimate preallocation refusal at the 7b1c3b31 checkout retained a generic Git-state reason. Record which of the two fixed reads failed and a bounded reason in future diagnostic error output. Keep the reportable exception's type and message and the ten-second per-command deadline. Neither Git command output nor host paths belong in the additional evidence. A public attempt register has no allocated occurrence to bind in this case. The launcher's exit and an unobserved register slot therefore describe different observations. Preserve the original error and the separately enrolled later successes.


Exact-revision review found two allocated parent recheck refusals at 0d431cff with a failed manifest and register status but an INVALID launcher result. After an invocation owns its paths, inability to reestablish Git state is an interrupted diagnostic. Classify it as a runtime failure, preserve that type through the existing worker channel, retain FAILED records and withhold the completion receipt. An initial Git preflight refusal still precedes allocation. This aligns the command's disposition with the evidence it actually created.

## December 1 owner closeout instruction and integration

The owner instructed that reviewed work be integrated and project records updated,
then development paused until the owner resumes. This is the authority for
merging PR #46 at `547509ef3930c56dd0873c4f1c0347987856f34f` and PR #45 at
`034eec57350616bfe56d68bed89bd64f63c3c363`. The latter preserves reviewed head
`0f3997c4408c100d00dc6de90ea6a595bdb2fa2b` and its exact file tree.

This instruction does not formally close the 15 pending recommendations, decide
R-MD-084, freeze scientific choices, or authorize reportable execution. The three
earlier dispositions are now included on main: the ledger records 32 accepted
and 307 outstanding requirements. The original failed invocation and qualified
R-MD-109 recommendation remain recorded.

PR #43's conflicting integration and the separate owner-credential/ruleset setup
remain outstanding. Historical drafts outside the campaign were preserved.
The [handoff](SESSION_HANDOFF.md) records the exact pause and resumption boundary.

## December 1 owner acceptance of 14 requirements

The owner accepted the original criteria below against the retained independent
behavior and compatibility reviews of candidate `0f3997c4408c100d00dc6de90ea6a595bdb2fa2b`.
PR #45 integrated that implementation at
`034eec57350616bfe56d68bed89bd64f63c3c363` with the same tree
`3dea829c8f34f64232dcf767709cb1cf547c4e08`. This disposition brings the ledger
to 46 accepted and 293 outstanding of 339. The earlier integration instruction
and its 32/307 ledger count are the prior checkpoint. [PR #45](https://github.com/mthiessmeier/pacd-simulation/pull/45)

FM refers to the original Baseline Fairness Matrix v0.1. MD refers to the
original Metric Dictionary and Data Schema v0.1. The [ledger](REMAINING_SCOPE_RECONCILIATION.csv)
retains the original source paths, wording, sections and lines.

Private witness references below are relative to `review/mission-campaign-20261130`
in the designated workspace. The two independent dispositions are
`behavior/FINAL-0f3997c4.md` and `compatibility/FINAL-0f3997c4.md`.
The behavior cases below are recorded in `behavior/criterion-specific-0f3997c4/criteria.json`.
Each compatibility witness preserves its test identifiers and evidence digests.

| Accepted requirement and original source | Original acceptance criterion | Reviewed witness references | Retained limitations |
| --- | --- | --- | --- |
| R-FM-023, FM 3. Equalization Dimensions, line 43 | A matched timeout/retry fixture retains both invocation IDs and proves the same limits applied to both conditions. | `compatibility/pending-15-0f3997c4/R-FM-023.json`. Behavior cases `test_matched_worker_timeout_and_retry`. | Matched worker allocations and retry lineage apply to the observed diagnostic solver. No per-stage CPU or memory equivalence claim. |
| R-MD-070, MD 8. Core Raw Event Schema, line 109 | Substituting another scenario with otherwise compatible events fails before cell outcomes are released. | `compatibility/pending-15-0f3997c4/R-MD-070.json`. Behavior cases `test_rehashed_substitution_cannot_enter_the_planned_cell[scenario_id]`. | Scenario identity binds the governed diagnostic input bytes. |
| R-MD-071, MD 8. Core Raw Event Schema, line 110 | Cross-condition registration and evidence swapping fail even when seed and event counts match. | `compatibility/pending-15-0f3997c4/R-MD-071.json`. Behavior cases `test_rehashed_substitution_cannot_enter_the_planned_cell[condition_id]`. | Condition identity is validated per event on an enrolled supported run. |
| R-MD-075, MD 8. Core Raw Event Schema, line 114 | Stale or substituted policy is detected from the retained action chain and the affected events remain traceable. | `compatibility/pending-15-0f3997c4/R-MD-075.json`. Behavior cases `test_rehashed_substitution_cannot_enter_the_planned_cell[policy_version]`. | On policy mismatch, the verifier withholds unverified policy trace and episode provenance from its output. The retained raw action chain still identifies affected decisions and dispatches through their recorded policy and state bindings for audit. Those records carry no authority to release a verified result. |
| R-MD-081, MD 9. Episode Summary Schema, line 124 | Two episodes with identical seed/config remain distinguishable by identity on read. | `compatibility/pending-15-0f3997c4/R-MD-081.json`. Behavior cases `test_native_episode_accounting[diagnostic_identity_smoke.yaml-diagnostic_baseline.yaml-initial0-review0]`, `test_native_episode_accounting[diagnostic_review_override_veto.yaml-static_review.yaml-initial1-review1]`, `test_native_episode_accounting[diagnostic_service_interruptions.yaml-static_review.yaml-initial2-review2]`, `test_same_seed_semantic_hashes_match_and_different_seed_is_distinguishable`, `test_native_process_peers_and_normalized_repeats[review_coordinated.yaml]`, `test_native_process_peers_and_normalized_repeats[review_independent.yaml]`. | Occurrence identity stays distinct even when replay semantic identities agree. |
| R-MD-082, MD 9. Episode Summary Schema, line 125 | A valid run for another condition or scenario cannot release a measurement for this cell. | `compatibility/pending-15-0f3997c4/R-MD-082.json`. Behavior cases `test_native_summary_rejects_refreshed_substitutions[coherent_foreign_row]`, `test_rehashed_substitution_cannot_enter_the_planned_cell[condition_id]`, `test_rehashed_substitution_cannot_enter_the_planned_cell[scenario_id]`. | A different prospectively expected condition cannot obtain an eligible measurement. |
| R-MD-087, MD 9. Episode Summary Schema, line 130 | A pending referral, review denial and hard prohibition remain distinguishable with unique candidate/action joins. | `compatibility/pending-15-0f3997c4/R-MD-087.json`. Behavior cases `test_native_episode_accounting[diagnostic_identity_smoke.yaml-diagnostic_baseline.yaml-initial0-review0]`, `test_native_episode_accounting[diagnostic_review_override_veto.yaml-static_review.yaml-initial1-review1]`, `test_native_episode_accounting[diagnostic_service_interruptions.yaml-static_review.yaml-initial2-review2]`. | Distinct obligation counts apply to attributable observed policy occurrences on completed episodes. |
| R-MD-088, MD 9. Episode Summary Schema, line 131 | Cross-check each execution to a corresponding observed verification outcome or an explicit missing status. | `compatibility/pending-15-0f3997c4/R-MD-088.json`. Behavior cases `test_derived_execution_peers_and_stage_joins[diagnostic_identity_smoke.yaml-diagnostic_baseline.yaml-1-0]`, `test_derived_execution_peers_and_stage_joins[diagnostic_review_override_veto.yaml-static_review.yaml-0-0]`, `test_derived_execution_peers_and_stage_joins[diagnostic_mission_recovery_rollback.yaml-static_review.yaml-1-1]`, `test_actual_failure_is_retained_without_identity_or_verified_measurement`. | Each observed execution links to verification or an explicit missing result. Prefix-only exceptions do not establish post-failure physical state. |
| R-MD-090, MD 9. Episode Summary Schema, line 133 | An observed benign event with an adverse response still counts as a control case and exposes its failed outcome. | `compatibility/pending-15-0f3997c4/R-MD-090.json`. Behavior cases `test_native_case_partitions_and_original_inventory[diagnostic_guarded_benign.yaml-review_coordinated.yaml-4-1]`, `test_native_case_partitions_and_original_inventory[diagnostic_identity_smoke.yaml-diagnostic_baseline.yaml-1-0]`, `test_empty_and_passive_inventory_retains_unassessed_cases[diagnostic_guarded_adverse.yaml-0]`, `test_empty_and_passive_inventory_retains_unassessed_cases[diagnostic_sensor_outage.yaml-3]`. | Current diagnostic acceptance covers a correctly classified benign case whose submitted action causes an observed binary modeled mission interruption. Other sources of harm, use cases or safety claims do not follow. |
| R-MD-094, MD 9. Episode Summary Schema, line 137 | Raw JSONL and Parquet project to the same semantic digest; a swap is detected via the verified link. | `compatibility/pending-15-0f3997c4/R-MD-094.json`. Behavior cases `test_jsonl_parquet_and_manifest_semantic_hashes_agree[same_seed_a]`, `test_jsonl_parquet_and_manifest_semantic_hashes_agree[same_seed_b]`, `test_jsonl_parquet_and_manifest_semantic_hashes_agree[different_seed]`, `test_native_summary_rejects_refreshed_substitutions[coherent_foreign_row]`. | Both raw physical encodings agree semantically and remain subject to source/registered custody. |
| R-MD-095, MD 9. Episode Summary Schema, line 138 | Independent calculation reproduces the digest with no circular field; edited summary bytes/semantics fail verification. | `compatibility/pending-15-0f3997c4/R-MD-095.json`. Behavior cases `test_native_summary_reconstructs_both_versioned_peers`, `test_native_summary_rejects_refreshed_substitutions[false_self_digest]`, `test_native_summary_rejects_refreshed_substitutions[csv_only]`. | The paired derivative self-digest excludes itself and generated bytes match the appropriate original schema. |
| R-MD-096, MD 9. Episode Summary Schema, line 139 | A clean valid summary from a different revision cannot be assigned to the intended cell. | `compatibility/pending-15-0f3997c4/R-MD-096.json`. Behavior cases `test_rehashed_substitution_cannot_enter_the_planned_cell[code_commit]`, `test_revision_drift_or_unbound_manifest_preserves_failed_attempt[worker]`, `test_revision_drift_or_unbound_manifest_preserves_failed_attempt[receipt]`, `test_revision_drift_or_unbound_manifest_preserves_failed_attempt[receipt_manifest]`. | Read prior archives in their producer checkout. An otherwise valid summary from a different revision cannot substantiate an intended cell. |
| R-MD-103, MD 10. Run Manifest Additions for Phase 2, line 151 | Changing a metric definition alters its reviewed identity and prevents silent cross-version aggregation. | `compatibility/pending-15-0f3997c4/R-MD-103.json`. Behavior cases `test_verified_dictionary_binds_original_source_and_actual_rules`, `test_mixed_verified_identities_withhold_paired_and_all_slot_aggregates`. | A draft calculation identity and compatible aggregation are verified. This does not approve the methodology or formulas. |
| R-MD-107, MD 10. Run Manifest Additions for Phase 2, line 155 | A skipped test is never reported as passed; validation for a different revision cannot substantiate this run. | `compatibility/pending-15-0f3997c4/R-MD-107.json`. Behavior cases `test_recorder_observes_actual_pytest_phase_outcomes`, `test_unit_validation_is_independent_of_in_episode_status`, `test_collection_and_process_failures_remain_visible[0-1-changes0-PASSED]`, `test_collection_and_process_failures_remain_visible[1-1-changes1-FAILED]`, `test_collection_and_process_failures_remain_visible[0-0-changes2-INCOMPLETE]`, `test_collection_and_process_failures_remain_visible[5-0-changes3-INCOMPLETE]`, `test_collection_and_process_failures_remain_visible[0-1-changes4-COMPLETED_WITH_SKIPS]`, `test_collection_and_process_failures_remain_visible[0-1-changes5-INCOMPLETE]`, `test_collection_and_process_failures_remain_visible[0-1-changes6-FAILED]`. | Fixed locally recorded unit witness, including explicit skips, failure and revision/lock references. The complete integrated release validation is an independent gate. Deep Windows fixture paths can exceed this Git installation's default filename limit. The recorder retained the original adverse outcome. The retained deep-workspace record shows 388 passes and 53 setup failures. Separate standard-workspace and same-depth process-scoped Git long-path runs each passed 441 tests. |

**R-MD-109 remains partial.** Its original criterion is “A reviewer can recover
the applicable limitation set from observed provenance and detect modification.”
The original 337b6aef invocation `3b4424954956480191b4a822f6349eb2` remains
FAILED with no completion receipt or eligible completed measures. Its specific
cause remains unresolved and the original sweep remains 91/92. The two successful
same-input invocations, the separate later 92/92 historical sweep and the
exact-candidate 93/93 sweep are distinct observations. Bring this recommendation
back after the historical failure's relevance to the original criterion has been
explicitly dispositioned. See `behavior/original-finding.md` and
`compatibility/pending-15-0f3997c4/R-MD-109.json` in the retained private packet.

The approvals apply to bounded `NON_REPORTABLE_DIAGNOSTIC` engineering. Draft
methodology, empirical effectiveness, general operational safety and authority
for reportable execution remain outside these approvals. R-MD-084, PR #43, main
protection activation and credential separation retain their separate dispositions.
Development remains paused.

## December 22, 2026 · Clarification of the R-MD-082 limitation

The December 1 acceptance and its original criterion stand. The limitation
for R-MD-082 in that decision named only condition. Read it in full as follows.

A valid run belonging to a different prospectively specified scenario or condition cannot release an eligible measurement for the planned cell.

The [provenance cases](../tests/scenario/test_episode_provenance.py) exercise
valid alternatives and correct enrollment. The [event tests](../tests/scenario/test_definition_events.py)
challenge rehashed scenario and condition identifiers. The
[summary tests](../tests/scenario/test_identified_summary.py) check the native
positive case and substituted rows. The [audit](../docs/work_orders/ACCEPTANCE_INTEGRITY.md)
distinguishes the two CSV fields for R-FM-023 and lists the additional evidence
references. This clarification leaves the historical record, acceptance roster,
scope, scientific decisions and integration authority unchanged.
