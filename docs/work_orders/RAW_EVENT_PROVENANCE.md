# Raw event provenance · R-MD-076 and R-MD-079

The owner accepted the two-fixture R-MD-109 pilot and delegated the next coherent local batch. Execution base `27de5456e15772d705505bee366fcc626ae0d3f5`. The pilot's behavior and compatibility reviews passed this exact revision after correcting mixed categories and typed-parent revalidation. Its broader coverage stays partial. PR #43 concerns seed sensitivity on a different branch. The [reconciliation ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) assigns these two raw contract rows to WP12. MD-076 also spans WP01. The accepted writer, verifier, canonical configuration, physical artifact bindings and reproducible semantic projection satisfy the entry dependencies.

The evaluator selects a versioned raw format through the existing governed metrics input. The new format supplies a first-class `configuration_hash` equal to the canonical configuration digest and to the existing `config_hash` on every raw event. It records `created_at` as UTC wall time sampled at emission with microsecond precision. Simulation ticks and sequence remain the simulation clock and event ordering. The time is local cooperative provenance. Its bytes contribute to physical identity and are excluded from semantic replay. No clock calibration or scientific parameter is introduced.

1. Type the opted-in wire and provide exact JSONL/Parquet peers. Preserve the existing default record, configuration digest and CLI. Check malformed digests, nulls, timestamps and schema shapes; failed validation must not consume sequence.
2. Enroll the format in the normal diagnostic, comparison binding and verify/regeneration paths. Select the reader from governed configuration. Reject downgrade, cross-format substitutions, disagreement between peers, incorrect canonical identity and out-of-run wall times. Bound new fields before Parquet materialization or row processing. Preserve failed and incomplete attempt accounting.
3. Compare physical and semantic identity on repeats. Independently recompute every configuration hash, validate time against the run window, regenerate summaries and test both MD-109 fixtures plus an ordinary legacy diagnostic. Verify archived runs against their original producers.
4. Retain focused and complete validation at the final local commit and commission separate fresh behavior and compatibility reviews. Reconcile the rows with evidence, limitations and owner disposition. R-MD-078 emitter attribution remains a follow-on requirement.

Budget is four elapsed hours from November 29 at 23:52 Eastern, through November 30 at 03:52. Deliver earlier when all gates pass. Follow the existing standing rules and [resume point](../../status/SESSION_HANDOFF.md). No push, protected merge or reportable execution.

## Reproduction

From a clean controlled checkout with the frozen environment, run `uv run --frozen pacd-sim diagnostic --metrics configs/metrics/diagnostic_event_provenance.yaml`. Pass the returned run directory to `pacd-sim verify` and `pacd-sim metrics`. For planned attempts, obtain the configuration digest with `validate_diagnostic_configuration_files(repo, scenario_file=..., defender_file=..., metric_file="diagnostic_event_provenance.yaml")`, pin it in the existing plan and supply the same metrics file to the diagnostic. Omitting the option selects the historical wire. The governing diagnostic version remains 1.0. The extended Parquet schema and every extended JSONL row declare their raw event format.

An independent replay can hash the exact bytes of `canonical_config.json`, compare the digest with both event hash fields, compare both raw peers row by row, and check every timestamp against the manifest interval. An in-window timestamp edit survives semantic projection but invalidates the original receipt when the artifacts are rehashed. The candidate reader verifies archived evidence against the corresponding clean original producer checkout. The selected version applies to fresh opted-in runs; source-module attribution remains a separate requirement.

## Versioned definition IDs in raw evidence

R-MD-070, R-MD-071 and R-MD-075 use `--metrics configs/metrics/diagnostic_definition_events.yaml`. Both raw peers carry the canonical SHA-256 of the exact scenario and baseline definitions as `scenario_id` and `condition_id`, together with the original producer's `code_commit`. Their canonical documents include names and schema versions. On every row carrying an action ID, `policy_version` is the effective governor's version. Other rows carry an empty string. The policy trace separately binds actual decisions to the policy content, action and state. Verification reconstructs these fields from governed inputs and the producer binding, including in retained failed evidence. The selected format is `definition_ids_v1`.

## Experimental charter identity

Select `--metrics configs/metrics/diagnostic_draft_charter.yaml` to include the TR001 charter reference in the manifest and use attributed raw events. The reference identifies the original document, version, draft status and SHA-256 of the source Markdown bytes. The supplied v1.0 handoff stores that document under `repository_snapshot/docs/reference/phase2-original-2026-08-23/PACD_Technical_Report_001_Experimental_Charter_Draft_v0.1.md`. Compare its file digest with `manifest.json` at `experimental_charter.source_sha256`. Ordinary verification checks the retained reference against the governed fixture. The protocol identifier and execution interlock keep their existing roles. This charter permits non-reportable development and calibration.

## Native episode identities and semantic hashes

For R-MD-082/094/095/096 select `configs/metrics/diagnostic_episode_identity.yaml`. This separate opt-in writes `episode_ids_v1` raw events and an `episode_identity_v1` flat summary in CSV and Parquet. From the original raw Parquet alone the reducer reconstructs the scenario and condition content IDs, configuration hash, producer commit, raw semantic hash and episode counts. The row's `summary_semantic_hash` is SHA-256 of the canonical JSON array containing that complete typed row with only the self-digest field omitted. Both physical peers store the result. Verification checks the embedded digest, manifest, typed metrics and independent raw regeneration before releasing it. The existing demo regeneration command reproduces the two original physical file hashes. The schema does not add a policy or evidence freeze.

## Draft calculation identity

For R-MD-103 use `--metrics configs/metrics/diagnostic_draft_dictionary.yaml`. The manifest binds the handoff's PACD-SIM-METRICS-001 v0.1 Markdown bytes, draft status, canonical metric-input digest and a versioned calculation fingerprint. The original `metric_definition_hash` continues to hash the metric input. The fingerprint hashes a canonical mapping from package-relative filenames to SHA-256 of their UTF-8 source with normalized newlines. It includes Python source throughout the installed simulator package so a change in a domain helper used by a metric also changes its identity. An implementation-only edit can therefore conservatively separate two instruments even when a particular fixture returns the same number. The checkout, configuration and dependency lock retain their separate identities.

Verification reconstructs the identity before releasing metrics. Use the original compatible producer for historical versioned evidence. Both registered and pinned readers preserve the individual attempts and completion fraction. When verified completions carry different definitions, including declared and undeclared definitions, they withhold pooled counts, fractions, pairs and mode aggregates. A purely historical register retains its v1 wire. A partial versioned plan keeps per-slot control and safety observations and reports the missing all-slot definition binding explicitly. The dictionary remains a draft and supplies no scientific freeze or reporting authority.

For a planned dictionary run, copy `metric_dictionary_sha256` from the governed configuration preflight into the slot's expected inputs before hashing the plan. Launch rejects missing or different pins before allocating ownership. When a plan enrolls a dictionary and any slot lacks a verified completion, inspect per-slot safety and control observations. The reporter withholds both all-slot totals even if every invocation failed or every slot is absent. Historical plans without a dictionary retain their previous encoding.

## Execution and recovery observations

The execution outcome profile is available as `configs/metrics/diagnostic_execution_outcomes.yaml`. A completed episode has versioned CSV and Parquet counts for each simulated execution, observed verification, missing verification, attempted recovery and recorded result. The parent replays the controlled configuration and native input before issuing a completion receipt. The existing episode formats retain their wire contracts.

`pacd-sim metrics RUN --execution-outcomes` shows the contributing observations. A pinned comparison plan also exposes failed and interrupted slots. A worker stopping after a verified dispatch can leave verification or rollback unobserved. When the parent captures a terminal rollback exception at the expected recovery call, a separate worker-error record carries its raw row, request and execution identity. Only the preceding rows supply independently replayed measurements. Whole-episode measures and the restoration effect remain unknown. A loose register cannot authorize this view.

## Benign control responses

`pacd-sim metrics RUN --control-responses` joins a declared benign reading to the condition decision that actually submitted a candidate, then to the observed policy stages and modeled mission transitions. It preserves the classification and the response outcome for the same event. A modeled interruption remains visible if a later recovery succeeds. A missing decision, an open referral or absent effect measurements leaves an unresolved response. A pinned plan exposes this projection for verified completions. The original classification counts remain available with `--negative-controls`.

## Native benign-control status and terminal evidence

Select `diagnostic_control_responses.yaml` to write `episode_controls_v1`. The terminal raw event retains the original governed scenario. Its digest must match the scenario on every event. Each CSV and Parquet episode row contains the number and digest of the ordered benign declarations and two complete partitions of their zero-based ordinals. One partition records classification and the other records an observed interruption, no observed adverse response, or an unassessed response. The three statuses in each partition are disjoint. A benign case can satisfy its classification and still trigger a modeled mission interruption. The original scenario provides each ordinal's event identifier.

Standalone regeneration checks the delivery, sensor opportunity, evidence, subject, decision and resulting submission. An observed mission effect must agree with its dispatch, transition, availability observations and stage. The parent independently checks the trace against the controlled inputs before issuing a completion receipt. Regenerating another self-consistent raw file in isolation cannot authenticate its historical producer. The two physical peers and the original receipt retain distinct custody roles.

`pacd-sim metrics RUN --terminal-evidence` and the same option on a prospectively pinned plan show the last examined raw row, observed terminal marker and the selected invocation's disposition. A raw terminal marker precedes physical summary writing. A verified completion receipt can establish subsequent success. A bound failed manifest or an invocation-bound failure prefix can establish subsequent failure. Early historical status files with only a seed and failure type establish a path-local observation. The option preserves the recorded slot status and withholds completed-only measures when the receipt is absent. Eligibility applies to the individual slot. Pooling multiple slots also requires compatible definitions.

## Shipped condition definitions

The condition already has a native manifest digest and a retained canonical definition. The `--show-episode-provenance` verifier recovers its name, schema version and digest. The condition-catalog regression resolves each governed diagnostic defender YAML file in `DIAGNOSTIC_BASELINE_FILES` at the producer commit, calculates its canonical SHA-256 independently, challenges its planned condition before allocation, then verifies the correct planned invocation. The eight original study conditions in FM-006 through FM-013 have separate behavior and fairness criteria. R-MD-101 remains partial for that original roster.

## Embedded registry identities

`pacd-sim verify RUN --show-registry-provenance` binds the original manifest, producer commit, aggregate configuration, scenario and ordered event script to four canonical SHA-256 digests. The topology projection contains the configured identities, sessions, services, assets, credentials, dependency edges and availability model. The mission projection contains the mission declarations and the optional critical-mission roster. The scripted adversary projection contains the original ordered events labelled `simulated_adversary`. All other scenario fields and the remaining events form the settings projection, including evaluator schedules. Omitted keys and explicit empty arrays keep their original wire meaning. The complete ordered-script digest also captures interleaving between the two event groups. The result describes the embedded diagnostic definitions for that verified run.

Select `--metrics configs/metrics/diagnostic_embedded_registries.yaml` to retain the same four component identities directly in the manifest under `registry_identity`. The `embedded_scenario_v1` profile includes the complete scenario digest and the ordered event digest. Verification rebuilds each component from the controlled source before a run can contribute measurements. Separate, independently maintained scientific registries remain a broader protocol decision.

## R-MD-066 · Raw episode occurrences

For the accounting view with an explicit occurrence on each raw row select
[diagnostic_episode_occurrence.yaml](../../configs/metrics/diagnostic_episode_occurrence.yaml).
This local `NON_REPORTABLE_DIAGNOSTIC` option uses the existing single episode
per run. Its index is zero. The episode ID is the SHA-256 of the canonical JSON
object with `format` equal to `pacd-run-episode-v1`, the actual `run_id` and
`episode_index` equal to zero. The ID is a join key. It conveys no authority.

```powershell
$run = pacd-sim diagnostic --metrics configs/metrics/diagnostic_episode_occurrence.yaml --seed 424242 | ConvertFrom-Json
pacd-sim verify $run.run_dir
pacd-sim metrics $run.run_dir --terminal-evidence
```

On the new `episode_occurrence_v1` wire, every JSONL and Parquet event
has that identical non-null key. Each position belongs to one occurrence.
The two flat summary peers retain the same key under the existing
`episode_accounting_v1` layout. The parent independently replays both raw
and derived peers before it may issue a receipt. Launch from a clean
checkout. The verified read places the key under
`terminal_evidence.raw_chain.episode_id`. Use the same flag on a pinned plan
to inspect each attempt. A reconstructed failed prefix can carry an episode
ID even without a completion receipt. A missing or unverified chain supplies
no observed ID. A retry has a separate invocation, run, occurrence and row.

Run ID and its checked derivative are omitted from semantic hashing.
Reassigned IDs, repeated positions and mixed occurrences fail validation.
Keep the original physical hashes, controlled checkout and parent records.
Standalone regeneration can check internal consistency only. A coherent
replacement of all physical inputs needs an independent custody check.

The previous accounting wire still carries the episode ID only in its flat
summaries. [Occurrence tests](../../tests/scenario/test_episode_occurrence.py)
cover repeats, regenerated bytes, adverse evidence, retries and the legacy view.
The fixture provides no evidence for multiple episodes within one invocation.
