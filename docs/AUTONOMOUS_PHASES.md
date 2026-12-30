# Autonomous phase schedule

## Standing delivery workflow

The [December 22 instruction](../AGENTS.md#6-git-and-github-rules) governs
sanitized GitHub work. The schedule and past approvals below describe their
own dates. Recheck the current handoff, decisions, ledger and pending PRs at
startup. Keep distinct records for main, accepted work awaiting integration,
verified recommendations and incomplete engineering. Reconcile the owner
queue from original criteria and current evidence. Route only supported
recommendations and decisions needing owner judgment. Keep scientific choices
separate. A publication, a review pass and a merge have no acceptance effect.

Append a private campaign checkpoint at startup, after each commit, on
interruption and at delivery. Verify the actual branch, worktrees, incomplete
operations, deadline, retained hashes and recovery command. When registry
tooling is on a separate candidate, run it from that verified checkout.
Bind receipts outside the delivered commit. Store a sanitized summary on the
development branch. Withhold claims when evidence is unavailable. Inventory
overlapping work and preserve each candidate before preparing a public branch.

Use a draft while validation is incomplete. Reconcile the full outgoing range
before each push. Recheck the exact PR head, base and hosted jobs after posting.
Address findings, rerun affected checks and record new independent dispositions.
An outstanding decision blocks only work that depends on it. Continue authorized
batches within the original delivery budget. Follow the [proposed integration
controls](INTEGRATION_CONTROLS.md) for design context. Activation is authorized only in an isolated owner environment.

## Integration checkpoints

Follow the [staged bootstrap](../AGENTS.md#staged-integration-bootstrap).
Use [the owner workflow](OWNER_WORKFLOW.md) to refresh the seven views at
startup, after integration and at delivery. Record every head, base, policy,
tested tree, external receipt, hosted job, control gap and outstanding owner
decision in the private checkpoint. Verify the actual integration and its
post-merge jobs before relying on a new baseline. A failure suspends further
integration. Continue eligible engineering without granting further time.

## Verified starting point

On November 29, merged main was `9ca4a794fb32479eaa6350f2605c8fac1a534ae9` (PR #42). The ledger at `f97976234d984f0b2d2b007f42cdb4eb952bb6ef` records 29 accepted and 310 outstanding unique implementation/control requirements (257 partial, 52 open, one not yet evidenced). PR #32 closed R-EC-020 and R-EC-022 against the 312 baseline. Of 558 source units, 119 are draft methodology, three explicitly deferred and 97 contextual. The 310 include 129 implementation and 181 acceptance/control requirements. PRs #33–42 added mission attribution and friction, POL-001–007 and matched specialist proposals. For instance R-TM-047 still needs contested decisions, order and deadlock coverage. Check live code, tests and reviews before scheduling more work. Draft PR #43 covers development-seed sensitivity. PRs #9, #11 and #24 also remain drafts at assessment. GitHub reports public visibility. The original charter granted local execution only.

The decision register v1.7, DEC-038 and the DEC-052 accepted v17 print master (DOCX SHA-256 `f9c1210d64bedf9c370cf5aa9340079dfa747ae5f51cdcb5e7aa3d896ff3256e`) preserve the Chapter 4 architecture and Chapter 6 evaluation boundary. Use the [architecture](ARCHITECTURE.md), [original WP00–WP15 criteria](REMAINING_IMPLEMENTATION_PLAN.md) and [row-level ledger](../status/REMAINING_SCOPE_RECONCILIATION.csv). The evaluation harness remains outside the eleven layers. Only simulated state transitions are permitted. Defenders receive observations, the governor decides, the broker enforces and the verifier reconstructs. Preserve unsuccessful attempts, adverse effects, explicit denominators and unknown observations. Keep fixtures, seeds, policies and measurements outside defender control.

## Campaign records

Use [the registry](CAMPAIGN_REGISTRY.md) and [index](CAMPAIGN_INDEX.md) with
the existing handoff. At startup inspect worktrees, locks and unfinished
operations, then list, verify and recover the exact head. Recheck source and
remaining authority. Append at startup, after each commit, on interruption and
at delivery. Record the original deadline, blockers, evidence and next command.
Store candidate-specific results and both review receipts outside the commit.
Neither a restart nor a checkpoint grants new scope or time.

## Approval and execution

The owner approves a coherent, independently verifiable outcome, its included IDs, dependencies, budget and boundaries. A phase can combine related requirements and implementation instances across the families below. Size the authorized outcome for approximately two to six hours, including review and remediation. Define its normal entry points, contrasting fixtures, positive and rejection oracles, replay/compatibility cases and reserved decisions before changing behavior. Milestones and commits stay small. Apply [AGENTS.md](../AGENTS.md) throughout. Only the [R-MD-109 pilot](work_orders/RUN_LIMITATIONS_PHASE.md) has implementation authority at this transition.

In the existing [handoff](../status/SESSION_HANDOFF.md) record authority, base, branch, verified SHA, next eligible milestone and command, elapsed/remaining budget, dirty paths, obligations, failures and evidence locations. Checkpoint after each commit and before an interruption. On resume inspect Git first, identify code versus evidence commits, verify evidence hashes and replay unfinished checks. Never infer a pass from an interrupted command. Keep consequential choices in the decision log. Update the existing ledger with criterion-specific implementation paths, tests, accepted revision and independent review only when warranted. Preserve source text and standing controls. Re-run `python docs/work_orders/check_reconciliation.py <handoff-directory>` on reconciliation changes.

Use targeted unit, negative, scenario and replay checks at each milestone. On the clean final SHA use the README's frozen lock, reconstructed environment, doctor, hooks, strict typing, complete pytest with branch coverage, Bandit, secret and dependency scans, external-capability boundary checks, same-seed regeneration, reportability denial and ledger check. Record commands, exit codes, lock, scope, digest and skips. Fresh behavior and compatibility reviewers can work concurrently from isolated exact-head checkouts. A blocking finding requires correction, affected tests and updated dispositions on the delivered SHA. Keep final reviewer attestations in the local evidence packet outside that commit. An unavailable reviewer, exceeded budget or unresolved failure produces a resumable handoff. Record implementation, testing, review and owner acceptance distinctly. Preserve the local delivery and publish eligible work under the standing instruction. Apply the staged integration rules.

## Requirement routing

Each ID below has one primary scheduling family. For example, MD109 means R-MD-109 and WO047–052 refers to the inclusive WO range. The table retains each ledger row's cross-package dependencies and acceptance criteria. A family can supply multiple phases. All phases inherit the verification, stop and independent-review rules above.

| Family | Primary requirement IDs | Prerequisite and verifiable milestones | Acceptance challenges and boundary |
|---|---|---|---|
| A. Run limitations | MD109 | Existing manifest, controlled fixtures and verifier. Bind and recover applicable limitations, then challenge substitutions on both opted-in fixtures. | Legacy byte compatibility, receipt binding, distinction between an absent observation and zero. |
| B. Wire contracts and provenance | WO047-052,058-061,068-070 TM025 MD066,076,078-079,100-101,104 | Existing reader/writer pair and governed configuration. Deliver a typed contract and joined provenance, then replay the predecessor and current forms. | Reject unknown, duplicate and null fields. MD-076 needs exact JSONL and Parquet digest identity or an owner disposition. |
| C. Enterprise and mission state | WO057,071,076 TM013,024,031,055 EC018,021,023 MD086 | Accepted enterprise population and dependency fixtures. Model the approved lifecycle and trace its mission consequences through reset, failure and restoration. | Invariant and replay tests for immutable state, unique IDs and censored restoration. Escalate calibrated harm choices. |
| D. Observation and belief | WO064 TM011-012,029-030,043,059 MD092 | Verified observation prefix and controlled sensor streams. Normalize the approved sources, reconstruct conflicting evidence, then check the observer boundary. | Duplicate, stale, absent and correlated observations have distinct outcomes. Ground truth stays with the evaluator. |
| E. Governance and recovery | WO062-063,066 TM015,018,020,033-034,036-037,039-040,048,050-051 EC026 | Independent governor, one-shot permit and simulated broker. Bind the approved contract, exercise refusal and recovery, and reconstruct effects. | Deny replay, stale and mismatched permits. Retain failed rollback. Escalate changes to authority. |
| F. Simulated oversight | TM019,038,049,058,070 EC027 MD089 | Governed reversible action and queue. Trace decisions, expiry, dispatch recheck and downstream effects across the approved cases. | Exercise late, missing and conflicting review, capacity and censored time. Human-study authority remains separate. |
| G. Defensive operators and selection | WO079 TM016,044-046,056,065,067 | Permitted observations, typed actions and independent authorization. Implement approved defensive choices and fallback, then compare against a matched control. | Test budget, adverse cost, no-op, rollback and class coverage. Full closure accounts for six classes. |
| H. Specialist coordination | TM017,047 | PR #41 matched role and admission contracts. Define and challenge the approved conflict and sequencing behavior, then replay the arbitration record. | Permute order, duplicate offers, deadlock and fallback. Admission remains independent. |
| I. Synthetic scenario evidence | WO077 TM014,032 EC040 | Controlled offline fixture and evaluator-owned state. Specify expected abstract trajectories and invariant cases, then replay observable events and preserve residuals. | Use bounded passive fixtures, no operational attack workflows or external capabilities. Distinguish conditional responses from exogenous inputs. |
| J. Defender and reference conditions | WO078 TM023 FM006-013 EC050 | Common observation interface and applicable defensive mechanics. Exercise versioned condition behavior and its matched control, then reconstruct privileges. | Challenge hidden information, undeclared resources and shared-state leakage. Track eight condition definitions. |
| K. Comparison fairness | WO127 TM002,068 EC051-053,108 FM001,015-022,024-030,032-036,051-055,057-059 MD102 | Working comparison cells and enrollment. Declare authentic and controlled forms, measure the approved parity dimensions and expose asymmetries. | Reject mismatched allocations and missing partners. Preserve all sixteen fairness dimensions. |
| L. Raw-derived outcomes | WO080,128 TM021,052,054,060,069 EC090,125,129 MD001,003-006,085,093,097 | Verified attributable source events. Derive the approved endpoints, independently reproduce units and denominators and challenge missing observations. | Apply one definition across conditions. Retain adverse tails and calibrated-choice reservations. |
| M. Failure and safety tails | TM027,057 EC102,128 MD002,084,091,112-114,116-117 | Attempt custody and retained terminal evidence. Inject the approved failure stages and reconstruct disposition, observation and missingness separately. | Incomplete, invalid and retried partners stay visible. Preserve prohibited/catastrophic events by identity. |
| N. Negative controls and adverse regimes | WO129 TM061,063,072 EC071,094-100,106-107 FM056 | Working mechanism for each selected control. Run benign and unfavorable bounded cases, then reconstruct observations and invariants. | Cover each of the sixteen families and ten named controls before full closure. Preserve adverse outcomes. |
| O. Calibration, ablation and sensitivity | WO065,082-085,130 EC104-105,109 FM049 | Verified endpoint, comparison and development seed class. Declare factors, vary only the intended mechanisms, then replay and document exposure. | Separate repeats from replicates and check adverse cases. Inspect PR #43 before seed sensitivity. Retain all ten draft ablations. |
| P. Reconstruction and traceability | WO053-056,093-095,124,126,131-132,135,144 TM066,071,081 EC010,126-127,130-131 | Reviewed diagnostic slice with exact source identities. Rebuild the packet in a clean checkout, regenerate outputs and challenge each proposed closure. | Compare source criteria, configuration, code, failure records and independent reconstruction. Disclose every remaining gap. |
| Q. Standing engineering controls | WO001-002,013-027,037-044,086,088,096-114,116-123,133-134,137-143,145-149,151-159 EC003,017,028 | Applicable from preflight through phase delivery. Run the phase gates, review the exact head and account for each outstanding process obligation. | Record external and merge-specific criteria as pending until independently evidenced. Preserve historical source wording. |
| R. Reserved protocol decisions | EC073,110-111,123,133-137,139 FM050 | Completed prerequisite development evidence. Prepare a discrepancy and readiness packet for the owner, retaining unresolved choices. | Freeze, reportable seed selection, reportability and scientific disposition require separate owner authority. |

Route the 119 draft rows by subject within these families. The metric families SEC, MIS, POL, SAF, GOV, CAL, GEN and OPS retain all 47 IDs and their draft status. The three deferred H6 rows (R-TM-062, R-TM-073, R-EC-016) require human-study authority. Accepted requirements remain regression obligations where applicable.

## Parallel worktrees

The repository reconciliation command also checks the routing table against the live outstanding IDs. When a row is formally closed or a new requirement enters scope, update the primary route in the same change. Draft and deferred source rows stay outside this implementation count.

Assign worktrees under the workspace repo directory with separate environments, scratch paths and invocation IDs. C can own environment and lifecycle fixtures while D owns evidence normalization and its tests. P can reconstruct accepted evidence independently in a clean clone. One integrator owns shared configuration registration, CLI wiring, the ledger and the handoff. Serialize edits to those paths and test the combined head. Preserve unrelated worktrees and branches. External actions, destructive changes, unresolved scientific choices and safety-boundary changes require escalation.

## Before each publication and integration review

Use the [requirements integrity procedure](governance/integration/CRITERIA.md)
on every target, including stacked branches. Check original text and criteria
against WP00, verify recorded evidence at its actual revision and retain
adverse results. Both independent behavior and compatibility reviews must
explicitly test for semantic scope narrowing in dispositions, limitations and
evidence. Record separate counterexamples and consequences. Refer substantive
gaps to the owner without changing the acceptance. Preserve the dated history
and require an explicit, versioned owner decision for any amendment.

## Main and branch lifecycle

Follow the [December 22 branch procedure](governance/integration/BRANCHES.md)
at startup, at each campaign checkpoint and after integration. Keep main
authoritative. Verify actual ancestry, trees, evidence, worktrees and
dependencies. Keep the disposition register private. Use the supplemental
conditional authority for #49 and the routine parts of #51 only when all
existing requirements pass. Preserve reserved changes for their applicable
review. Prepare one historical retirement decision. Never infer deletion or
scientific authority from integration.
