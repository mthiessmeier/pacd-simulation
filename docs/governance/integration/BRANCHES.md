# Repository consolidation and retirement

The December 22 supplemental instruction keeps **main** authoritative.
A campaign runs on its original clock. The private branch disposition
register records dated observations under `review/branches/` at the workspace
root, outside checkouts. Keep the associated receipts, proposals, archives
and inventory private. Publish a reviewed summary in the [owner
views](../../OWNER_WORKFLOW.md). A register never grants authority.

## Before starting or resuming

1. Verify the existing origin, fetch and independently identify the default
   branch. Inspect every local and remote branch, open and closed PR, stack
   base, worktree, incomplete operation, lock and dirty path. Preserve unknown
   ownership and blocked inspections. Never change host protections to get a
   clean result.
2. Read the campaign registry. Verify the expected tips and retained evidence.
   Map each campaign, local projection and published head to its actual commit.
   Preserve original and corrected results separately. Check source dependencies
   such as the two original package commits referenced by WP00.
3. Capture the Git observations and a self-contained bundle. Restore into an
   empty independent object store. Compare all references, run strict full
   object verification and hash the bundle and receipt. A Git bundle excludes
   uncommitted work and external evidence. Preserve these separately and
   retain the associated branch when custody is uncertain.
4. Choose the verified baseline and use one working branch per coherent
   change. Document any real dependency, its exact revision and how to remove
   it. Prefer refreshing an existing development PR. Preserve original commits
   and drafts. Publish sanitized recoverable checkpoints only after full
   range inspection.

## How to classify each branch

Record the branch, final commit, tree, related PRs or campaigns, exact recovery
reference, evidence of integration, content still unique, live dependencies
and disposition. Use the first applicable description supported by inspection.

| Class | Required evidence |
| --- | --- |
| Fully integrated into main | The observed head is an ancestor of current main. |
| Active engineering | A current implementation, validation or release dependency. |
| Active governance | An active policy, status or owner-control revision. |
| Dependent or stacked development | A named prerequisite with a live base relationship. |
| Partially integrated | Identify exactly which patches or behavior remain. |
| Superseded | Identify the replacement and compare residual content. |
| Historical evidence or archival material | A preserved review, delivery or source package. |
| Unresolved or conflicting | A conflict, unresolved scope or incomplete comparison. |
| Unknown ownership or purpose | Keep the branch and investigate before proposing any change. |

Compare exact heads and trees, inspect equivalent patches and review the
remaining content. A patch match cannot establish full integration. A closed
PR can have an unmerged tip. A completed Git integration can have a stale open
PR entry. Resolve the administrative record only after checking identity,
parentage and the actual tree. Avoid duplicate merges and decisions.

## Reproduce the private register

[The offline reader](../../../tools/branch_lifecycle.py) accepts a previously
witnessed archive directory, a campaign registry and a dated observations
file. Use the protected copy from an independently verified revision.
Keep `inventory.json`, `verified.json`, `recovery.bundle` and the verified
restore `verify.git` together. Retain the inventory and archive digests in
the receipt. Obtain the receipt and observation digests independently.

The inventory stores observation time, full local and upstream Git refs,
worktree states, recovery refs and campaign checkpoint prefixes. Bundle
ref groups under `refs/heads/` are `local/heads/`, `origin/heads/`,
`origin/pull/`, `checkouts/` and `recorded/`. The archive receipt binds
both SHA-256 digests and the exact count of restored references. The
observations file records the main commit, every upstream branch name, head
and protection flag. For every PR retain its number, state, head repository,
head branch name, exact head SHA and base branch name. The version 2 reader
joins only exact same-repository head names and revisions to a branch.
A matching commit on another branch cannot establish ownership. Both ends
of an open same-repository PR and every open PR base stay on hold. Reject
stale or incomplete input. Index reviewed notes by recovery reference.
A note binds its head, classification, remaining content, dependencies
and hold decision. Record a hold for any protected,
active, unresolved, historical, unknown or otherwise sensitive reference.
Keep source evidence and observation times with each snapshot.

Declare `dependencies` as a list on each assessment. Use a same-repository
PR number, an exact branch name, a full head ref, an origin tracking ref
or the archived branch recovery ref. Use an empty list only when there is
no prerequisite. A dependent classification requires a named prerequisite.
Resolve unknown or ambiguous references before producing a proposal. Each
named prerequisite remains on hold even if the dependent exists only
locally or has no open PR. Its `required_by` list identifies the dependent
recovery refs separately from the open PR numbers in `open_dependencies`.

```powershell
.\.venv\Scripts\python.exe -B tools/branch_lifecycle.py --archive $Archive --receipt-sha256 $ReceiptDigest --registry $Registry --observations $Observations --observations-sha256 $ObservationDigest
```

Record the JSON output with exclusive creation in a new snapshot and retain
its digest under the campaign checkpoint. Independently replay the reader
and compare the outputs. An interrupted snapshot without a verification
receipt remains incomplete. The archived prefix check complements the full
registry verifier. Recheck live state before acting on any proposal.

## Delivery, integration and retirement

For every PR apply [requirements integrity](CRITERIA.md), both independent
reviews and all applicable technical and hosted gates. The supplemental
instruction conditionally covers #49 and the routine engineering scope of
#51. Keep #51 stacked until #49 integrates, then retarget and validate the
actual combined candidate. Separate reserved governance and workflow changes.
This permission leaves the staged activation requirements intact.

After integration verify actual main, parents, tested tree, hosted jobs, audit
trail and recovery material. Refresh the campaign, requirement and branch
registers. At each checkpoint record integrated and waiting changes, active
and dependent branches, retirement candidates, conflicts, requirement totals
and advances, control maturity, pending decisions and next objective. Reconcile
the next campaign against that baseline.

Present **one historical cleanup decision** covering eligible branches.
The reader can only propose retirement. It cannot delete anything. Exclude
active, dependent, protected, unmerged, uncertain or unrecoverable references.
Even after owner disposition, recheck each exact tip, live protection,
dependencies and verified custody before any separately permitted action.
Never retire a changed branch using stale evidence.
