# Integration controls for the public simulator

Use the [sole-owner procedure](governance/integration/SOLE_OWNER.md) for
the personal profile and the separate governance and engineering decisions.

## Current staged authority

The second December 22 instruction supersedes the individual approval model
below for future qualifying engineering changes after effective activation.
[AGENTS §6](../AGENTS.md#staged-integration-bootstrap) controls the transition.
**Stage 1 is active.** No autonomous merge or administrative operation from
development is permitted. The one-time bootstrap is authorized in an isolated
owner environment. The previous configuration and approval model below are
historical design inputs. Where they differ, use the staged controls.

Require separate engineering, behavior, compatibility, validation, integration
and owner administration principals. Keep protected validation independent of
the main-update allowlist. Require independent authenticated evidence under
policy outside the candidate, including change classification across the whole
diff and indirect effects. Unrecognized and mixed-risk changes require owner
disposition. A mandatory skip, absence, cancellation, inconclusive result or
failed check is a denial. Any surviving platform exception needs explicit
scope and independent proof. Do not assume that a previous skip qualifies.

Prove direct-update rejection, developer merge denial, stale base and changed
head invalidation, failed or missing checks and reviews, forged or replayed
evidence rejection, workflow isolation, mixed and reserved scope refusal,
revocation and recoverable failure. Verify real enforcement without risky
production tests. Only then exercise the one authorized low-risk canary.
Capture actual main, parentage, tested tree, post-merge checks, audit evidence
and recovery. If every check passes, the protected executor may integrate
eligible changes under Stage 4. On failure suspend and reverify.

See [control assurance](../status/CONTROL_ASSURANCE.md) for current gaps and
[the operator procedure](governance/integration/SERVICE.md) for the
single-use bootstrap, service isolation and read-only reconciliation.
The owner retains all decisions listed in §6. The conditional authorization
does not apply retrospectively to pending PRs.

## Historical design before the staged amendment

**Initial proposal · December 22, 2026.** No protection, credential, runner or
permission change accompanies this document. Read-only inspection found a
public personal repository (ID 1343360770) at main
`b409c1d94167f24d90eb00aac3bb516d14b69fa2`. The branch reported
`protected=false`, no effective rules and no listed rulesets. In contrast,
[run 46586018671](https://github.com/mthiessmeier/pacd-simulation/actions/runs/46586018671)
on #48 had two successful check runs from app 15368. A green job by itself
cannot prevent an unreviewed update. Automatic merge availability is unverified.

## Installation plan for a separately authorized administrator

Use the [existing two policy drafts](governance/integration/README.md) as
design inputs. Do not apply the historical payloads unchanged. Keep an
owner-controlled recovery environment and export actual settings and actor
IDs before activation. Test on a disposable equivalent under separate authority.

| Boundary | Proposed configuration | Verification |
| --- | --- | --- |
| Main | Require PRs to `refs/heads/main`, current base, resolved threads, no deletion, no non-fast-forward updates and merge commits only. No bypass on validation, including administrators. | Read back both the policy and effective rules. Verify that a stale or failing PR stays blocked for the owner. |
| Checks | Require `PACD lint and types` and `PACD unit tests` from app 15368. Add `PACD evidence and authorization` from a separate, pinned verification app once installed and observed. | Verify the actual run, source workflow digest, app ID, event, head, integration parents, attempt and all jobs. Demand success. A missing, duplicated, skipped, neutral, stale or cancelled job blocks the attestation. |
| Review | Enroll a separate qualified reviewer before requiring at least one approving GitHub review. Dismiss stale approvals on new pushes, require last-push approval by another principal, resolve all objections and protect workflow, policy and evidence paths with independent code ownership. | Prove that author self-review, the last pusher, a stale review or an untrusted principal cannot supply the required approval. Preserve both independent technical reviews. |
| Main update | Restrict updates separately to the authorized integration principal through PRs only. Never grant an exemption on the validation policy. Verify supported actor types on this repository and stop if that restriction cannot be expressed. | Verify ordinary authors cannot update main even with green checks. Until separation works, leave automation off and withhold claims of enforcement. |

The historical zero-review setting addressed a single-author constraint. It
cannot enforce independent provenance. Use the [ruleset API](https://docs.github.com/en/rest/repos/rules)
and [protected branch settings](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
to preflight features, effective actors, status sources and conflicts. Do not
weaken protection to make an unavailable reviewer or policy representable.

## Trust boundaries and receipt

Separate the owner/admin device and recovery identity from development.
The developer gets project branch and PR privileges only. A current shared
owner session leaves a residual human-control dependency. Keep the build on
standard public [hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
with pinned actions, no persisted checkout credentials, no untrusted code
under privileged events and [read-only workflow permissions](https://docs.github.com/en/actions/tutorials/authenticate-with-github_token).
Limit hosted execution to authorized lint, types, unit and small diagnostic
checks. Each independent reviewer receives an isolated checkout and a distinct
authenticated reviewer identity. Full synthetic regression and evidence stay
local. Keep the signing and approval environments separate from PR code.

The verifier reads repository metadata, checks, reviews and PRs and writes
only its own check. Protect its policy and trusted signer allowlist outside the
candidate. Bind a canonical receipt to repository ID, PR, base ref and full
SHA, head SHA and tree, prospective integration tree and parents, policy digest,
workflow identity and attempt, test and evidence digests, review roles and
identities, findings and resolutions, privacy verdict and owner authorization
ID. Require two independently authenticated passing behavior and compatibility
receipts for the same candidate. Reject a builder's own attestation, duplicated
reviewer, replayed authorization or evidence shortfall. Publish only the
sanitized digest and disposition. A local agent result cannot create a GitHub
review or attest to independent account control.

## Controlled automatic execution after approval

1. Reconcile on PR open, synchronization, base change, workflow completion,
   review change or owner decision. Use a serialized per-repository lock.
   Resolve the current PR and both refs from GitHub. Invalidate cached
   eligibility on movement, dismissal, revocation or policy change. Revalidate
   a changed integration base and require fresh gates and reviews for a new
   candidate. A stacked PR needs checks against its eventual target.
2. Admit only explicitly scoped engineering diffs with no scientific,
   governance, acceptance, credential, workflow or policy change. Route
   exceptions to manual owner handling. Validate the receipt above. Require a
   separately authenticated, unused owner approval for this PR and exact head.
   Include the validated base, expiry and revocation state in the approval.
   Never treat a label, comment, green run or prior approval as a substitute.
3. Only after separate activation may a dedicated integration service execute
   an approved merge. It needs narrowly scoped repository contents write and
   PR read, no administration, approval, checks write or rules bypass. It runs
   no candidate code. Re-fetch under lock, compare all bindings, enforce the
   strict current-base server rule and pass the expected head as `sha` to the
   [merge endpoint](https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request).
   Serialize all authorized target updates. The head parameter alone cannot
   pin the base. If the base race cannot be excluded, do not automate.
4. On a conflict, timeout or ambiguous result, stop and read back the PR,
   main, parents and tree before any retry. Record the immutable decision,
   operation ID and outcome. Confirm the expected integration and hosted
   post-merge jobs. Freeze further integrations on discrepancy. Revert only
   through a separately approved change. Never force an update.
5. Do not enable unattended platform auto-merge. If a
   [merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue)
   becomes applicable, add and test `merge_group` checks against each queued
   combination first. The current workflow listens to PRs targeting main and
   pushes to main only.

Before rollout, require recorded negative trials for stale base, changed head,
forged check context, altered workflow, missing reviewer, unresolved finding,
skipped job, duplicated delivery, revoked consent and target races. Verify
one positive merge and post-merge identity in the test environment. Re-read
effective rules, branch configuration and token boundaries from the owner
environment. On failure disable the proposed executor, retain protections,
record the incident and seek separate owner direction. No live change or
credential provisioning is part of this campaign.
