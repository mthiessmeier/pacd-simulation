# Requirements integrity at every PR target

Stage 1 uses the existing [reconciliation checker](../../work_orders/check_reconciliation.py)
with an independently selected review checkout. The [protected verifier](PACKAGE.md)
also checks the tested tree. The latter path is implemented locally. Its
deployment and effective enforcement are unverified.

## Compare the full record

Use an immutable, previously inspected version of the checker and policy.
Read Git objects from a complete, independently verified object store. Include
all commits in the outgoing range, actual parents, head, base and tested
integration preview for each PR. Include stacked and retargeted PRs. Refresh
the list and repeat after changes. Pass full commit IDs. A missing object or
private witness is an unresolved check. Keep failures and skipped work.

```powershell
.\.venv\Scripts\python.exe -B docs/work_orders/check_reconciliation.py --audit-commits $Base $Head $Preview
.\.venv\Scripts\python.exe -B docs/work_orders/check_reconciliation.py $OriginalPackage
.\.venv\Scripts\python.exe -B tools/owner_queue.py --check --history
```

The first command compares named snapshots as historical inputs. To check
the whole range, add every intermediate commit as a separate argument.
It reads the ledger and decisions without executing candidate code. It may
recognize an older approved roster, such as the 32 acceptances on a stacked
branch that predates PR #48. Such a result cannot authorize integration.
Run the other two checks on the proposed integrated tree in isolation.
The private package includes the original reconciliation template, inventory
and exports. The history check needs the retained campaign commits including
the independent correction branch. A shallow public clone alone is insufficient.

The [policy](../../../tools/integration/policy-v1.json) records the ordered
WP00 identities and verbatim source fields, the exact CSV schema, a digest
of every original acceptance criterion by unit and requirement, and a linked
history of approved states. The initial decision log and every subsequent
governing section must be intact. Each state covers **every column** of each
accepted row, including the criterion, disposition, evidence, limitations,
status, dependency, source and review identity. The checker resolves code and
test references at the recorded revision. Verify named cases and retained
receipt hashes against the actual independent records outside Git. A file
that exists can still contain an irrelevant test.

Keep the decision register in plain Markdown. Use a single line beginning
with `## ` for each governing title and preserve its exact wording. The
reader rejects raw HTML, ambiguous control characters, Setext underlines,
formatted titles and duplicate governing headings. Keep decision sections
and the legacy record outside code examples.

### Qualified work

The protected policy also preserves the separate R-MD-084 and R-MD-109
reservations. The former requires verified completion independent of the raw
terminal event. The latter retains the unreceipted failure and the original
91/92 cohort separately from later successes. Both remain partial. Check
the [owner interpretation](../../../status/DECISIONS.md) against its
independent dated record. Older historical snapshots can predate this entry.
A snapshot using the revised limitation must always include it. Historical
comparison accepts the pre-consolidation version 3 clarification only for
the exact decision and ledger bytes from `2ad1d09d`. Version 1 and 2
comparisons also require a previously inspected full decision log and
unique headings. Preserve unknown historical versions for separate review. All later version 3
snapshots require the interpretation even with the original reservation.
Separate pins protect the PR 44 and 45 retrospective judgments against
deletion or rewriting during owner view regeneration.

Each `reservations` entry applies from its numbered approval until the next
entry. Its state digest covers the rows sorted by source unit ID, omitting
only the independently checked criterion and later implementation notes.
`evidence_chars` gives the original Unicode character count of each
`implementation_and_acceptance_evidence` field. Append new observations
after a space. Preserve the entire previous text, paths, review references,
disposition, dependencies and limitations. Ordinary engineering progress
on other outstanding rows can continue under the original criteria.

The PR #51 projection separately pins the recorded prefixes and revised
R-MD-084 limitation. Its `evidence` digest covers the ordered pairs of unit
ID and projected prefix. Reproducing those prefixes requires the projected
state digest and the exact interpretation. Neither the projection nor an
additional note grants acceptance or proves integration. Check new prose for
contradictions and confirm its evidence independently in both reviews.

The same observation enters [validation](VALIDATION.md) as the mandatory
`original-criteria` result. A current evaluation requires the latest authorized
state. The protected runner must pin the verifier and policy independently of
the PR. An ordinary candidate cannot alter the criteria, policy, checker,
evidence bindings or decisions on the automated route. Replaying an earlier
version, changing local hashes or putting an approval in a PR is insufficient.

## Two independent challenges

In separate clean checkouts of the exact candidate, both reviewers must read
the original requirement, acceptance criterion, dependencies, limitations,
disposition and cited evidence. Compare every scope dimension, quantifier,
exception, negative case and positive control. Give separate concrete
counterexamples and consequences in `criterion-scope-and-limitations`.

* Behavior review executes a case the summary might omit. Show whether the
  claimed outcome survives an independent change to each relevant input.
* Compatibility review challenges historical identity and meaning across the
  baseline, intervening commits, head, integration tree and public views.
  Look for a changed denominator, lost failure, narrower wording or substituted
  witness even when the original criterion remains intact.

Retain commands, expected and observed results, skips, limits and artifact
digests with the role's signed assessment. An exact-text comparison cannot
certify semantic equivalence. Report any substantive gap for owner review.
Withhold affected readiness claims. Preserve the decision and adverse history.

## Owner amendments

Only an explicit, dated owner decision can amend scope. Preserve the original
source, verbatim criterion, earlier log, evidence, decision and protected
version. Record a separate versioned section with affected IDs, exact old
and new wording, rationale, authority, effective revision, witnesses,
limitations and effect on existing decisions. A clarification such as the
[December 22 audit](../../work_orders/ACCEPTANCE_INTEGRITY.md) leaves the
criterion unchanged. Source corrections must retain the archival text and
identify the corrigendum separately.

In a separate owner-controlled change, verify the source and prior version,
resolve all references, calculate the new ordered criterion and accepted-row
digests and append the next sequential version. Link it to the canonical
SHA-256 of the prior entry and the hash of the unique decision section.
For a change to a qualified record, append the corresponding reservation
entry under that approval number. Recompute its state from the independently
reviewed rows, including each new evidence prefix. Preserve the prior
entries and the separate historical projections.
Independently verify those values against the owner's record and review
both the change and the new protected policy before deployment. Refresh
outputs and validation, then obtain both reviews again. The recorded
revision identifies the change. Neither a policy file supplied by an
applicant nor a campaign registry entry establishes authority.
