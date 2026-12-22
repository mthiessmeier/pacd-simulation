# Recover a local PACD campaign

The private source of continuity is `review/campaigns/` beside `repo/` in the
dedicated PACD workspace. Keep it outside every Git worktree. One directory per
stable campaign ID holds numbered records. Each record describes the state at
one checkpoint, including incomplete attempts and unresolved issues. The source
tree contains the [tool](../tools/campaign_registry.py), the
[version 1 schema](../tools/campaign_registry.schema.json) and a [sanitized index](CAMPAIGN_INDEX.md).

**A registry entry never grants authority.** Check the latest owner instruction,
deadline, decisions, original criteria and work orders before taking any action.
A pause or expired authorization still applies after successful recovery.

## Start or resume without chat

Use an already verified checkout under `repo/` and its frozen environment. Run
these read-only commands from the checkout root. The PowerShell example uses
the interpreter from that checkout.

```powershell
git --no-optional-locks worktree list --porcelain
git --no-optional-locks status --short --branch
$Python = '.\.venv\Scripts\python.exe'
& $Python -B tools/campaign_registry.py list
& $Python -B tools/campaign_registry.py list --search delay
& $Python -B tools/campaign_registry.py verify
& $Python -B tools/campaign_registry.py verify CAMPAIGN_ID --tip EXPECTED_DIGEST
& $Python -B tools/campaign_registry.py resume CAMPAIGN_ID --tip EXPECTED_DIGEST
```

Replace the placeholders with the chosen ID and the tip SHA-256 saved separately
at delivery. Without an independent pin omit both `--tip` and its value and record
the resulting limitation. The tool infers the workspace from its own location.
It never fetches, checks out a branch, launches a simulator, executes a saved
command or requests new privileges.

- `list` checks record structure and chain integrity. It searches the campaign
  name and ID without requiring a working checkout for historical campaigns.
- `verify` rehashes each referenced file across the selected history. For a live
  campaign it checks the latest worktree root, branch, HEAD and base ancestry.
  Use `verify CAMPAIGN_ID` to isolate an unrelated broken campaign.
- `resume` additionally requires a clean live checkout. It returns the latest
  full head, recorded constraints, outcomes, blockers and advisory next step.
  Check it against the actual branch, pending work, locks, active processes,
  private evidence and [handoff](../status/SESSION_HANDOFF.md). Read the private
  record locally for evidence paths. Keep thread identifiers local.
- A refusal returns exit code 2. Investigate a stale head or dirty checkout in
  place. Preserve the work and inspect the divergence before appending a new
  verified checkpoint. When evidence is missing or changed, preserve both
  versions if available, identify the dependent claims and withhold them.
  Backfill records can be verified as history and cannot authorize resumption.

## Append a checkpoint

Use `startup` on entry, `commit` after each local commit, `interruption` when
work stops, `checkpoint` for other material progress and `delivery` for the
external final binding. Preserve one stable ID and name, scope, authority limits,
absolute deadline and budget across restarts. Keep source and evidence-only
commit identities distinct. Bind the exact final SHA and both independent review
receipts outside that commit. A later candidate requires new gates and reviews.

Prepare one UTF-8 JSON object under the private `review/` or `var/` area, outside
`review/campaigns/`. Retain the same input for retries. The schema's `$defs.Entry`
describes the input. The top-level schema describes the stored envelope. A
[synthetic fixture](../tests/unit/test_campaign_registry.py) exercises the actual
CLI. Use new checkpoint filenames and immutable evidence for each update.

```powershell
& $Python -B tools/campaign_registry.py append ../../review/PACKET/CHECKPOINT.json
& $Python -B tools/campaign_registry.py verify CAMPAIGN_ID --tip RETURNED_DIGEST
```

Alternatively, `append -` reads one JSON object from standard input. A successful
append returns `sequence` and `tip_sha256`. Save the final digest independently of
the registry. Use the evidence manifest of a sealed packet when the packet has
many files. Verifying its manifest digest alone does not check the referenced
files. Run the packet's own inventory verifier before making inventory claims.

| Entry fields | What to record |
| --- | --- |
| `version`, `id`, `name`, `stage`, `utc` | Use integer `1`, a lowercase hyphenated ID, a short searchable name and the recording time in UTC ending in `Z`. Use nondecreasing timestamps. |
| `scope`, `authority`, `budget_minutes`, `deadline_utc` | Use a list of scope labels, an authority label, the original minute budget and the fixed UTC deadline when known. The deadline records a limit. It never extends the budget. |
| `branch`, `worktree`, `base`, `head` | Use the branch, a workspace-relative `repo/NAME` location and full lowercase Git revisions. A new live head must descend from the preceding head. |
| `prs`, `requirements` | Use lists of positive PR numbers and original requirement IDs. Preserve open PR dispositions separately from main. |
| `gates`, `reviews` | Map labels to `pending`, `pass`, `pass-with-skips`, `fail`, `skip`, `inconclusive`, `blocked` or `unknown`. Keep every adverse occurrence in prior records or referenced logs. |
| `evidence` | Map direct workspace-relative filenames under `review/`, `var/` or `local-backups/` to the SHA-256 of each file's bytes. Use forward slashes, lowercase hexadecimal digests, and no linked paths. |
| `blockers`, `next_step`, `next_command` | Use a list of labels, a single next-step label and a read-only command allowed by the schema, such as `git --no-optional-locks status --short --branch`. |
| `thread_id` | Optional. Only a supported, nonsecret PACD UUIDv7 from the current task is eligible, only in the private registry. Supply it only via standard input to `append -`. Omit it when unknown. |

For `backfill` use verified retained sources and the current recording time.
Mark unknown historical details with explicit JSON `null` where permitted.
Never use a branch's present state to guess an earlier pass. Keep source records
and private locations out of Git. Never include transcripts, credentials, raw
chat links or unrelated history. The tool rejects unknown fields, duplicate keys,
unsafe paths, arbitrary commands and common private markers. Check every label
and reference for private data before submitting it.

## Failure and custody model

A record lives in `review/campaigns/ID/NNNNNNNN/record.json`. The SHA-256 covers
the entry, sequence and preceding digest in sorted, compact ASCII JSON with a
final line feed. The first predecessor is null. Writers flush a new file under
`review/campaigns/.pending/`, then rename its nonempty directory into a new slot on the same
filesystem. A race loser rechecks the chain before retrying. An identical entry
never creates another slot. Interrupted or losing writers can leave private
scratch directories. They are outside the chain and supply no evidence of
completion. Retain them if an interruption is under investigation.

The chain detects changes relative to a retained digest. An unpinned chain can
lose a suffix without detection. Recovery checks the head again after reading
Git status. Verification and recovery hash evidence again after the Git
checks and reread the chain before returning. For an unqualified verification,
the last evidence pass covers every campaign after the final Git call. It
rechecks each chain and the directory membership. A pinned verification checks
only the named campaign. These are consistency checks on cooperative storage.
They cannot lock the workspace or guarantee an atomic snapshot of unrelated
files. Writers check every referenced file after validating ancestry. Retrying an earlier entry also checks the
current tip against the checkout. Check again before acting if a writer or
another process could have changed the checkout. Cooperative checks cannot
prove authorship, trusted time, independent approval or resistance to a user
who controls both files and pins. Never edit a published slot to correct history.
Append a sourced correction after verifying the preceding records.
