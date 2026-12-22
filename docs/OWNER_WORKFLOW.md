# Maintaining the owner views

Read [owner actions](../status/OWNER_ACTIONS.md) and the
[current authority](../AGENTS.md#staged-integration-bootstrap) before
choosing work. Verify Git, the private campaign registry, original criteria,
remaining time and evidence. Treat a stale projection as a recovery task.

## Reproduce

From a frozen checkout run the following read-only checks.

```powershell
python tools/owner_queue.py --check
python docs/work_orders/check_reconciliation.py $OriginalHandoff
```

The second command also checks the original 558-unit template and routes.
The dashboard test runs with the normal unit suite. In a custodian checkout
with all local and public source objects, also run
`python tools/owner_queue.py --check --history`. This checks commit trees,
ancestry, both ledger digests, decision sets and original criteria. It never
fetches missing objects. Public shallow checkouts can reproduce the views
from the committed observations but cannot authenticate local evidence.

## Update

1. Read live main, PR heads, bases, workflow runs, their trusted app IDs,
   open reviews and objections. Compare the actual Git trees, primary
   receipts and private registry digests. Preserve superseded results.
   Recheck the ledger against the original handoff. Do not edit original
   criteria to fit a result. Change formal state only under owner disposition.
2. Record sanitized observations in [owner_status.json](../status/owner_status.json).
   Use full revisions and their actual common ancestor. Record the integrated
   set separately from accepted work awaiting integration. When #48 lands,
   verify its decision set and tree, refresh the ledger and integrated IDs,
   clear the pending IDs and remove it from open PRs in one observation.
   Update the acceptance base and digest to the integrated observation.
   Keep historical PR records. Never silently reclassify an old result.
3. Preserve [the historical inventory](../status/owner_history.json). For each
   new integration append the exact head, base, tested tree, resulting merge,
   evidence digest, scope, validation and separate review conclusions. Use
   the ledger evidence column to count distinct IDs changed in each range.
   Add reviewed work-order references for any intervening technical advances
   awaiting the next ledger mapping. Preserve unknowns, failures and exclusions.
   Update the historical inventory digest in the current observations.
4. For a bounded implementation, bind its requirement to the actual candidate
   in the technical map. A recommendation additionally needs a reviewed
   criterion-specific package with positive, negative and compatibility tests,
   review and validation evidence, limits, rationale and consequences. Verify
   every public proof summary against the independently authenticated private
   evidence. Record roles, issuers, digests and candidate identity. Keep
   outstanding, standing, reserved and qualified decisions outside routine
   packages. Public summaries cannot authenticate themselves.
5. Run `python tools/owner_queue.py --write`, inspect the entire diff, rerun the
   checks and capture the seven file hashes, observation hashes and the
   verification output in a private checkpoint. Record actual control state,
   gaps, budget, next executable command and pending owner decisions. Never
   embed a checkpoint, local path, credentials, session identifier or private
   evidence in Git. The registry carries state only and grants no authority.
6. At interruption retain partial results. At delivery or after integration
   validate the exact deployed tree, hosted jobs and outstanding blockers.
   Refresh observations in a separate tracked update when their own commit
   identity becomes available. Keep proof receipts outside the tested SHA.

A generated view can detect drift and structural inconsistency. Trust still
requires the protected validation process and independent review. Until that
environment is activated, stay in Stage 1.

## Reconcile scope before recommending acceptance

Use the [requirements integrity procedure](governance/integration/CRITERIA.md)
on every target, including stacked branches. Check original text and criteria
against WP00, verify recorded evidence at its actual revision and retain
adverse results. Both independent behavior and compatibility reviews must
explicitly test for semantic scope narrowing in dispositions, limitations and
evidence. Record separate counterexamples and consequences. Refer substantive
gaps to the owner without changing the acceptance. Preserve the dated history
and require an explicit, versioned owner decision for any amendment.
