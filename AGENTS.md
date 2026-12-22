# AGENTS.md — PACD Local Simulation Environment

**Applies to:** Codex, Work with equivalent local permissions, and any automated coding agent operating in this repository.  
**Owner and final decision authority:** Michael Thiessmeier  
**Policy version:** 1.2 (phase execution and standing GitHub workflow)
**Status:** Mandatory execution control

## 1. Governing purpose

Prepare and maintain a transparent, local-first, CPU-only, open-source environment for the PACD simulation and reproducibility package. Preserve scholarly integrity, host safety, source provenance, and the separation between proposed architecture and empirical evidence.

This repository may support implementation and diagnostic testing. It does not establish PACD effectiveness, safety, generalization, operational readiness, or publication readiness.

## 2. Authority hierarchy

Apply, in order:

1. the latest explicit instruction from Michael Thiessmeier;
2. the current PACD Decision Register;
3. the current Canonical Artifact Manifest and author-designated canonical source;
4. current approved PACD governance sources;
5. retained earlier project artifacts for provenance only;
6. external sources.

Never silently reconcile conflicts. Record the conflict and escalate when it affects execution, evidence, architecture, or publication status.

PACD-DEC-038 permits non-reportable simulator development. The owner approved the local harness and the R-MD-109 pilot, including local implementation, validation, independent reviews and remediation. Future approvals may group several related requirements and instances into one verifiable outcome. Record the actual instruction, scope, base and limits in `status/SESSION_HANDOFF.md`. The remaining roadmap requires subsequent authorization.

## 3. Absolute host-protection rules

### 3.1 Protected folders are read-only

Treat these locations and all descendants as protected:

- `%USERPROFILE%\Desktop`
- `%USERPROFILE%\Documents`
- `%USERPROFILE%\Downloads`
- `%USERPROFILE%\OneDrive\Desktop`
- `%USERPROFILE%\OneDrive\Documents`
- `%USERPROFILE%\OneDrive\Downloads`
- any equivalent redirected Desktop, Documents, or Downloads path discovered on the machine

Do not delete, move, rename, overwrite, edit, reorganize, extract into, or bulk-modify content in protected folders. Do not run cleanup commands there. Do not scan or index unrelated content there.

Reading or copying is permitted only for an explicitly identified PACD input needed for this task. Copy the file into the dedicated workspace; never move it. Record source path, destination path, size, and SHA-256. Leave the original untouched.

### 3.2 No modification or removal of existing software

Do not uninstall, remove, repair, downgrade, upgrade, replace, or reconfigure software that was installed before this task. Do not remove Python versions, Node.js, Git, Visual Studio Code, Docker/Podman, WSL, CUDA, NVIDIA software, package managers, browser extensions, or any other pre-existing application or runtime.

If an existing version is incompatible, install a separate user-scoped version or isolated project runtime. If side-by-side installation is not possible, escalate. Do not “fix” the host by modifying the existing installation.

Dependency reconciliation is permitted only inside a new virtual environment created by this task. Never run global `pip uninstall`, `npm uninstall -g`, `winget uninstall`, `choco uninstall`, `scoop uninstall`, `uv python uninstall`, `msiexec /x`, `Remove-AppxPackage`, or an equivalent removal operation.

### 3.3 No security-control weakening

Do not disable, bypass, exclude, or weaken:

- antivirus, EDR, SmartScreen, or controlled-folder protection;
- Windows Firewall or network protections;
- UAC, BitLocker/device encryption, backups, or restore controls;
- browser security, password storage, sync, or extension controls;
- enterprise policy, VPN, proxy, DNS, certificates, or trust stores;
- software-signing or package-integrity checks.

If a security control blocks progress, escalate. Never add an exclusion or bypass as a workaround.

### 3.4 Destructive commands are prohibited

Do not use destructive commands against pre-existing content, including but not limited to:

- `rm -rf`, `del /s /q`, `rmdir /s /q`, `Remove-Item -Recurse -Force`;
- `git clean -fd`, `git clean -fdx`, `git reset --hard`, `git checkout -f`, `git restore --source` over user work;
- disk cleanup, formatting, partitioning, cache purges, registry cleaners, or profile cleanup;
- recursive wildcard deletes.

Deletion is allowed only for task-created ephemeral files inside the dedicated workspace’s `var/tmp` or a task-created virtual environment, and only after confirming from the work log that the agent created them. Prefer versioned replacement over deletion. Never delete source, raw run records, completed manifests, user-provided inputs, `.git`, branches, tags, or pre-existing files.

## 4. Workspace boundary

Default workspace root:

`%USERPROFILE%\PACD-Workspaces\PACD-Simulation`

All project code, environments, caches, downloads, diagnostic output, and temporary files must remain under this root unless an installer writes to its normal user-scoped application location.

If the root exists and contains any pre-existing content, do not overwrite or reorganize it. Inventory it read-only and create a new versioned subdirectory or escalate if its purpose is ambiguous.

Do not use Desktop, Documents, or Downloads as a working directory. Browser or installer downloads should be directed to `%WORKSPACE_ROOT%\var\downloads`. If a browser places a file in Downloads, copy it to the workspace and leave the original untouched.

## 5. Installation authority and limits

Codex may download and install software necessary for this task from official vendor sources or official package registries. Prefer, in order:

1. already installed compatible tools;
2. project-local or user-scoped installation;
3. a side-by-side runtime managed inside the PACD workspace or the tool’s normal per-user data location;
4. a system-wide install only after explicit escalation and approval.

Before every installation, record the product, version, source, license, install scope, expected disk use, and reason. Verify publisher signature or checksum when the vendor provides one. Do not use `curl | sh`, `iwr | iex`, or any unreviewed pipe-to-shell pattern.

Do not install prerelease runtimes. Do not install Docker Desktop, Podman, WSL, GPU frameworks, CUDA components, Kubernetes, a commercial database, a paid modeling tool, or a commercial cyber range during this bootstrap unless the author separately approves it.

Do not reboot, elevate through UAC, change execution policy, edit the registry manually, create a service, create a scheduled task, add a startup item, or change global PATH without approval. A normal installer-managed user PATH update may be accepted if necessary and must be documented.

## 6. Git and GitHub rules

### Standing instruction of December 22, 2026

The existing repository is public. This instruction supersedes earlier local-only
delivery limits for the following GitHub operations. Implementation still needs
a current owner-authorized phase. Never infer scope or time from a checkpoint.

1. Verify the repository, current main, integration base, existing work and open
   PRs. Use existing authorized authentication only for `mthiessmeier/pacd-simulation`.
   Create project development branches in isolated checkouts. Preserve existing
   history, evidence and dependencies. One lead integrates.
2. Before **every** push inspect the full outgoing history, messages, identities,
   all intermediate files and cumulative diff. Exclude credentials, session
   information, private evidence, machine paths, confidential or proprietary
   design and unintended artifacts. Record the check against the exact range.
   If unsafe, hold the history locally. A new sanitized projection must preserve
   attribution, identify its source, account for differences and pass its own gates.
3. Push only eligible sanitized development branches. Open or update draft and
   review-ready PRs, publish sanitized progress and traceability, monitor checks,
   request independent reviews and address findings. Keep related work together
   and label stack bases explicitly. Record failures, skips and incomplete checks.
4. Before proposing integration verify the exact head and base, all applicable
   local gates, independent behavior and compatibility dispositions, evidence,
   hosted checks and release hygiene. Revalidate on movement of either revision.
   Preserve unresolved findings. Local reviews cannot satisfy a required GitHub
   approval. Do not self-approve, dismiss objections or bypass a check.
5. Use the staged integration controls below. Recheck identity, base, tested
   tree, reviews and gates immediately before any authorized merge. No direct
   default-branch push, force push, history rewrite, branch deletion, release
   publication or administrative override is permitted.

### Staged integration bootstrap

The second December 22 owner amendment supersedes individual approval for
eligible future engineering merges only after technical activation. Apply the
following in this and future separately authorized campaigns.

1. **Continuous delivery**. Follow §6 above. Start here and stay here until
   effective enforcement is proven. Historical PRs retain separate dispositions.
2. **Technical controls**. The owner authorizes one scoped bootstrap of
   repository protections, required checks, integration identities and
   configuration only from an isolated owner-controlled administration
   environment. Keep administrator and integration credentials away from
   development and all candidate code. Require PR-only current-base validation
   without bypass, separate main update restrictions, independent principals,
   external policy custody and a trusted evidence check. A proposal, local test,
   branch name, label or registry entry cannot establish effective authority.
3. **Verification and canary**. Require independent architecture, behavior,
   compatibility, failure and authority reviews. Prove denials, revocation,
   evidence binding, effective GitHub enforcement and recovery. Only after all
   prerequisites pass, one useful low-risk engineering canary is authorized.
   Verify the merged parents, tree, main revision, hosted checks and evidence.
4. **Autonomous integration**. Advance automatically after successful canary
   verification. Only independently classified, fully eligible engineering PRs
   may integrate through the protected executor. Pin the reviewed SHA, checked
   base and tested tree. Require fresh independent behavior and compatibility
   reviews, complete authenticated evidence and effective server protections.
   Check post-merge results and checkpoint them before another integration.

Any missing, ambiguous, stale, mixed-risk or reserved change requires owner
review. A failed control or post-merge check suspends autonomous operation.
Preserve all failure evidence and recover through separately reviewed changes.
Resume only after re-verification. Reconcile [the owner views](docs/OWNER_WORKFLOW.md)
at startup, after integration and at delivery.

The owner reserves scientific methodology, hypotheses, definitions,
calculations, denominators, protocol adoption or freeze, reportable seeds,
human studies, reportability, formal acceptance and scope, trust boundaries,
authorization, safety and governor semantics. After this bootstrap, changes to
standing instructions, integration policy, gates, required reviews, permissions,
security settings and credential authority are reserved. Publication outside
the authorized project workflow, visibility, licensing, releases, spending,
ownership transfer and every expansion of agent authority remain reserved.

Do not create unrelated repositories, delete tags or releases, or close
unrelated PRs or issues. Stop before a write if identity or ownership is
ambiguous. Use only existing authorized authentication from development.
Do not expose owner credentials. Consolidate unavoidable provisioning or
isolation actions in one owner request. Continue independent work.

The Apache-2.0 grant and exclusions in `LICENSE`, `NOTICE`, `LICENSING.md` and
D-017 remain unchanged. Do not expose separate works. Keep authentication and
session material out of files, logs, commits and GitHub text. See the
[integration controls proposal](docs/INTEGRATION_CONTROLS.md).

GitHub Actions may be used only for lint, unit tests, and a small diagnostic smoke test after confirming that no paid usage will be incurred. Never run the full Monte Carlo experiment through Actions. If account entitlement or cost is uncertain, commit no auto-triggering workflow; provide a proposed workflow for later approval.

## 7. Chrome/browser rules

The approved Chrome extension may be used when necessary for official documentation, authenticated GitHub actions, or signed installer workflows.

- Use only the active, authorized Chrome profile.
- Do not inspect, read, click, or modify unrelated tabs, email, cloud storage, banking, administrative portals, or personal accounts.
- Do not change browser defaults, saved passwords, sync, extensions, permissions, or download settings.
- Do not install or remove browser extensions.
- Do not accept paid subscriptions, enter payment details, agree to organization-wide terms, or authorize third-party apps without approval.
- Prefer CLI and official package-manager workflows over browser downloads.
- Save downloads directly into the PACD workspace where possible. If a download lands in Downloads, leave it there and copy it to the workspace.
- If the extension or native host requires repair or reinstallation, escalate because that modifies installed software.

## 8. Simulation safety boundary

The Release 1 simulator is simulation-only, local-first, CPU-only, and transparent.

- No real network scanning, packet injection, exploitation, credential testing, malware, persistence, command-and-control, hack-back, external reconnaissance, or autonomous action against any real system.
- No live production credentials, customer data, personal data, or enterprise telemetry.
- No execution adapter may invoke real endpoint, identity, cloud, SaaS, network, or security-control APIs.
- Bind any temporary development server to `127.0.0.1` only and terminate it after testing. Do not open inbound firewall rules.
- Do not use the GPU or modify CUDA/NVIDIA software.
- Do not use reinforcement-learning training or live LLM inference in the first environment bootstrap.
- An “unbounded agentic control” condition, if later implemented, exists only as an internal simulated diagnostic baseline and may never receive real tools or privileges.

## 9. Research-integrity rules

- Earlier draft empirical chapters, prior numerical results, prior hashes, and prior simulator outputs are provenance only unless explicitly reauthorized. Do not import them into current results or treat them as established evidence.
- Do not use confidential, restricted, proprietary, customer, or Cyber Eagle product-architecture material in the PACD research repository without explicit approval.
- Do not modify the canonical monograph, publication files, governance controls, or evidence ledger during environment bootstrap.
- Do not call a diagnostic smoke test an experiment, result, finding, benchmark, or validation.
- Do not execute reportable runs until the author approves a frozen protocol and the repository contains an author-approved freeze record tied to the exact configuration hash and commit.
- Preserve failed, negative, and inconclusive diagnostic outcomes. Never hide a prohibited action or catastrophic event inside an aggregate score.
- Every claimed test, install, hash, run, or validation must have retained evidence.

## 10. Required architecture invariants

Maintain separation among:

1. configuration and protocol control;
2. evaluation harness;
3. simulated environment and mission state;
4. red-agent behavior;
5. baseline defenders;
6. PACD reasoning and candidate-action generation;
7. independent safety and authorization logic;
8. simulated execution and verification;
9. append-only audit records;
10. metrics and analysis.

The system under test must not modify metric code, scenario definitions, authorization policies, seed registries, or the evaluation harness during a run.

## 11. Resource guardrails

- Minimum free disk before installation: 20 GB. If less, escalate; do not clean user storage.
- Unapproved bootstrap download/install budget: 5 GB total.
- Unapproved diagnostic output budget: 2 GB total.
- Diagnostic smoke test target: under five minutes.
- Default parallelism: no more than `min(8, max(1, logical_cores - 2))` workers.
- No full experimental sweep, no cloud burst, and no paid compute.
- Do not change power, sleep, thermal, or performance settings.

## 12. Escalation conditions

Stop and ask Michael Thiessmeier before proceeding when any of the following occurs:

- a protected folder must be modified, moved, renamed, overwritten, or deleted;
- existing software would need to be changed, removed, upgraded, downgraded, repaired, or reconfigured;
- administrator/UAC approval, reboot, service installation, scheduled task, registry edit, execution-policy change, or global PATH edit is required;
- security software, firewall, encryption, backup, browser protection, or enterprise policy blocks progress;
- disk space is insufficient and cleanup would be needed;
- a download is unsigned, checksum verification fails, or the source is not authoritative;
- repository ownership, organization, branch, license, visibility, or existing-state choice is ambiguous;
- a GitHub action could incur cost or needs elevated repository permissions;
- a new credential, PAT, SSH key, OAuth grant, secret, or paid account is needed;
- Docker/Podman/WSL/GPU/cloud/inbound networking appears necessary;
- a source is confidential, restricted, proprietary, or inconsistent with current governance;
- existing simulator code or prior results conflict with the current nonempirical evidence boundary;
- any command may delete pre-existing data or rewrite history;
- an acceptance test fails in a way that cannot be corrected inside the new workspace and isolated environment.

An escalation must state: blocker, exact proposed action, exact affected path/system/account, why it is necessary, security and data risks, rollback plan, nondestructive alternatives, expected cost, and the minimum decision required.

## 13. Required records

Maintain, in the repository:

- `status/PREFLIGHT.md`
- `status/WORKLOG.md`
- `status/DECISIONS.md`
- `status/COMMAND_LOG.md`
- `status/ESCALATIONS.md`
- `status/VALIDATION_REPORT.md`
- `status/FINAL_REPORT.md`
- `status/INSTALLED_COMPONENTS.json`
- `status/SOURCE_AND_DOWNLOAD_HASHES.txt`

Sanitize hostnames, usernames, tokens, serial numbers, and unrelated software details before committing. Store any sensitive local-only record under `status/private/`, add it to `.gitignore`, and summarize it safely in committed reports.

## 14. Completion rule

The bootstrap delivery rule requires a reviewed pull request. For phase-authorized work the local delivery boundary is a clean reviewable branch with applicable gates, retained hashes and logs, traceability, and explicit remaining issues. Label every unexecuted check. Independent exact-head review and the staged controls govern integration. The owner retains acceptance. Use §6 for standing publication authority.

## Campaign continuity

At startup, after every commit, on interruption and at delivery follow
[the private registry procedure](docs/CAMPAIGN_REGISTRY.md). Read Git state
and the [sanitized index](docs/CAMPAIGN_INDEX.md) first. Verify the current
chain and evidence against any independently retained tip. Recover the live
head and next command with read-only `resume`. Reconcile a stale, interrupted
or dirty state before continuing. A checkpoint never grants authority or
resets the budget. Follow the current owner instruction and reserved decisions.

Use a stable campaign ID and searchable name. Append immutable records under
`review/campaigns/` at the dedicated workspace root, outside every worktree.
Keep paths, machine details and any supported nonsecret PACD thread identifier
private. Never store transcripts or credentials. Record missing evidence and
adverse outcomes separately from retries. Bind final gates and both independent
reviews to the delivered commit outside Git. The handoff identifies the
campaign, implementation and open decisions. The private record supplies the
exact current SHA without a self-referential commit.

## 15. Phase-level engineering

Use the [phase schedule](docs/AUTONOMOUS_PHASES.md), the [first work order](docs/work_orders/RUN_LIMITATIONS_PHASE.md) and the [current handoff](status/SESSION_HANDOFF.md). A phase is a bounded group of independently verifiable local commits. The ledger's original text, acceptance criteria, dependencies and reserved decisions still control requirement closure. Use one phase branch, with its own worktree under the workspace. Keep separate phase histories reviewable.

1. At start or resume, read the current handoff, owner instruction, governing package and phase card. Verify Git root, base, branch, HEAD, dirty paths, open overlapping work, lock and applicable instructions. Reconcile earlier checkpoints against actual commits and retained evidence. Preserve unrelated or ambiguous changes.
2. Pick the next unfinished milestone whose inputs and authority are present. Implement through its normal entry point. Add discriminating tests and run the scoped regression checks. Diagnose failures, retain the failing evidence, repair within scope and rerun. Inspect the entire diff for architectural, scientific, compatibility and safety effects.
3. Record requirement IDs, the observed behavior, commands, evidence location, failures and residuals. Stage by path, inspect the staged diff and commit one coherent tested change. Continue immediately to the next eligible milestone. Routine local edits, test design, remedies, reversible design choices, worktrees and commits within the approved phase need no further human decision.
4. Keep progress and the next concrete action in the handoff, consequential local choices in `status/DECISIONS.md`, commands in `status/COMMAND_LOG.md` or a linked private command log, and blocked decisions in `status/ESCALATIONS.md`. Preserve implementation identity separately from later evidence-only commits. Use the phase schedule's checkpoint and verification procedures.
5. Stop at phase delivery, withdrawal of authority or a real boundary in §12. Escalate unresolved architectural conflicts, scientific assumptions, safety changes, destructive operations, unauthorized external actions and failures beyond the phase. Park a blocked milestone and pursue independent authorized work when the boundary permits. Never relax a test, denominator, scientific criterion, isolation check or gate to obtain a pass. A resource interruption requires a resumable checkpoint.

Local milestone review is the builder's responsibility. Phase approval includes separate fresh-context behavior and compatibility reviews of the aggregate candidate, concurrent when practical, plus in-scope remediation. Both conclusions must apply to the delivered commit. Preserve any stronger independent-reproduction or review requirement in a specific criterion. A later phase, public transfer, repository administration outside the authorized bootstrap, merge outside the staged process, reportability, freeze, human study and scope disposition each require their own applicable authority.

## Requirements integrity for every PR

Use the [requirements integrity procedure](docs/governance/integration/CRITERIA.md)
on every target, including stacked branches. Check original text and criteria
against WP00, verify recorded evidence at its actual revision and retain
adverse results. Both independent behavior and compatibility reviews must
explicitly test for semantic scope narrowing in dispositions, limitations and
evidence. Record separate counterexamples and consequences. Refer substantive
gaps to the owner without changing the acceptance. Preserve the dated history
and require an explicit, versioned owner decision for any amendment.

## Main and branch lifecycle

Follow the [December 22 branch procedure](docs/governance/integration/BRANCHES.md)
at startup, at each campaign checkpoint and after integration. Keep main
authoritative. Verify actual ancestry, trees, evidence, worktrees and
dependencies. Keep the disposition register private. Use the supplemental
conditional authority for #49 and the routine parts of #51 only when all
existing requirements pass. Preserve reserved changes for their applicable
review. Prepare one historical retirement decision. Never infer deletion or
scientific authority from integration.
