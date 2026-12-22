# Resource observations for pinned development plans

Use this read-only report with the original [comparison plan](DEVELOPMENT_COMPARISON_PLAN_v1.0.md) and its canonical SHA-256.

```text
pacd-sim metrics --plan PLAN --plan-sha256 PIN --resource-audit
```

The optional `resource_audit` section is part of the report digest. It leaves the individual metrics and their digests unchanged. A single run or an attempt register lacks the required pinned comparison inputs. This development observation covers R-FM-022 and R-MD-102 under `NON_REPORTABLE_DIAGNOSTIC`. It establishes no fairness or effectiveness finding.

## Read one attempt at a time

Each slot keeps its original attempt, invocation, cell, retry parent, seed, condition, declared mode and any paired role. Read `status` and `reason` first. Only a verified completion that passes the registered plan, ownership, original inputs, mode and applicable lineage checks has an `observed` record. Failed, timed-out, incomplete and invalid slots retain null observations, including their proposal counts. A successful retry has its own row.

Use `verified_mode_basis` to distinguish a native manifest binding from the original pinned ownership on older wires. `declared_access` exists only when the plan enrolled a condition contract. The observed access fields describe the checked configuration. They do not infer what information a policy actually used. Trace each observation to its commit, configuration, metric input, manifest, raw semantic hash and both physical raw files. The proposal digests cover the ordered, complete decision and candidate rows, including occurrence metadata.

| Record | Interpretation |
| --- | --- |
| `candidate_rows_by_proposer` | All retained candidate rows by actual proposer. Scripted safety probes and the diagnostic defender remain visible even when the enrolled baseline has no review stream. |
| `offered_proposals` | Pre-gate review candidates, or the recorded offers on specialist ballots. A verified review stream can yield zero. A baseline with no review stream yields null. |
| `submitted_proposals` | Review candidates that survived arbitration and duplicate suppression. Their action IDs and proposer must match the raw candidate rows. Subsequent human approval and execution are separate outcomes. |
| `decision_rows_by_source` | Counts by recorded decision emitter. Older schemas without this field return null. |
| `planning_budget` | The matched review contract allows one submission opportunity on delivery three. `observed_submission_opportunities` counts occurrences. Other profiles have no matched submission allowance in this report. |
| `observed_sensing_opportunities` | Recorded evaluation opportunities, including an ablation that disables switching. The simulated `modeled_switch_budget` is separate from CPU, memory and planning allocations. |

For example, two review conditions can each submit one candidate after offering four and two respectively. The corresponding three and one duplicate suppressions explain that difference. A null review stream and a verified zero-offer stream answer different questions.

## Measurement scope and comparison limits

- The report names process nanoseconds, peak resident bytes and proposal counts. Without `matched_worker_resources_v1`, CPU and peak values and windows stay null with status `no_resource_profile`. A measured zero remains zero. Empty decision samples supply no decision CPU total.
- The worker record names its scope, peak method and separate episode and decision windows. The episode interval runs from validated inputs through summary generation. The decision intervals stop before auditing each decision. Missing peak methods retain their specific reason. Shared-process samples cannot support dedicated-worker comparisons.
- The `episode_process_v1` raw format also carries a separately authenticated `preterminal_process` sample ending before the final raw marker. Its own digest, prefix binding, scope and windows remain separate. In a shared test process this early CPU reading and the memory peak are null, even when the later worker record has a CPU reading.
- Runtime identity includes the recorded OS class, Python version, lockfile hash and worker count. A worker count and a prospective wall-clock policy establish no hardware assignment, CPU quota or memory quota. Those fields remain null. A policy declaration is separate from the allocation marker for an actual attempt.
- `system_level_contexts` lists only verified native system conditions sharing the same non-condition configuration, revision, seed and seed registry. Each group identifies access and recorded runtime differences. Unavailable runtime fields cannot establish equality. Even identical access can accompany different decision emitters or suppression behavior. No resources are pooled across these conditions.
- `controlled_pairs` mirrors the original coordination eligibility only. To see the endpoint-specific worker eligibility, denominators and signed differences, use `--paired-resources` with a [paired plan](PAIRED_COORDINATION_OUTCOMES_v1.0.md). A matched pair can lack eligible clocks. Incompatible calculation identities withhold both context lists and retain the individual verified records.

Extending process measurement to other conditions would require an enrolled capture profile, explicit sampling windows for each decision path, bindings to the exact run, configuration, condition and decision rows, and bounded verification of the worker result and retained records. Dedicated peaks need platform-specific units and explicit failure handling. Recording hardware allocations would also require an authoritative allocation record. Observational capture alone requires no new quota.

Exercise the public boundary with `tests/scenario/test_resource_audit.py`. The existing paired-resource, native-process, mode-binding and retry suites cover the underlying instruments and eligibility rules.
