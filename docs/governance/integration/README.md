# Main protection and staged integration

For a personal repository, start with the
[sole-owner checklist and service roles](SOLE_OWNER.md). It keeps the
two active rules and an independent, counted approval mandatory.

**Stage 1 is active.** The owner authorized a one-time bootstrap under
[the staged rules](../../../AGENTS.md#staged-integration-bootstrap). The
prior zero-review drafts are historical inputs. Do not activate them.
No current control is proven by the historical evidence below.

Use the current [scope rules](ROUTING.md), [validation requirements](VALIDATION.md),
[requirements integrity procedure](CRITERIA.md), [protected deployment](PACKAGE.md)
and [service and recovery procedure](SERVICE.md).
The current templates require one fresh review, three trusted checks and no
validation bypass. During automation only the controlled executor may update
main through a PR. The owner controls that service and separate recovery.
The older setup instructions below are archival and must not be applied.

See the [December 22 integration proposal](../../INTEGRATION_CONTROLS.md)
for current observations, review provenance and the proposed approval-bound
executor. The following configuration remains historical and inactive.

## Closeout state · December 1, 2026

The workflow bootstrap [PR #46](https://github.com/mthiessmeier/pacd-simulation/pull/46) and simulator
[PR #45](https://github.com/mthiessmeier/pacd-simulation/pull/45) are merged. The reviewed simulator head
`0f3997c4408c100d00dc6de90ea6a595bdb2fa2b` integrated at
`034eec57350616bfe56d68bed89bd64f63c3c363` with an identical file tree.
Both hosted validation jobs passed on that integrated revision in
[run 46581423802](https://github.com/mthiessmeier/pacd-simulation/actions/runs/46581423802).

Hosted validation is operational. The two ruleset JSON files below remain
proposals: main is unprotected and required checks are not enforced. The reported
local development environment still has owner credentials. This closeout did not
activate repository rules or establish isolated owner/development environments.
Those steps require the owner-controlled setup and effective-state verification
described below. Development is paused; see the
[current handoff](../../../status/SESSION_HANDOFF.md).

The November 30 observations below are retained as historical proposal context.

## Observed integration boundary

On November 30, 2026 the repository and collaborator API returned a public personal repository with one collaborator, `mthiessmeier` (user 3705277, admin). The authenticated development session could act as that owner. Main returned `protected=false`, zero effective rules and zero repository or inherited rulesets. The GitHub Actions app is 15368. The default workflow token has read permissions and cannot approve pull requests. The hosted workflow inventory contained Dependency Graph. The campaign's read-only evidence and exact candidate checks are retained in `review/dictionary-campaign-20261130`.

| Control | State at delivery of this proposal | Effect |
| --- | --- | --- |
| Explicit authorization for PR #44 and local-only authority afterward | Instruction-based | Owner authorized that single integration. Git history and PR metadata establish what happened. The development credential can still exercise owner powers. |
| Local validation and evidence | Enforced during local execution | Ruff, strict typing, unit and full regressions, reconciliation, and separate behavior and compatibility reviews have separately recorded results. Local success does not register a GitHub check run. |
| Hosted lint and unit checks | Configured locally, hosted execution unverified | The proposed workflow requests read-only contents and uses pinned actions with credential persistence disabled. The jobs run on standard GitHub-hosted Windows runners. Current GitHub billing documentation lists standard runners as free for public repositories. Recheck visibility and runner class during activation. [Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage) |
| Main protection and owner-only integration | Prepared locally, live protections missing | The two JSON documents are proposed REST request bodies. While inactive, either protection has no hosted effect. |
| Separation of development credentials | Missing | The desktop has unrestricted filesystem and network access and shares a principal with the owner. A different Git remote, local hook, instruction or token nickname cannot isolate owner authority. |

## Requested configuration

1. **Required validation.** Apply `required-validation.json` as a ruleset for the existing `refs/heads/main`. It requires a pull request, resolved conversations and a current base. Only GitHub Actions (app 15368) may supply the required contexts **PACD lint and types** and **PACD unit tests**. It blocks deletion and non-fast-forward updates. The bypass list is empty. One-person ownership makes a positive required approving-review count infeasible because an author cannot approve their own pull request. Set it to zero and preserve the explicit, separately recorded owner disposition.
2. **Who can update main.** Apply `owner-update.json` as a second ruleset on the same ref. It restricts updates, with the single owner allowed to bypass that restriction through a pull request only. The owner still satisfies the independent validation ruleset. Keep the normal merge-commit method enabled so the reviewed commit and its parentage survive. Give no bypass to broad write roles, apps or development accounts. An administrator can deliberately reconfigure rulesets, so custody of administrator credentials remains essential. [GitHub ruleset REST schema](https://docs.github.com/en/rest/repos/rules#create-a-repository-ruleset) · [Available rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)
3. **Separate the owner principal.** Run development under an isolated OS account or VM without access to the owner's GitHub CLI and credential-helper stores, SSH agent or key files, browser profile, API tokens, connector session, or administrative filesystem. Use anonymous read access to this public repository and local commits. Transfer a verified Git bundle and its SHA-256 to the owner for integration from a separate owner-controlled environment. If the owner needs a development account to submit PRs later, grant it fork-only access and no upstream write, checks, ruleset or administrative permission. Adding an independent human reviewer and making their approval mandatory would be a separate owner decision. The present configuration assumes only the one observed human owner.
4. **Protect check provenance during review.** Review workflow, pinned action revisions, job names, permissions and test changes in each candidate. The app ID authenticates the publisher of a check. Other workflows in the same repository can also run as GitHub Actions. Check the run's workflow path, event and tested revision, and inspect the underlying logs. Keep fork-facing PR workflows free of secrets, persistent credentials, privileged triggers and self-hosted runners. [GitHub Actions secure use](https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions)

## Activation and verification by the owner

- Authorize and integrate the workflow through a dedicated bootstrap PR using the owner-controlled environment. Confirm that the candidate contains these exact jobs and that both finish successfully on the PR in this repository. Save the PR head and base, workflow run ID, tested SHA, contexts, conclusion and GitHub Actions app ID. For a synthetic PR merge SHA, record both parents. Resolve any mismatch between emitted context names and proposed rules before activation.
- At decision time, read `GET /repos/mthiessmeier/pacd-simulation/rulesets?includes_parents=true`, `.../rules/branches/main`, `.../branches/main` and `.../collaborators?affiliation=all`. Verify the current owner ID, repository visibility, merge method and rules. If existing rules govern main, reconcile them explicitly before any write. Establish the separate owner credential and maintain a tested owner recovery path before restricting updates.
- From the owner environment only, submit each reviewed JSON file once to `POST /repos/mthiessmeier/pacd-simulation/rulesets`. Retain the response IDs and timestamps. Read back each by ID and the effective rules for main. Verify the exact ref, active enforcement, strict contexts and app IDs, owner-only PR bypass on the update rule, and an empty bypass list on the validation rules. An unsupported actor or rule must leave that control unverified.
- Verify an authorized normal PR with both real checks. A failing or stale check must block integration for the owner, and the development principal must lack upstream write and rules-management permission. Use a disposable equivalent repository for destructive or negative push tests. Retain the check-suite and effective-policy evidence. When an owner exercises recovery authority, record the reason, actor, prior configuration, restoration and fresh verification.
- Activation, permission changes and credential separation require a separate owner decision. The packet records local preparation and the inspected hosted state. The next owner decision should name the environment/principal separation, both rulesets and the tested check sources.
