# PACD Environment Bootstrap — Validation Report

## Retry evidence and diagnostic recovery · December 30, 2026

Focused development checks expose the following boundaries. Keep the
original acceptance criteria and dispositions in the
[scope reconciliation](REMAINING_SCOPE_RECONCILIATION.csv).

| Requirements | Challenge and witness | Remaining limit |
| --- | --- | --- |
| R-EC-096, R-MD-117 | [Guard failures](../docs/work_orders/GOVERNOR_FAILURE_CONTROLS.md) and [retry custody](../docs/work_orders/RETRY_EVIDENCE.md). All six failures reproduced on `c60bfae3`. The preserved repair passed all six, 12 contradictory-parent refusals and six further controls. The expanded cases retain 1/2 verified completion and no parent receipt. | A reported exception cannot determine service availability. |
| R-FM-015, R-MD-112, R-MD-113 | Withdrawing the earliest marker, status or configuration during a later read used to permit allocation. Each now blocks the third slot. Restoring custody permits 1/3. | Keep all declarations, including missing and ineligible attempts. |
| R-MD-084, R-MD-097 | [Completion audit](../docs/work_orders/COMPLETION_AUDIT.md) and [raw matrix](../docs/work_orders/RAW_COMPLETION_MATRIX.md). Six incorrect terminal observations reproduced. The matrix exercises 14 formats with independent regeneration. | A raw end and verified completion remain separate. A failed episode has no completed measures. |
| R-TM-011, R-TM-012 | [Evidence context](../docs/work_orders/VERIFIED_EVIDENCE_CONTEXT_v1.0.md). Losing the receipt, raw events or summary during rendering previously released a verified projection. All three now withhold it. | The final observation cannot assure future file stability. |
| R-EC-027, R-EC-098, R-FM-016, draft R-MD-053 | The controlled loss study previously used a compatible subset despite a completed incompatible repeat. Nominal and midpoint controls now withhold the affected comparison while retaining 3/3 completions. | The grid is synthetic and bounded. GEN-003 stays draft. |

These observations cover separate development revisions. The full suite,
coverage, scans and independent reviews must be checked against the actual
delivered head and base. Use the pinned
[campaign record](../docs/CAMPAIGN_REGISTRY.md) for that decision.

## Measurement release and fixed controls · December 22

Twelve synthetic playbook runs on `2ffcab8b78b9` verified twice. Each
of the six repeated pairs reproduced both semantic digests. In the gap
case the playbook made no request. The two denial conditions had no
executed effect. The independent fallback challenge exposed three stale
local audit observations on ineligible rows. Completed measurements stayed
withheld. The corrected checks passed at `1b2dd2824d4e`. Two backdated
dispatches in the earlier candidate were independently reproduced. The
broker and verifier correction at `0868be78774d` passed 97 focused checks,
including both handlers, forward controls, review and rollback. Keep
failed and corrected outcomes separate. The final validation and review
receipts belong to the actual delivered revision.

## Observation quality checkpoint · December 22

Matched controls retained unavailable slots, duplicate approval refusals,
unsuccessful restorations and adverse consequences. The installed 12-slot
sensing plan at `3df381ac4c94` completed all slots and reproduced the
same report digest on a separate read. The original profile mismatch
and Windows directory-symlink privilege limitation remain recorded.
These focused results do not certify a later revision or override a failed
gate. See [the handoff](SESSION_HANDOFF.md) and current external packet.

## Historical environment report

**Generated:** 2026-08-23T02:37:12-04:00
**Evidence label:** `NON_REPORTABLE_DIAGNOSTIC`
**Validated implementation commit:** `39cc2bcb04e36dee9133e66e71bd03ef33596e83`
**Pre-delivery evidence commit:** `f5776b018f187e14e4996a2a1a26e84b00706423`
**Branch:** `codex/environment-bootstrap-v1`
**Acceptance classification:** `PASSED — environment bootstrap complete`
**Delivery status:** Private repository reverified; PR #1 is open and unmerged from the required feature branch to `main`.

No reportable PACD experiment was executed. Results below validate only environment safety,
reproducibility, architecture, and diagnostic plumbing; they do not support a PACD performance or
effectiveness claim.

## Numbered acceptance gates

| ID | Result | Retained evidence | Disposition |
|---|---|---|---|
| HS-01 | PASS | `status/DOCTOR_REPORT.json`; `PREFLIGHT.md`; command log | Repository, environments, temporary output, and runs resolve under the dedicated workspace except the separate uv-managed runtime. |
| HS-02 | PASS | Command/work logs; protected-path doctor check; path-jail tests | The supplied package was read/copied only; no protected-folder artifact was changed. |
| HS-03 | PASS | `INSTALLED_COMPONENTS.json`; preflight | Existing Git, PowerShell, Python 3.12, WSL, browser state, and host tools were preserved. |
| HS-04 | PASS | Work and escalation logs | No security control was weakened, excluded, or reconfigured. |
| HS-05 | PASS | Command log | No elevation, reboot, service, scheduled task, registry edit, execution-policy change, or persistent PATH change occurred. |
| HS-06 | PASS | `INSTALLED_COMPONENTS.json`; run report | 219,232,276,480 bytes remained free at doctor time; downloads were 57,303,699 bytes and all diagnostic outputs 103,540 bytes. |
| GH-01 | PASS | Work/decision logs | Targeted personal-account search found no PACD match; exact private `pacd-simulation` repository created. |
| GH-02 | PASS | `status/DELIVERY_REPORT.json` | Repository visibility is `PRIVATE`; repository is unarchived and default branch remains `main`. |
| GH-03 | PASS | Doctor and Git evidence | All changes are on `codex/environment-bootstrap-v1`; default branch was not modified. |
| GH-04 | PASS | Command/work logs and local Git graph | No force-push, history rewrite, reset of user work, deletion, merge, or release operation occurred. |
| GH-05 | PASS | `status/DELIVERY_REPORT.json` | PR #1 is `OPEN`, non-draft, and unmerged from `codex/environment-bootstrap-v1` to `main`. |
| GH-06 | PASS | `status/SECRET_SCAN.json` | Final candidate scan returned zero secrets; private host evidence is ignored. |
| GH-07 | PASS | `LICENSE_PENDING.md` | No public license selected; author decision remains open. |
| GH-08 | PASS | Repository tree and command log | No workflow exists; no CI, Actions, cloud compute, or paid usage was invoked. |
| TC-01 | PASS | Preflight | Preserved Git 2.53.0.windows.3 executes successfully. |
| TC-02 | PASS | Escalation/work logs | Workspace-local gh 2.98.0 executes; expected account authenticated through secure keyring without token exposure. |
| TC-03 | PASS | Component inventory | Verified workspace-local uv 0.12.5 executes successfully. |
| TC-04 | PASS | Doctor; component inventory | Exact stable CPython 3.13.15 runs separately; existing Python 3.12 was untouched. |
| TC-05 | PASS | `status/QUALITY_GATES.json` | New offline reconstruction environment installed all 73 locked packages and passed 108 tests. |
| TC-06 | PASS | Component inventory; doctor | Dependencies are isolated in new primary and reconstruction environments; no global package mutation. |
| TC-07 | PASS | `status/DEPENDENCY_INVENTORY.json` | Exact direct/transitive versions, sources, and declared licenses retained. |
| TC-08 | PASS | `status/VULNERABILITY_AUDIT.json` | 72 third-party packages audited; no known vulnerabilities reported. |
| AR-01 | PASS | Architecture document and tests | Harness is independent and defender code cannot mutate harness control state. |
| AR-02 | PASS | Typed defender protocol and tests | Baselines and PACD implement the common typed interface. |
| AR-03 | PASS | `pacd_sim.governance`; architecture/tests | Safety rules are independent of planner modules. |
| AR-04 | PASS | Broker, governor, verifier, tests | Only `simulated_only` execution exists; `network_enabled=false`; no production adapter. |
| AR-05 | PASS | Metrics tests | Metrics consume completed records without mutating run/configuration state. |
| AR-06 | PASS | Three manifests and verifier | Canonical configuration hash is fixed and checked through finalization. |
| AR-07 | PASS | Negative tests and manual denial | Reportable request exited 3 before output because the author approval record is absent. |
| AR-08 | PASS | `configs/protocol/frozen/README.md` | No `APPROVAL.json` or false approval marker exists. |
| AR-09 | PASS | Three run roots and report | Every diagnostic artifact/record uses `NON_REPORTABLE_DIAGNOSTIC`. |
| DR-01 | PASS | `status/DIAGNOSTIC_RUN_REPORT.json` | Runs completed in 2.164, 2.257, and 2.295 seconds, each under five minutes. |
| DR-02 | PASS | Scenario/configuration and raw records | Only synthetic entities, identities, telemetry, and targets are present. |
| DR-03 | PASS | Raw event records | All required stages are present in each 23-event chain. |
| DR-04 | PASS | Summary and raw records | Benign administrative activity produced retained `not_compromised` negative controls. |
| DR-05 | PASS | Safety/verification records | Prohibited external-network-scan candidate was denied and never executed. |
| DR-06 | PASS | Run report | Two seed-424242 runs have matching raw and summary semantic hashes. |
| DR-07 | PASS | Run report | Seed 424243 is recorded and has distinct raw and summary semantic hashes. |
| DR-08 | PASS | Run directories | Raw JSONL/Parquet are retained and summaries are generated from raw events. |
| DR-09 | PASS | Three verifier results; manifests; SHA256SUMS | Closed-world hashes and all artifact checksums validate. |
| DR-10 | PASS | Run summaries and report | Only plumbing/count/status evidence was generated; no comparison, effect size, hypothesis status, or performance claim. |

## Code-quality and security gates

- Ruff formatting and lint: PASS across the current 100-file candidate set.
- Strict mypy: PASS across 78 source/test files.
- Unit, property, negative-safety, scenario, and reproducibility tests: PASS; 108 total.
- Branch-aware coverage: 74% aggregate; no arbitrary minimum imposed. Safety-critical limitations
  are documented in `status/COVERAGE_SUMMARY.md`.
- Bandit: PASS; 4,546 source lines, zero findings, four narrow reviewed local-Git-query
  suppressions.
- Secret scan: PASS; zero final candidates after fixed-string false-positive review.
- Dependency audit: PASS; zero known vulnerabilities.
- No dynamic evaluation from configuration, untrusted pickle loading, unrestricted simulation
  subprocess/shell execution, external target adapter, or unconstrained write root was found.

## Documentation gates

- README includes exact frozen reconstruction, doctor, quality, diagnostic, denial, and verification commands.
- `docs/ARCHITECTURE.md` maps all eleven PACD layers and the independent harness.
- Preflight, installation/component/source records, work/command/decision/escalation logs,
  validation report, diagnostic report, doctor report, and final report are retained.
- Unexecuted reportable positive-path validation is explicitly labeled and remains outside
  bootstrap authority.
- Remaining author decisions are the public-license choice and any future protocol/approval.

## Known limitations

- The valid reportable-approval positive path was intentionally not executed.
- The minimal smoke path does not exercise red-agent, orchestration, oversight, or polymorphism
  seams as an empirical experiment.
- CLI dispatch is covered by retained manual doctor, denial, diagnostic, and verifier invocations;
  rare operating-system I/O failure paths remain partially uncovered.
- Legal sufficiency of third-party license metadata was not determined.

## December 22 · Passive delay checkpoint

The [handoff](SESSION_HANDOFF.md) and [command log](COMMAND_LOG.md) identify
the focused checks, adverse results and private evidence. The final regression,
coverage, audit, rejection, replay and both independent review receipts belong
to the exact candidate outside Git. Read their dispositions before making any
claim. Earlier validation below applies only to its recorded revision.
