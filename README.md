# PACD Simulation

## Owner decisions and engineering progress

| Start here | What to check |
| --- | --- |
| **[Owner actions](status/OWNER_ACTIONS.md)** | Decisions needing judgment and the effect of each option |
| **[Acceptance queue](status/ACCEPTANCE_QUEUE.md)** · [CSV](status/ACCEPTANCE_QUEUE.csv) | Original criteria, formal status, pending integration and verified recommendations |
| [Requirements progress](status/REQUIREMENTS_PROGRESS.md) | Engineering coverage across 147 implementation and 192 acceptance/control requirements |
| [Campaign index](status/CAMPAIGN_INDEX.md) | Reviewed revisions, capabilities, validation and limitations |
| [Integration status](status/INTEGRATION_STATUS.md) · [Control assurance](status/CONTROL_ASSURANCE.md) · [Branch lifecycle](docs/governance/integration/BRANCHES.md) | Open pull requests, technical checks and operational safeguards |

Use the [owner workflow](docs/OWNER_WORKFLOW.md) to verify and refresh the records.
The standing authorization permits sanitized continuous delivery. Autonomous
merging requires demonstrated safeguards. All simulator work remains synthetic,
CPU-only and `NON_REPORTABLE_DIAGNOSTIC`.

## License

Copyright 2026 Michael Thiessmeier. The simulator software and associated technical
documentation identified in [LICENSING.md](LICENSING.md) are licensed under the
[Apache License 2.0](LICENSE). [NOTICE](NOTICE) records attribution and
[CITATION.cff](CITATION.cff) supplies software citation metadata. Separate research,
book, commercial-architecture and internal workflow materials retain their
separate status as described in the licensing scope.


## Matched passive telemetry and recovery

Read the [comparison work order](docs/work_orders/PASSIVE_DELAY.md), the
[registry procedure](docs/CAMPAIGN_REGISTRY.md) and the
[handoff](status/SESSION_HANDOFF.md). The reviewed #49 integration base
`0364cb5a` had 46 accepted and 293 outstanding requirements. An earlier
passive branch began on the 32/307 ledger. #49 is now integrated. Read the
[current integration view](status/INTEGRATION_STATUS.md) for the current main.
Keep the #48 decisions counted once, R-MD-109 partial and R-MD-084 under its
owner-approved interpretation pending full acceptance. Historical checkpoints
retain their original dates and counts.

## Historical mission and process checkpoint

The repository is public. This checkpoint records the December 1 integration
and the subsequent owner disposition. Check the current handoff before work.

- [PR #45](https://github.com/mthiessmeier/pacd-simulation/pull/45) integrated reviewed candidate
  `0f3997c4408c100d00dc6de90ea6a595bdb2fa2b` at
  `034eec57350616bfe56d68bed89bd64f63c3c363`. The integration's file tree is
  identical to the reviewed candidate.
- [PR #46](https://github.com/mthiessmeier/pacd-simulation/pull/46) integrated the hosted validation workflow.
  Both jobs passed on the integrated simulator revision:
  [PACD validation](https://github.com/mthiessmeier/pacd-simulation/actions/runs/46581423802).
- The [reconciliation ledger](status/REMAINING_SCOPE_RECONCILIATION.csv) records
  **46 owner acceptances and 293 outstanding** implementation and acceptance/control
  requirements on this revision. This includes the 32 on the December 1 main
  checkpoint and [14 subsequent owner decisions](status/DECISIONS.md#december-1-owner-acceptance-of-14-requirements).
  [PR #48](https://github.com/mthiessmeier/pacd-simulation/pull/48) carries those
  14 decisions. R-MD-109 stays partial. R-MD-084 remains a separate decision.
- The delivered engineering covers versioned diagnostic definitions, verified
  synthetic mission availability and recovery, calibration and sensing evidence,
  process observations, and approval-queue distributions.
- The delivery reports 1,260 full-regression passes, one Windows privilege skip,
  and verification of its 93/93 prespecified fixture pairs. The original failed
  limitations invocation and its separate 91/92 cohort remain in the record;
  passing later cohorts do not replace that failure.
- Classification remains `NON_REPORTABLE_DIAGNOSTIC`. Hosted validation is active;
  branch-protection rules and isolation of owner credentials remain pending
  owner-controlled activation.

Use [the current handoff](status/SESSION_HANDOFF.md) for the pause state,
pending integration work, private evidence references, and resumption procedure.
The walkthrough below reproduces a historical accepted Phase 2 revision; it is
not the current engineering checkpoint.

## Historical Phase 2 walkthrough

**Reproduce the final Phase 2 work sample at accepted main [`d5a2969`](https://github.com/mthiessmeier/pacd-simulation/commit/d5a29699e14409bfd54d30c51117c81077639ee6).**
Run the [checkout](#reconstruct-inside-the-bounded-workspace) and [diagnostic](#run-the-diagnostic)
blocks in order in the same PowerShell session. The walkthrough registers two attempts and
runs the planner on repeated sensor readings in one. Expect one verified completion and one
incomplete attempt. The completed episode has one escalated candidate and zero simulated
executions. The final commands replay the register and regenerate the episode summary.

This public repository contains a bounded, local-first, CPU-only PACD simulation environment.
Its current outputs are environment diagnostics only. They do not establish PACD effectiveness,
safety, generalization, operational readiness, or publication readiness.

Every bootstrap run is labeled `NON_REPORTABLE_DIAGNOSTIC`. Reportable mode fails closed unless
an author-approved freeze record matches the exact commit and governed hashes. This bootstrap
does not create that approval record.

## Local execution identity assurance

Bootstrap verification separates retained-content validity from cooperative local execution
identity assurance and from reportability. Its structured result includes these fixed-scope
fields:

```json
{
  "identity_assurance_scope": "LOCAL_COOPERATIVE_CONTENT_PATH_AND_RUN_BINDING",
  "historical_control_file_inode_continuity_assured": false,
  "reportable": false
}
```

`execution_identity_assured=true` means that, at verification time, the retained run and its
configuration and hash bindings match local control records in the exact validated control-store
paths. It is a cooperative local content, path, run, and configuration binding. It is not proof
that a receipt or ownership-marker file has retained the same inode throughout its history. A
byte-identical, singly linked control-file replacement at the same correctly validated lexical path
does not by itself defeat this local binding. Changed bytes or bindings, a changed path, a hard
link, a reparse point, a changed run-directory identity, or a receipt/run/configuration/seed/hash
mismatch must fail assurance.

This bootstrap does not claim author identity or signing, trustworthy external time,
write-once-read-many (WORM) storage, malicious-same-user resistance, cryptographic execution
attestation, or reportable status. See
[Local execution identity assurance](docs/EXECUTION_IDENTITY_ASSURANCE.md) for the complete
contract and interpretation rules.

## Reconstruct inside the bounded workspace

Use Git, public-repository read access and the project's verified
uv 0.12.5, CPython 3.13.15 and frozen package cache. The following PowerShell
block creates a fresh checkout on a named local branch so the doctor can
record the branch and commit.
Begin outside protected Desktop, Documents, Downloads, and redirected equivalents:

```powershell
$WorkspaceRoot = Join-Path $env:USERPROFILE 'PACD-Workspaces\PACD-Simulation'
$Revision = 'd5a29699e14409bfd54d30c51117c81077639ee6'
$RepoParent = Join-Path $WorkspaceRoot 'repo'
$RepoRoot = Join-Path $RepoParent ('evaluator-phase2-' + [guid]::NewGuid().ToString('N').Substring(0,10))
$uv = Join-Path $WorkspaceRoot 'var\cache\tools\uv\0.12.5\uv.exe'
$UvCache = Join-Path $WorkspaceRoot 'var\cache\uv-project'
$PreCommitCache = Join-Path $WorkspaceRoot 'var\cache\pre-commit'
$TaskTemp = Join-Path $WorkspaceRoot ('var\tmp\evaluator-' + [guid]::NewGuid().ToString('N'))
$MatplotlibCache = Join-Path $WorkspaceRoot 'var\cache\matplotlib'

foreach ($DirectoryToCreate in @($RepoParent, $UvCache, $PreCommitCache, $TaskTemp, $MatplotlibCache)) {
    if (-not (Test-Path -LiteralPath $DirectoryToCreate)) {
        New-Item -ItemType Directory -Path $DirectoryToCreate | Out-Null
    }
}

$env:UV_CACHE_DIR = $UvCache
$env:UV_PYTHON_DOWNLOADS = 'never'
$env:PATH = (Split-Path -Parent $uv) + ';' + $env:PATH
$env:PRE_COMMIT_HOME = $PreCommitCache
$env:TEMP = $TaskTemp
$env:TMP = $TaskTemp
$env:MPLCONFIGDIR = $MatplotlibCache

if (Test-Path -LiteralPath $RepoRoot) { throw 'Choose an unused checkout path' }
git clone --no-checkout https://github.com/mthiessmeier/pacd-simulation.git $RepoRoot
if ($LASTEXITCODE) { throw 'Repository clone failed' }
Set-Location -LiteralPath $RepoRoot
git switch --create reproduce-phase2 $Revision
if ($LASTEXITCODE -or (git rev-parse HEAD) -ne $Revision) { throw 'Reproduction checkout failed' }
& $uv sync --frozen --offline --python 3.13.15
if ($LASTEXITCODE) { throw 'Frozen environment setup failed' }
& $uv run --frozen --no-sync pacd-sim doctor --workspace-root $WorkspaceRoot
if ($LASTEXITCODE) { throw 'Environment verification failed' }
```

This revision contains all six accepted diagnostic increments. The acceptance record
documents the gates and independent replay on this merge. [Phase 2 acceptance](https://github.com/mthiessmeier/pacd-simulation/pull/8#issuecomment-7068565861)
· [Detailed demonstration at the accepted revision](https://github.com/mthiessmeier/pacd-simulation/blob/d5a29699e14409bfd54d30c51117c81077639ee6/docs/application_demo/README.md)

## Check the lock without network access

The project-level uv policy disallows prerelease packages. This read-only check is self-contained:
it compares `pyproject.toml` with the existing `uv.lock` while network access is disabled and does
not update either file.

```powershell
uv lock --check --offline --no-cache --prerelease disallow
```

## Validate

Keep process caches and test temporary files under the same bounded workspace:

```powershell
uv lock --check --offline --no-cache --prerelease disallow
uv sync --frozen
uv run --frozen --no-sync ruff format --check . --no-cache
uv run --frozen --no-sync ruff check . --no-cache
uv run --frozen --no-sync mypy src tests --no-incremental --cache-dir "$WorkspaceRoot\var\cache\mypy"
uv run --frozen --no-sync pytest -p no:cacheprovider --basetemp "$TaskTemp\pytest" -q
uv run --frozen --no-sync pytest -p no:cacheprovider --basetemp "$TaskTemp\pytest-coverage" --cov=pacd_sim --cov-report=term-missing --cov-report=html
uv run --frozen --no-sync bandit -c pyproject.toml -r src
uv run --frozen --no-sync detect-secrets scan --all-files
uv run --frozen --no-sync pip-audit --local --skip-editable
```

## Run the diagnostic

From the pinned checkout, declare the attempt IDs and their seeds before running
the first slot. The second slot stays open so its contribution to the completion
denominator is visible. Verify the first episode, replay the planner and read both reports.
The diagnostic writes to the authorized workspace's `var/runs` directory.

```powershell
$RunRoot = Join-Path $WorkspaceRoot 'var\runs'
$Invocation = [guid]::NewGuid().ToString('N')
$RegisterPath = Join-Path $TaskTemp 'attempt-register.json'
$Register = @{
    format = 'pacd-attempt-register-v1'
    attempts = @(
        @{attempt_id='repeated-reading'; invocation_id=$Invocation; seed=424242}
        @{attempt_id='reserved-control'; invocation_id=[guid]::NewGuid().ToString('N'); seed=424242}
    )
}
[IO.File]::WriteAllText($RegisterPath, ($Register | ConvertTo-Json -Depth 4), [Text.UTF8Encoding]::new($false))
$Before = & $uv run --frozen --no-sync pacd-sim metrics --register $RegisterPath --workspace-root $WorkspaceRoot | ConvertFrom-Json
if ($LASTEXITCODE -or $Before.status_counts.INCOMPLETE -ne 2) { throw 'Register preflight failed' }
$RegisterPin = $Before.register_sha256
$Diagnostic = & $uv run --frozen --no-sync pacd-sim diagnostic --workspace-root $WorkspaceRoot --output-root $RunRoot --scenario configs/scenarios/diagnostic_repeated_readings.yaml --baseline configs/defenders/pacd_corroborated_review.yaml --seed 424242 --invocation-id $Invocation | ConvertFrom-Json
if ($LASTEXITCODE) { throw 'Diagnostic failed' }
$Verified = & $uv run --frozen --no-sync pacd-sim verify $Diagnostic.run_dir --workspace-root $WorkspaceRoot --show-event-sequence | ConvertFrom-Json
if ($LASTEXITCODE -or !$Verified.execution_identity_assured) { throw 'Run verification failed' }
$Manifest = Get-Content -Raw -LiteralPath (Join-Path $Diagnostic.run_dir 'manifest.json') | ConvertFrom-Json
if ($Manifest.code_commit -ne $Revision -or $Manifest.dirty_state -ne $false) { throw 'Run manifest does not match the clean accepted checkout' }
$Trace = & $uv run --frozen --no-sync pacd-sim defender-trace $Diagnostic.run_dir --workspace-root $WorkspaceRoot | ConvertFrom-Json
if ($LASTEXITCODE) { throw 'Planner replay failed' }
$Trace.defender_trace.decisions | Select-Object outcome, previous_elevated_tick
$Report = & $uv run --frozen --no-sync pacd-sim metrics $Diagnostic.run_dir --workspace-root $WorkspaceRoot | ConvertFrom-Json
if ($LASTEXITCODE -or !$Report.valid) { throw 'Metric verification failed' }
$Report.metrics | ConvertTo-Json -Depth 4
$SetReport = & $uv run --frozen --no-sync pacd-sim metrics --register $RegisterPath --register-sha256 $RegisterPin --workspace-root $WorkspaceRoot | ConvertFrom-Json
if ($LASTEXITCODE -or $SetReport.status_counts.COMPLETED -ne 1 -or $SetReport.status_counts.INCOMPLETE -ne 1) { throw 'Registered attempt accounting failed' }
$SetReport.attempts | Select-Object attempt_id, status, reason
$SetReport.completion_fraction
$SetReport.observed_escalation_fraction

$Replay = & $uv run --frozen --no-sync pacd-sim metrics --register $RegisterPath --register-sha256 $RegisterPin --workspace-root $WorkspaceRoot | ConvertFrom-Json
if ($LASTEXITCODE -or $Replay.report_sha256 -ne $SetReport.report_sha256) { throw 'Registered report changed on replay' }
& $uv run --frozen --no-sync python docs/application_demo/regenerate.py $Diagnostic.run_dir
if ($LASTEXITCODE) { throw 'Episode summary regeneration failed' }
```

The completion fraction is 1/2. The escalation fraction is 1/1 and counts
only candidate actions from verified completions. Re-reading the same register
with its pin reproduces `report_sha256` while the retained evidence is unchanged.
Regeneration reads the verified raw events, writes fresh CSV and Parquet summaries under
`var/tmp`, and checks both file hashes against the retained artifacts.
The [set report definition](docs/application_demo/README.md#account-for-a-registered-set-of-attempts)
also covers failed, timed-out and invalid episodes.

Reportable mode is intentionally denied during bootstrap and must not create a run directory:

```powershell
uv run --frozen --no-sync pacd-sim diagnostic --workspace-root $WorkspaceRoot --output-root $RunRoot --scenario configs/scenarios/diagnostic_identity_smoke.yaml --reportable
```

Architecture, evidence boundaries, retained status records, and exact validation outcomes are
documented under `docs/` and `status/`.
