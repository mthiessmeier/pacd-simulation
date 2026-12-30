# Trusted validation evidence

The [reserved preflight](SOLE_OWNER.md) also preserves every original
test ID and every prior scan finding on edited paths. Its offline output
does not enter the automatic authorization channel.

**Stage 1 remains active.** This document describes the offline acceptance checks
for an integration packet. The packet checker cannot install a validator, grant a
credential, approve a PR, or establish effective GitHub enforcement. The
[standing instruction](../../../AGENTS.md#staged-integration-bootstrap) and
[original criteria](../../../status/REMAINING_SCOPE_RECONCILIATION.csv) still apply.

## Binding and custody

The protected installation supplies the verifier, immutable
[policy](../../../tools/integration/policy-v1.json), enrolled issuers, clock,
bare Git database and private vault. Never take those inputs from the candidate.
The controller and the App must rebuild the subject from independently acquired
current observations. Its digest binds the repository, PR, base, head, parents,
trees, tested merge, hosted run, approval, policy, enrollment, classified history
and one fresh challenge. Require an active `APPROVED` review of this head by the
enrolled independent reviewer, explicit non-dismissal and positive approval of
the latest reviewable push by someone other than its pusher. A missing field or
a changed observation blocks the original packet.

[Scope inspection](../../../tools/integration/scope.py) reads Git objects without
checking out or importing PR code. It records the digest of all tracked paths,
modes and blobs, exact project and lock SHA-256, interpreter pin, locked versions,
test modules and declared test functions, and package source paths, blob IDs and
line bounds. The validation scope commits to that inventory, the policy digest
and every named obligation. Test discovery supports the current module-level
layout under the five test directories. A new layout or a discrepancy requires
separate review. Parameter expansion comes from independently repeated
collection in isolated environments.

Keep validation and signing separate. Give candidate execution no credentials,
write access to the measurement or signing service, policy control, or authority
over expected results. Use a new private workspace and environment for each
role. Use dedicated process-local caches and fresh temporary paths per command,
retain prior attempts, and write the native coverage file only into that
workspace's unused private output location. The command contract assumes a
checkout two levels below that root. The protected service must capture clean
status and identity before and after execution, observe actual commands, exits
and results, and protect the transcripts before signing. Prevent credentials
and personal data entering the records. Publish only sanitized dispositions.

## What each issuer must supply

The validator, behavior reviewer and compatibility reviewer each sign a complete
independent run. The classifier retains its separate full-history and effects
review. The [packet verifier](../../../tools/integration/verify.py) checks the
signatures, subjects, distinct identities, technical dispositions and freshness
before accepting [validation evidence](../../../tools/integration/validation.py).

| Criteria | Evidence checked |
| --- | --- |
| R-WO-097–099, 112, 116 | Clean initial and final checkouts matching the exact head, tree, tracked inputs, project and lock. Fresh frozen offline reconstruction, stable lock, tool and direct package versions, interpreter, environment and cache identities. All run times must fall between challenge issuance and that role's signature. Each checkout and environment must be distinct. |
| R-WO-100, 105–107 | Check native doctor, Bandit, both detect-secrets and pip-audit transcripts and their dispositions as described below. A generic success record fails these gates. |
| R-WO-101–102, 109, 111 | Explicit formatting, lint, strict typing, hooks, replay, regeneration and simulation boundary checks. The protected policy also requires compatibility, reconciliation, evidence, public history, hosted run, integration tree and governance checks. |
| R-WO-103, 108 | Independently collected, sorted unique pytest IDs with every Git test function represented. The full run and coverage run each pass exactly that collection. Unit, property, negative, scenario and reproducibility each have a separate invocation and exact directory selection. Replay and regeneration have their own file selections. Require matching collected and passed IDs and totals for every selection. |
| R-WO-104, 113 | Retain each original branch-aware coverage.py JSON report. Compare the source file set with Git, check line and branch bounds and totals, and reconcile the measured statements, exclusions and possible arcs across issuers. Check the protected runner's UTC offset and report time. Each missing line, excluded line and missed arc requires a disposition. |
| R-WO-110 | Require the specific diagnostic refusal, exit 3, empty standard output and exact denial payload on standard error. Run, receipt and invocation counts and the output inventory digest must match before and after. Never create an approval record or run a reportable experiment. |
| R-WO-114, 116–120 | Independently reconstruct and repeat every required check. Treat builder reports as claims. Both reviewers sign the validator's coverage and dispositions, record their own counterexamples and consequences for schemas, paths, authorization, transaction ownership, evidence and changed behavior, and report any omitted work. Unexecuted checks prevent a pass. |

## Evidence format and failure handling

A run identifies its role, subject digest, start and finish, checkout and
environment identifiers, interpreter and cache fingerprints and installed
package versions. The signed proof identifies one private canonical JSON
`gate_log` by SHA-256. Its `entries` array follows `mandatory_gates` in policy
order. Each named entry also has its own signed digest. It binds the run digest,
actual argument vector or enrolled protected operation, exit, both output
streams and structured result. The session digest covers every run field except
`finished`. An observer can calculate it when the run begins. Each issuer signs
the entire run including `finished`, the session identity and all observed
outcomes. Reusing a cache, checkout or environment across roles is a refusal.
The protected service retains the underlying
observations privately and makes them available during replay. A signed pass
or an exit of zero alone cannot establish that a gate ran.

## Tools and protected operations

Retain the canonical Git path map at the inventory's `inputs` digest, the full
change inspection at `scope` and the PR observation at `observation`. These are
the same snapshots used to construct the signed subject. A missing or changed
snapshot blocks verification.

For Ruff, mypy, pre-commit and the owner views, use non-interactive,
uncolored output and empty stderr. Bind the tracked inputs and report any
exclusions. The current route accepts none. Compare Ruff's formatted count
to tracked Python, stub, notebook and Markdown files. Check its clean lint
line and observed lint count against Python, stub and notebook files plus
`pyproject.toml`. Compare strict mypy's count with the Python
files in its commanded paths. Verify the seven-view summary and history count
against the retained bytes of the tracked owner history file.

The locked pre-commit command prints hook names on success. Require exactly
three successful lines in configuration order. Independently capture the
configuration hash, hook IDs, actual child argument vectors and exits.
Match `ruff-format-check`, `ruff-check` and `mypy` to the reviewed
[configuration](../../../.pre-commit-config.yaml) and corresponding Git blob.
One omitted, skipped, duplicated or substituted hook fails the gate, including
when the parent command reports success.

For each protected operation, the installed adapter writes one canonical JSON
object to stdout with `session`, `invocation`, `principal`, `observed_at` and
`result`. Require empty stderr, the enrolled role's principal, an observation
inside that run and the exact operation and archive. The verifier compares
the capture and structured result with the following inputs.

| Operation | Required observations |
| --- | --- |
| Isolation and external boundaries | Exact source and dependency inventories, simulated broker, no network or external effects, and the passing metrics isolation and execution boundary tests in that run. |
| Legacy compatibility | Compare all passing regression node IDs from pre-existing modules with the observed legacy pass list and totals. Exclude only files added in the verified change. Identify constructor and manifest cases separately. Preserve every parameter expansion. |
| Original criteria and reconciliation | Match the criterion and decision observation from Git, the preserved WP00 template, 558 units, 47 metric IDs, 18 workstreams and 16 packages. Require complete evidence and resolved links. |
| Evidence integrity | Bind the exact tracked inputs, change and PR snapshots, scan sources and separate tracked and all-files baselines. Recheck their vault digests. |
| Public history | Cover each ordered intermediate version from Git, the base, head and cumulative tree. Record any unsafe identities, messages and contents. |
| Hosted jobs and integration tree | Match the complete hosted observation, tested revision, ordered parents, base, head and trees. |

These checks establish consistency with the protected inputs. Independent
reviewers must still establish collection completeness, the meaning of each
test and the authenticity and isolation of each observation.

## Commissioning evidence

[Commissioning](../../../tools/integration/bootstrap.py) checks the retained
installation inventory against the repository, main, reviewed revision and
tree, policy, epoch, enrollment, archive, principals and Apps. The proposed
canary is separately bound by the complete commissioning subject. Record
its reviewed purpose against the exact repository, proposed PR and head,
base, independently collected base test inventory and additive test lane.
Earlier trial measurements need no advance knowledge of its PR number.
Identify the isolated equivalent trial repository, candidate and distinct
prior revision. Keep trial mutations away from the project repository.

The six commissioning issuers independently bind their role, enrolled
principal and common subject to the complete map of demonstration digests,
with no unresolved or skipped work. Each of the 35 digests must resolve to a
canonical observation naming the inventory, demonstration, unique event,
timestamp, target repository, acting principal, operation and typed result.
The observation must follow enrollment, fall within the receipt age limit
and exist before all six approvals. Architecture, behavior, compatibility,
failure, authority and administration are separate roles. Preparation also
requires independent owner administration and recovery signatures. See the
[service and recovery procedure](SERVICE.md) for ordering and custody. Verify these records again at
their original commissioning time during recovery.

For denials, compare the attempted inputs and observed refusal with the
specific obligation. A stale approval must reference a different head.
An absent check and a failed check require different observed conclusions.
For each of lint and types, unit tests and evidence, demonstrate both
absence and failure. Test rejection of a different workflow under the
trusted hosted context alongside rejection of a different publisher.
Include the owner, developer and executor as applicable.
Exercise direct updates, self-approval, last-push approval, open conversations
and attempted validation bypass separately. Bind trial refusals to the
effective changed snapshot before restoration. Independently check for
pending auto-merge, queue and other in-flight operations after reading back
the applied rules and at every subsequent authorization. An unauthorized
actor cannot demonstrate enforcement against the executor.
Require unchanged main and no permit. Interrupted trials must also link
the audit event to recovery without a retry. Compare the administrator's
full ruleset details and effective rules with the enrolled Apps. The separate
live readback remains mandatory. No local fixture can prove effective
enforcement, trial equivalence, real attribution or readiness for activation.

## Doctor and scan observations

Capture both streams as text in an isolated, non-interactive runner. Retain
the original reports and protected observations privately for **each** role.
Reject duplicate JSON keys. The normal run, invocation, exit, signature and
freshness checks apply to every entry. Use the exact commands in the protected
policy. Do not transfer candidate output, credentials or candidate findings
to an external service. In particular, the locked detector's default plugins
can attempt online verification. Deny network access independently, require
the protected observer to enforce isolation and stop if this cannot be ensured.

* **Doctor** supplies the complete native JSON on stdout and as its result.
  Check the clean named checkout at the subject head, the interpreter and lock,
  the resource limits, and the ordered details of all twelve successful checks.
  Require disabled networking, absent approval and the active reportability
  interlock. Doctor and the two detector commands require empty stderr.
* **Bandit** supplies the non-interactive text report, project settings and
  interpreter diagnostics. Record the head, project hash, line count, empty
  findings, dispositions and a `sources` reference to a canonical vault map
  of source paths to exact Git UTF-8 text. The verifier checks paths, Git blob
  identities and bounds and recomputes Bandit's nonblank, non-comment lines.
  Only the four existing B404 and B603 locations in the pinned doctor and
  reportability sources have dispositions. A new suppression, changed tooling
  blob, missing disposition, unexpected diagnostic, skipped file, issue or
  timestamp outside this run blocks the packet.
* **Detect-secrets** requires native JSON on stdout for each scope. Repeat the
  same invocation on the independently acquired integration base first. For
  each scope store a separate canonical `baseline` object in the vault with
  session digest, base commit, base tree, invocation, exit and transcript.
  The candidate result binds head, tracked input digest, baseline digest and
  dispositions. Check both timestamps in this run, the locked version and
  default plugin and filter configuration. Index each finding by the canonical
  digest of `[relative_path, type, hashed_secret]` using forward slashes.
  Each disposition must give the original line, computed `known` or `added`
  origin, `false-positive` determination and concrete investigation. Review
  every addition independently without recording raw candidate values.
  A verified, unexplained or lost finding blocks this additive route. The
  tracked scan and the all-files results for Git paths must agree in both
  directions, including the exact path spelling. Compare base and
  candidate fingerprints and lines across all three independent runs.
  Bind tracked findings to paths in the Git manifest and physical line
  counts derived from those exact blobs. A path introduced by this PR cannot
  supply a baseline finding. An additional untracked finding from the
  all-files scan still requires its own investigation.
* **Pip-audit** requires the protected runner to set `PIP_AUDIT_FORMAT=json`
  for this command only. Compare the native dependency manifest with every
  installed and locked package by name and version. The current Windows
  CPython reconstruction includes the entire lock. A partial environment
  needs separate review. The existing `--skip-editable` scope accounts for
  exactly the local `pacd-simulation` project. Count all other distributions.
  Bind the head, lock, observed UTC `checked_at` within the run, count,
  editable name, empty advisories and `no-known-vulnerabilities` disposition.
  Require the clean stderr summary, no fixes, no ignored advisories and no
  other exclusions. The protected observer must establish advisory data
  freshness and retain that evidence. A timestamp alone cannot do so.

The two criterion counterexamples must differ after case folding and
word splitting. Every counterexample, consequence and coverage risk
assessment needs explanatory text.
These structural checks leave semantic adequacy, investigation quality and
the actual provenance of observations to the independent reviewers and
protected services. See [requirements integrity](CRITERIA.md).

## Coverage and failure handling

Before enrollment, independently measure the set of executable statements,
excluded lines and possible branch destinations. A common omission in the
three reports must still block publication. Use a separate unprivileged,
offline analyst environment with the reviewed
[static inventory tool](../../../tools/coverage_inventory.py), the exact
locked interpreter and coverage.py. Supply a read-only export of the
prospective Git tree with original blob bytes, including `src`, `uv.lock`,
`.python-version` and `pyproject.toml`. Do not execute a script from that
export. Run the pinned tool outside it.

```powershell
& $AnalystPython -I -B $ReviewedTool $Export
```

Compare the output with the actual Git sources and review the branch
inventory independently. Retain it in private custody. Provision
`coverage_surfaces` in the externally pinned enrollment only after review.
Each key hashes the Git source descriptors, project, lock, interpreter and
coverage version. Its value hashes exact per-file statement lines, excluded
lines and ordered arc pairs. The verifier recomputes both from the measured
Git inputs and each native report. A changed source set, including a new
reader, needs separate measurement and controlled enrollment before use.
A candidate report cannot provide this pin. An unknown inventory or an
unsupported coverage configuration blocks the route. No administration,
signing or executor access belongs on the analyst runner.

Keep the exact coverage JSON separately by digest. Use repository-relative
paths and identify gaps as `path:line`, `path:excluded:line` or
`path:origin->destination`. Negative destinations denote function exits. Record
a safety classification and a concrete risk assessment for every gap. A focused
challenge must identify a passing test in this run. A safety-critical gap
requires a focused challenge even when it also has a risk assessment. Both independent reviewers
must examine the assessments. Coverage is diagnostic. No percentage target or
exception can replace a disposition or resolve a blocking finding.

Reject missing, substituted, stale, duplicated, skipped, failed, waived or
inconclusive evidence. Preserve failure details, including unexecuted checks,
reasons and impact, outside the public repository. Obtain a fresh challenge
and new evidence after remediation under the governing recovery procedure.
Synthetic fixtures demonstrate local verification behavior only. Activation
still requires isolated deployment, independent reviews, effective enforcement
and the staged demonstrations.

For the protected validator, preserve stdout and stderr separately. Lock
resolution must cover the entire distinct locked inventory. If uv reports
an interpreter, require the exact pin. The coverage header must identify
the same final Python version. Verify partial branch counts from missing
arcs that start at executed statements, both per file and in aggregate.
When uv prints build paths, both must match the editable installation.
A fresh offline installation must list every exact package version once, including the
editable project. Reject extra diagnostics, a missing installation, or an
inconsistent count even on exit zero. The collection stream must consist of
the observed test identifiers and their matching count. Pytest progress
must show each passing case and its cumulative percentage, followed by the
matching summary. Branch coverage also requires the expected JSON output
notice and separate verified report. Unsupported output, stderr or partial
progress blocks commissioning until independently reconciled. This check
does not turn a privileged Windows skip into a pass.
