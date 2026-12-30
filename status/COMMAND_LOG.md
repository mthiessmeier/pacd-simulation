# PACD Environment Bootstrap — Command Log

## December 30, 2026 · Retry evidence and diagnostic recovery

Use an isolated checkout in the PACD workspace. Compare the six original
policy cases on `c60bfae3` and `a4475d45` with separate frozen environments.
On the successor, run the expanded scenarios as well.

```powershell
uv sync --frozen --offline --all-groups --python 3.13.15
uv run --offline --frozen --no-sync pytest -v tests/scenario/test_policy_unavailable.py tests/scenario/test_mission_allocation.py
uv run --offline --frozen --no-sync pytest -v tests/scenario/test_policy_outage_control.py tests/scenario/test_execution_outcomes.py tests/scenario/test_failed_rollback_observation.py tests/scenario/test_hard_failures.py
uv run --offline --frozen --no-sync pytest -v tests/scenario/test_completion_audit.py tests/scenario/test_episode_occurrence.py tests/reproducibility/test_raw_completion_matrix.py
uv run --offline --frozen --no-sync pytest -v tests/scenario/test_source_conflict.py tests/scenario/test_passive_sources.py tests/scenario/test_telemetry_degradation.py
```

These focused reproductions supplement the [full phase gates](../docs/AUTONOMOUS_PHASES.md).
The private records keep exact selections, exits, failed experiments, evidence
hashes, review revisions and complete gate results outside the tested tree.

## December 22 · Observation quality and guarded recovery

See the [diagnostic commands](../docs/work_orders/OBSERVATION_QUALITY_CAMPAIGN.md)
and [registry procedure](../docs/CAMPAIGN_REGISTRY.md). The private command
records bind inputs, invocation, exit, revision and elapsed time. They retain
failed probes, changes and repeat results separately.

## December 22 · Passive telemetry development and recovery

The [work order](../docs/work_orders/PASSIVE_DELAY.md) gives the comparison
commands. The [registry guide](../docs/CAMPAIGN_REGISTRY.md) covers recovery.
The local development history retains the individual invocation outcomes.
Initial recovery, inventory, type, format and test-oracle failures were
recorded before remediation. Access denials on historical evidence remain.
An earlier candidate failed its dependency audit and independent review of
fractional UTC ordering. The subsequent project lock changes only filelock
to 4.7.0. Registry ordering preserves all seven supported fractional digits.

The reviewed local candidate completed its synthetic two-seed timing and
loss checks, refusal cases, byte replay, regression, advisory check and
independent reviews with the limitations in [the handoff](SESSION_HANDOFF.md).
Use the full `--telemetry-degradation` option for the legacy loss report.
The formerly unambiguous shorthand `--telemetry-de` is now ambiguous.
Every result applies to its tested revision only. Recheck all gates on
the public candidate before proposing integration.

Commands are recorded without credentials or unrelated environment data. State-changing commands are logged before their consequential sub-action when practicable.

| Timestamp | Working directory | Command or browser action | State-changing? | Result | Notes |
|---|---|---|---|---|---|
| 2026-08-22T23:53:26.5645677-04:00 | supplied PACD package (protected, read-only) | Read required controls and complete package; verify 16 declared hashes/sizes | No | PASS | Original package untouched |
| 2026-08-22T23:53:26.5645677-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Create explicit bounded workspace directories and initialize bootstrap-status/status/private plus ignore rule | Yes | PASS | Target did not previously exist; no overwrite |
| 2026-08-22T23:53:26.5645677-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Copy explicitly identified PACD package to package/bootstrap-package-v1.0 | Yes | PLANNED | Copy only; source remains untouched |
| 2026-08-22T23:53:26.6946072-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Verify copied package file count, byte count, and manifest hash | No | PASS | 18 files; 132233 bytes; manifest SHA-256 matched |
| 2026-08-23T00:00:49.3529527-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Targeted read-only OS/CPU/RAM/disk/tool/PATH/shell-folder queries | No | PASS | No protected-folder content enumeration; sensitive identifiers tokenized |
| 2026-08-23T00:00:49.3529527-04:00 | Chrome connection only | Select existing Chrome binding and name bounded preflight session | No | PASS | No tab, history, cookie, profile, extension, or account inspection |
| 2026-08-23T00:00:49.3529527-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Query existing GitHub CLI command/paths/exact installed package | No | MISSING | No authentication or repository query attempted |
| 2026-08-23T00:00:49.3529527-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Download and verify official GitHub CLI 2.98.0 and initially indexed uv 0.12.1 archives; extract into new versioned var/cache/tools directories | Yes | PLANNED | uv version was corrected to official stable 0.12.5 before download; no persistent PATH change |
| 2026-08-23T00:01:37.7847911-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Query official GitHub release APIs for latest stable tags and exact Windows archive/checksum assets | No | PASS | gh v2.98.0; uv 0.12.5; both non-prerelease |
| 2026-08-23T00:05:32.1675239-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Download versioned official GitHub CLI 2.98.0 and uv 0.12.5 archives/checksums; verify SHA-256; extract to new versioned cache paths | Yes | PARTIAL | Checksums PASS; gh signature Valid; uv NotSigned and not executed |
| 2026-08-23T00:05:32.1675239-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | gh attestation verify for downloaded archives using isolated task-local config | No | BLOCKED | Authentication required; no login attempted |
| 2026-08-23T00:05:32.1675239-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | Anonymous official attestation API fetch for uv digest and offline verification attempt | Yes | BLOCKED | API returned 401; retained empty bundle evidence; uv not executed |
| 2026-08-23T00:05:32.1675239-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | gh auth status --hostname github.com --active | No | BLOCKED | No GitHub host authenticated; no credential created |
| 2026-08-23T00:05:32.1675239-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | gh auth login --help | No | PASS | Read-only evidence for exact escalation action and storage/scopes risk |
| 2026-08-23T00:08:06.8274608-04:00 | %USERPROFILE%\PACD-Workspaces\PACD-Simulation | gh auth login --hostname github.com --git-protocol https --web --skip-ssh-key | Yes | AUTHORIZED / PLANNED | Official OAuth device grant; stop if plaintext fallback or unexpected scope/state appears |
| 2026-08-23T00:11:11.7241065-04:00 | GitHub official device page / %WORKSPACE_ROOT% | Approved gh auth login web-device flow; declined Git credential helper prompt; verify active account and keyring storage without token display | Yes | PASS | Expected account; keyring; scopes repo, read:org, gist; no plaintext field |
| 2026-08-23T00:11:11.7241065-04:00 | %WORKSPACE_ROOT% | gh attestation verify <uv archive> --repo astral-sh/uv --format json | No | PASS | One SLSA provenance attestation verified; private evidence retained |
| 2026-08-23T00:11:11.7241065-04:00 | %WORKSPACE_ROOT% | Execute verified workspace-local uv 0.12.5 for version/help only | No | PLANNED | First execution occurs after E-001 resolution record |
| 2026-08-23T00:12:24.1957399-04:00 | %WORKSPACE_ROOT% | Targeted gh api search/repositories query and exact gh repo view <account>/pacd-simulation | No | PASS — zero matches | No unrelated repositories enumerated |
| 2026-08-23T00:12:24.1957399-04:00 | %WORKSPACE_ROOT% | gh repo create pacd-simulation --private --add-readme | Yes | PLANNED | Exact authorized name; private; minimal README only; no license |
| 2026-08-23T00:13:11.0801987-04:00 | %WORKSPACE_ROOT% | gh repo create <account>/pacd-simulation --private --add-readme and read-only verification | Yes | PASS | Default main; exact authorized identity; no license |
| 2026-08-23T00:13:11.0801987-04:00 | %WORKSPACE_ROOT% | Targeted repository metadata/tree/branches/commits/workflows/README inspection | No | PASS | No executable/dependency/workflow/prior-result content |
| 2026-08-23T00:13:11.0801987-04:00 | %WORKSPACE_ROOT% | Clone private repo into repo/pacd-simulation using process-only gh auth git-credential; create codex/environment-bootstrap-v1 from main | Yes | PLANNED | No global Git config, default-branch commit, or push |
| 2026-08-23T00:15:30.2657082-04:00 | %WORKSPACE_ROOT% | Download exact CPython 3.13.15 managed archive; verify SHA-256 and attestation; run uv python install with --no-bin --no-registry and workspace cache | Yes | PLANNED | Target directory absent; no upgrade/reinstall/force/default/PATH/registry action |
| 2026-08-23T00:16:42.9917534-04:00 | %WORKSPACE_ROOT% | Clone private repo with process-only credential helper; switch from main to codex/environment-bootstrap-v1 | Yes | PASS | No persistent credential helper; clean new branch |
| 2026-08-23T00:16:42.9917534-04:00 | %WORKSPACE_ROOT% | Download/verify exact managed-Python archive and attestation; uv python install 3.13.15 with no bin/registry and workspace cache | Yes | PASS | Existing Python untouched; target was absent; interpreter not yet launched |
| 2026-08-23T00:16:42.9917534-04:00 | %WORKSPACE_ROOT% | Launch exact managed Python executable for version/platform verification only | No | PLANNED | First execution occurs after provenance/install record |
| 2026-08-23T00:18:04.1639488-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Create governed repository skeleton, project metadata, configurations, documentation copies, typed module placeholders, and status/private ignore boundary on working branch | Yes | PLANNED | No existing repository file except minimal README; changes only on non-default branch |
| 2026-08-23T00:23:31.6670537-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Record runtime/development dependency plan; uv lock with explicit official PyPI default, stable-only resolution, verified Python 3.13.15, and workspace cache | Yes | PASS | 73 packages resolved; uv.lock contains only PyPI registry and local editable sources |
| 2026-08-23T00:28:56.7124118-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | uv sync --frozen into new .venv | Yes | CORRECTED / PASS | First option combination was rejected before work; next attempt exposed package/module inference mismatch; explicit uv_build module-name mapping added; frozen lock check and sync then passed |
| 2026-08-23T00:28:56.7124118-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Import pinned scientific/runtime stack and generate exact installed dependency/license metadata inventory | No | PASS | Python 3.13.15 AMD64; 73 packages; status/DEPENDENCY_INVENTORY.json |
| 2026-08-23T00:31:00-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | pip-audit --local --skip-editable against PyPI vulnerability service; retain JSON | No | PASS | 72 third-party packages audited; no known vulnerabilities; local editable source correctly excluded |
| 2026-08-23T01:34:39-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | `ruff format --check`; `ruff check`; strict `mypy src tests`; `pytest` with branch coverage; Bandit; detect-secrets | No | PASS | 108 tests; 74% aggregate branch-aware coverage; no lint/type/security/secret findings |
| 2026-08-23T01:34:39-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Read-only safety audits plus focused regression execution after bounded hardening patches | Yes | PASS | All corrected defects retested; final independent audit clean |
| 2026-08-23T01:38:28-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Check reconstruction target absent; `uv lock --check --offline`; `uv sync --frozen --offline` into new `var/tmp/reconstruction-venv-final` | Yes | PASS | 73 exact packages installed without deleting or altering the primary environment |
| 2026-08-23T01:40:30-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Import `pacd_sim` and execute 108 tests through reconstructed CPython 3.13.15 environment | No | PASS | Version 0.1.0; 108 passed in 11.41 seconds |
| 2026-08-23T01:41:35-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | `git commit` implementation on `codex/environment-bootstrap-v1` with per-command noreply identity | Yes | PASS | Commit 39cc2bcb04e36dee9133e66e71bd03ef33596e83; main not modified |
| 2026-08-23T01:42:10-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | `pacd-sim doctor --workspace-root %WORKSPACE_ROOT%` from clean implementation commit | No | PASS | Exit 0; 12 of 12 checks passed; exact Python, lock, branch, clean tree, and reportable denial verified |
| 2026-08-23T01:42:20-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | `pacd-sim diagnostic ... --reportable`; compare `var/runs` before/after | No | PASS — EXPECTED DENIAL | Exit 3; absent approval rejected before output creation; run directory unchanged |
| 2026-08-23T01:42:39-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Run bounded diagnostic with seed 424242 | Yes | PASS | NON_REPORTABLE_DIAGNOSTIC; 2.164 seconds |
| 2026-08-23T01:42:42-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Replay bounded diagnostic with seed 424242 | Yes | PASS | NON_REPORTABLE_DIAGNOSTIC; 2.257 seconds; normalized hashes matched first run |
| 2026-08-23T01:42:44-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Run bounded diagnostic with seed 424243 | Yes | PASS | NON_REPORTABLE_DIAGNOSTIC; 2.295 seconds; normalized hashes differed as required |
| 2026-08-23T01:45:30-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | `pacd-sim verify` independently against each of three run directories | No | PASS | Three exit-0 validations; manifests/checksums/event and execution invariants valid |
| 2026-08-23T01:48:38-04:00 | %WORKSPACE_ROOT% | Reconcile status logs, source hashes, resource totals, validation evidence, and final report | Yes | IN PROGRESS | Sanitized evidence only; no private host inventory or token data selected for commit |
| 2026-08-23T02:08:48-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Independently review staged evidence; correct exact replay hash, offline-cache path/accounting, historical uv-plan wording, component disposition, and final-report command coverage; rerun Ruff format/lint | Yes | PASS | Current 100-file candidate set formatted; lint clean; no source/runtime behavior changed |
| 2026-08-23T02:14:55-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Re-run staged candidate JSON/UTF-8/control, exact-path, sensitive-literal, no-network secret, Ruff format/lint, and cached-diff checks | No | PASS | Two reviewed canonical fixed-string false positives; zero final secret candidates; no malformed or unstaged file |
| 2026-08-23T02:25:22-04:00 to 2026-08-23T02:27:00-04:00 | Private GitHub repository | Revalidate authenticated-owner match, repository visibility/archive/default-branch state, and feature-branch absence | No | PASS | Performed after evidence commit and before push; private; unarchived; default `main`; feature branch absent |
| 2026-08-23T02:25:22-04:00 to 2026-08-23T02:27:00-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation | Push `codex/environment-bootstrap-v1` to origin with process-only GitHub CLI credential helper | Yes | PASS | Performed after commit and before PR creation; new branch only; no force, history rewrite, default-branch change, or persistent helper |
| 2026-08-23T02:27:00-04:00 | Private GitHub repository | Create PR #1 titled `Bootstrap bounded local PACD simulation environment` from feature branch to `main` | Yes | PASS | GitHub creation timestamp; required body sections verified; no merge, workflow, release, visibility, license, or repository-setting change |
| 2026-08-23T02:27:43-04:00 | Private GitHub repository | Verify repository and PR delivery state | No | PASS | Repository `PRIVATE`; PR #1 `OPEN`, non-draft, unmerged; correct base/head; head matched local; workflow count zero |
| 2026-08-23T02:37:12-04:00 | %WORKSPACE_ROOT%\repo\pacd-simulation and supplied package | Re-run final post-delivery acceptance mapping, package hashes, JSON/UTF-8/control, sensitive-literal, secret, Ruff, workflow, cached-diff, and final component-disposition checks | No | PASS | 41 of 41 numbered gates PASS; original/copy 16-payload manifests match; only reviewed fixed-string/hash false positives; no workflow |

## 2026-11-21 · Increment 1

The workspace's `review/phase2-i1-20261121` directory retains individual command arguments, working directory, start/end times, exit codes and output hashes for the builder gates. The local reviewer packet contains a sanitized command log. Baseline discovery used `git status --short --branch`, `git ls-remote --heads --tags origin` and private `gh pr list --state all`. The offline lock check, frozen sync and baseline doctor returned 0. The fresh `pip-audit --local --skip-editable` returned 1. A new seed-424242 run from the accepted commit verified with matching retained raw and summary semantic hashes. The candidate guide provides commands for new run identities.


## November 30 mission, sensing and verification campaign

The private workspace packet `review/mission-campaign-20261130` holds the original and replacement command identities, separated streams and exit status where retained, frozen gate logs, source and deployment readback, both independent reviews, and the restore record. Its `DELIVERY.md` is the continuation handoff. Original failure records with incomplete streams are labeled there. Local and hosted failures at intermediate revisions remain attributable to those revisions. The passive-grid cohort changed only with the additional static half-delivery fixture.

## December 1, 2026 · GitHub integration closeout

Actions used the connected GitHub API; no Windows shell or local workspace was
accessed. No credentials are included in this record.

| Operation | Target | Observed result |
| --- | --- | --- |
| Read PR state, branch state, review/workflow evidence and governed instructions | PRs #43, #45, #46 and main | #45 and #46 mergeable; #43 conflicting draft; main initially `ed1bea6a`. |
| Merge with method `merge` and expected head `e335acbdce254cff8450c3aab2018f9fc69bb144` | PR #46 | Merged as `547509ef3930c56dd0873c4f1c0347987856f34f`. |
| Mark ready and merge with method `merge` and expected head `0f3997c4408c100d00dc6de90ea6a595bdb2fa2b` | PR #45 | Merged as `034eec57350616bfe56d68bed89bd64f63c3c363`. |
| Read Git commit/tree metadata | Reviewed head and engineering merge | Both trees equal `3dea829c8f34f64232dcf767709cb1cf547c4e08`; reviewed head retained as merge parent. |
| Read hosted job conclusions | Actions run 46581423802 | Both named validation jobs succeeded on the engineering merge. |
| Parse authoritative CSV without changing it | `status/REMAINING_SCOPE_RECONCILIATION.csv` | 32 accepted, 307 outstanding, 339 scoped requirements; 558 total source rows. |
| Prepare closeout documentation on a separate branch and PR | README, handoff, integration status and logs | Documentation only; no new implementation campaign or formal closure. |

The closeout documentation PR and its checks provide the resulting documentation
revision. No historical branch or private evidence was deleted.
