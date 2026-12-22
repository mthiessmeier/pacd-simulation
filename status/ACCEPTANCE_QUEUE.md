# Acceptance queue

[Owner](OWNER_ACTIONS.md) · [Queue](ACCEPTANCE_QUEUE.md) · [Progress](REQUIREMENTS_PROGRESS.md) · [Campaigns](CAMPAIGN_INDEX.md) · [PRs](INTEGRATION_STATUS.md) · [Controls](CONTROL_ASSURANCE.md)

Observed 2026-12-22 · main `9a67f63373a7` · CPU-only synthetic NON_REPORTABLE_DIAGNOSTIC

Of **339 governed requirements**, **46** are accepted on main and **0** are owner accepted pending integration. That leaves **293** without formal acceptance. **5** are recommended for a new owner decision.

| Category | Total | Accepted on main | Accepted off main | Recommended | Awaiting verification | Partial | Open |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Implementation | 147 | 34 | 0 | 4 | 0 | 97 | 12 |
| Acceptance/control | 192 | 12 | 0 | 1 | 2 | 139 | 38 |
| Total | 339 | 46 | 0 | 5 | 2 | 236 | 50 |

## Decisions already made

No prior acceptance remains pending integration.

**Pending integration** · None

**Formally accepted and integrated** · R-EC-020, R-EC-022, R-EC-024, R-EC-025, R-EC-072, R-EC-092, R-EC-093, R-EC-101, R-FM-023, R-MD-007, R-MD-063, R-MD-064, R-MD-065, R-MD-067, R-MD-068, R-MD-069, R-MD-070, R-MD-071, R-MD-072, R-MD-073, R-MD-074, R-MD-075, R-MD-077, R-MD-081, R-MD-082, R-MD-083, R-MD-087, R-MD-088, R-MD-090, R-MD-094, R-MD-095, R-MD-096, R-MD-099, R-MD-103, R-MD-105, R-MD-106, R-MD-107, R-MD-108, R-MD-110, R-MD-118, R-TM-026, R-TM-042, R-WO-072, R-WO-073, R-WO-074, R-WO-081

## Independent recommendations

Retrospective assessment of the original criteria. The role labels identify historical reports and the gate verifier. A pass means the retained source supports the stated criterion within its tested scope. The mapping creates no signature, new reviewer statement, owner acceptance or integration authority.

The original handoff commit was unavailable locally. File digests and Git blob identities for the retained source snapshots matched the previous source records. The initial reconciliation and the reviewed ledgers preserve the five criteria. The direct launch was refused. The 57 fresh episodes used isolated fixtures, 44 with the mission candidate code, eight with its comparison base and five with an earlier writer. Their input commits differ from the source revisions. The original 19 inaccessible receipts remain unverified.

See [bindings](owner_status.json) and [reports](owner_history.json).

### Qualified · Mission summaries, worker measurements and model errors

Decide each qualified criterion separately. Preserve its stated limits.

#### R-MD-086 · Rebuild mission availability, weighted loss and observed recovery from raw events

| Decision evidence | Record |
| --- | --- |
| Original requirement | - mission availability/loss/recovery; |
| Original criterion | A timed interruption/recovery sequence reproduces independent calculations, including censored restoration. |
| Head | 0f3997c4408c100d00dc6de90ea6a595bdb2fa2b |
| Base | 337b6aef650583fbf85f450a331e83ec8fcb8416 |
| Tree | 3dea829c8f34f64232dcf767709cb1cf547c4e08 |
| Positive | `tests/scenario/test_native_mission_summary.py::test_mission_fields_match_timed_outages` Checks intervals, weighted loss, recovery counts, both physical summary formats and byte-identical regeneration from raw events. |
| Negative | `tests/scenario/test_native_mission_summary.py::test_physical_mission_peers_reject_changed_source_events` Refuses a missing event, incorrect time, foreign source and changed weight before producing a new summary. |
| Compatibility | `tests/scenario/test_mission_recovery.py::test_recovery_option_preserves_the_legacy_unguarded_report` An unguarded legacy run retains its existing report with the optional reader. |
| Evidence | The nine-tick static fixture recorded two and four unavailable ticks. This gives 12 of 18 available function-ticks and weighted loss 3/9. Only the interval from tick 1 to 3 was a completed recovery. Both outages starting at tick 7 remained right-censored. The candidate reader reproduced 93 earlier reports byte for byte. The new fixture replay confirmed 12 available function-ticks of 18, one two-tick recovery and two right-censored intervals. The behavior review passed for bounded engineering delivery. Compatibility supported incremental technical integration. This retrospective recommendation falls outside the original fifteen recommendations. All ten local commands returned zero. The full suite had 1,260 passes and one skip. The boundary suite had 49 passes and the same Windows directory-symlink privilege skip. The dependency audit excluded the editable project. |
| Limitations | These are binary mission observations under the supplied diagnostic weights and horizon. Graded degradation, causal claims, broader regimes and scientific weight selection remain separate. A later review could not read 16 launch receipts and three instrumented worker receipts. The retained outputs support the historical observations. Current receipt custody remains unverified. The direct launch was refused. Fresh checks used isolated fixtures. |
| Behavior | pass · Independent behavior review (0f3997c4) · 13f8bd6ba28c0cf5dc3f8b8fd6ec9cba8bd3966460af4cfa699328c907bcbdd5 Passed for bounded incremental engineering delivery. |
| Compatibility | pass · Independent compatibility review (0f3997c4) · 190a5eacef3a948f659ed7dcd11d2ce136186329fd905de697ca2e5f5421202b Supports incremental technical integration within the tested diagnostic scope. |
| Validation | pass · Local gate verification (0f3997c4) · 47faa47283519b8a2a463b655ba4c01932bb93241312db1ab0adc6ccda168e63 All ten local gate commands returned zero. The Windows directory-symlink privilege case was skipped. |
| Recommendation | Accept. The timed fixture, observed zero-duration return, unknown endpoints and unmodeled control distinguish recovery from exposure under censoring. Both native summary formats regenerate from raw events. |
| Accept | Recognizes the episode-summary field under its original timed-recovery criterion. Other mission metrics and methodological decisions retain their scope. |
| Defer | Leaves the episode-summary row partial. Timed and censored examples remain documented. |

#### R-MD-093 · Reconcile episode burden with simulated events and measured worker resources

| Decision evidence | Record |
| --- | --- |
| Original requirement | - operational burden; |
| Original criterion | Independent counts and timing samples match the source record and unavailable process measurements stay null. |
| Head | 0f3997c4408c100d00dc6de90ea6a595bdb2fa2b |
| Base | 337b6aef650583fbf85f450a331e83ec8fcb8416 |
| Tree | 3dea829c8f34f64232dcf767709cb1cf547c4e08 |
| Positive | `tests/scenario/test_native_burden_summary.py::test_native_operational_burden_matches_original_observations` Matches actual submissions, probes and waits to raw observations and regenerates both summary formats. `tests/scenario/test_native_process_summary.py::test_native_process_peers_and_normalized_repeats` Checks the worker sample digest, preceding raw row, CSV and Parquet, unavailable shared measurements and repeat identities. |
| Negative | `tests/scenario/test_native_process_summary.py::test_parent_requires_independently_transported_sample_digest` A missing or wrong digest leaves FAILED without a receipt despite completed-looking summary files. |
| Compatibility | `tests/scenario/test_operational_burden.py::test_retained_worker_samples_have_identical_pinned_and_single_projections` Matches the single, planned and registered views of the original worker sample. |
| Evidence | The coordinated fixture had two offers, one submission and one resolved request from tick 3 to tick 5. Four decision samples per dedicated test worker agreed with the independent clock bounds. Missing and incorrect transported sample digests withheld completed measures. The candidate reader reproduced seven earlier process reports. Four new dedicated test workers supplied 44 independently bounded CPU readings and six peak readings. Two injected failures kept the corresponding peaks null. The behavior review passed for bounded engineering delivery. Compatibility supported incremental technical integration. This retrospective recommendation falls outside the original fifteen recommendations. All ten local commands returned zero. The full suite had 1,260 passes and one skip. The boundary suite had 49 passes and the same Windows directory-symlink privilege skip. The dependency audit excluded the editable project. |
| Limitations | The native CPU interval starts after input validation and ends before the terminal event. Peak memory covers the dedicated worker lifetime to that sample. The later resource record can expose a labeled shared-process clock through summary generation. That value cannot supply dedicated CPU. Zero at clock resolution differs from unavailable data. No workload comparison, broader processing-time metric or cross-platform claim. A later review could not read 16 launch receipts and three instrumented worker receipts. The retained outputs support the historical observations. Current receipt custody remains unverified. The direct launch was refused. Fresh checks used isolated fixtures. |
| Behavior | pass · Independent behavior review (0f3997c4) · 13f8bd6ba28c0cf5dc3f8b8fd6ec9cba8bd3966460af4cfa699328c907bcbdd5 Passed for bounded incremental engineering delivery. |
| Compatibility | pass · Independent compatibility review (0f3997c4) · 190a5eacef3a948f659ed7dcd11d2ce136186329fd905de697ca2e5f5421202b Supports incremental technical integration within the tested diagnostic scope. |
| Validation | pass · Local gate verification (0f3997c4) · 47faa47283519b8a2a463b655ba4c01932bb93241312db1ab0adc6ccda168e63 All ten local gate commands returned zero. The Windows directory-symlink privilege case was skipped. |
| Recommendation | Accept. Source counts, simulated waits, independently observed worker timings and missing-value cases satisfy the original episode-summary criterion. The raw stream regenerates the native observation. Later resource readings retain their own identity. |
| Accept | Recognizes this episode-summary field without adopting broader processing-time, platform or performance conclusions. |
| Defer | Leaves the burden field partial. The separate process windows and unavailable readings remain documented. |

#### R-EC-095 · Reject malformed mission studies and expose the effects of permitted model errors

| Decision evidence | Record |
| --- | --- |
| Original requirement | - corrupted mission data; |
| Original criterion | Retain rejection or bounded fail-closed behavior for malformed input and visible consequences for allowed model-error inputs. |
| Head | 0f3997c4408c100d00dc6de90ea6a595bdb2fa2b |
| Base | 337b6aef650583fbf85f450a331e83ec8fcb8416 |
| Tree | 3dea829c8f34f64232dcf767709cb1cf547c4e08 |
| Positive | `tests/scenario/test_mission_model_error.py::test_model_variants_preserve_the_verified_reference_episode` Two conditions retain the original trajectory and show the consequences of four dependency and weight variants. |
| Negative | `tests/scenario/test_mission_model_error.py::test_malformed_model_study_refused_before_allocation` Invalid edges, weights and empty changes are rejected. A mismatched scenario digest returns a public refusal before allocation. |
| Compatibility | `tests/scenario/test_mission_model_error.py::test_model_variants_preserve_the_verified_reference_episode` The paired ordinary control has no sensitivity projection. Its mission measurements and recorded simulation events agree with the enrolled condition. |
| Evidence | Static reference loss was 1/3. The four variants yielded 2/9, 5/18, 7/18 and 1/3. The last hid two unavailable ticks for mission A despite equal total loss. The corroborated reference was 2/9, with alternatives 2/9, 1/9, 1/3 and 1/3. Both register views withheld results for failed and incomplete attempts. Five earlier model reports reproduced byte for byte. Fresh fixtures rejected 15 malformed study or source cases and ten invalid scenarios without the study before allocation. All eight signed changes matched exact arithmetic. The behavior review passed for bounded engineering delivery. Compatibility supported incremental technical integration. This retrospective recommendation falls outside the original fifteen recommendations. All ten local commands returned zero. The full suite had 1,260 passes and one skip. The boundary suite had 49 passes and the same Windows directory-symlink privilege skip. The dependency audit excluded the editable project. |
| Limitations | The evaluator changes declared dependencies and criticality on a fixed synthetic trajectory. Effects on defender behavior, policy changes, real-world distributions and broader sensitivity criteria remain separate. A later review could not read 16 launch receipts and three instrumented worker receipts. The retained outputs support the historical observations. Current receipt custody remains unverified. The direct launch was refused. Fresh checks used isolated fixtures. |
| Behavior | pass · Independent behavior review (0f3997c4) · 13f8bd6ba28c0cf5dc3f8b8fd6ec9cba8bd3966460af4cfa699328c907bcbdd5 Passed for bounded incremental engineering delivery. |
| Compatibility | pass · Independent compatibility review (0f3997c4) · 190a5eacef3a948f659ed7dcd11d2ce136186329fd905de697ca2e5f5421202b Supports incremental technical integration within the tested diagnostic scope. |
| Validation | pass · Local gate verification (0f3997c4) · 47faa47283519b8a2a463b655ba4c01932bb93241312db1ab0adc6ccda168e63 All ten local gate commands returned zero. The Windows directory-symlink privilege case was skipped. |
| Recommendation | Accept. The candidate shows public refusal for malformed input and visible, independently reconstructed consequences of allowed input errors, including an aggregate tie. The architecture repair preserved the reference. |
| Accept | Recognizes the mandatory corrupted-data control under its original criterion. No separate robustness requirement or method is adopted. |
| Defer | Keeps the negative-control row open with its tested refusal and sensitivity witnesses preserved. |

### Routine · Raw event identity and replay

One proposed owner decision covers the following criteria.

#### R-MD-076 · Bind each versioned event to its exact canonical configuration

| Decision evidence | Record |
| --- | --- |
| Original requirement | \| `configuration_hash` \| SHA-256 \| Exact canonical configuration \| |
| Original criterion | WP12 verifies v1 replay, exact canonical digest identity and the new field on both JSONL and Parquet, or records an author-approved equivalence identifying MD-076. |
| Head | e054898c35d71099d4cd77b1160b711c12371eaf |
| Base | 27de5456e15772d705505bee366fcc626ae0d3f5 |
| Tree | e4b8cc541c0884fe310e7e1eb05af382861a2afb |
| Positive | `tests/scenario/test_raw_event_provenance.py::test_diagnostic_reconstructs_every_event` Three governed cases compare both event digests to SHA-256 of the actual canonical bytes and compare JSONL row content with Parquet. Replay regenerates the native summary. |
| Negative | `tests/scenario/test_raw_event_provenance.py::test_refreshed_peers_cannot_substitute_provenance` Rejects a replaced digest, a schema upgrade or downgrade, and a changed format after checksums are refreshed. |
| Compatibility | `tests/unit/test_diagnostic_records.py::test_wire_models_match_v1_artifacts` Validates the original event keys and canonical raw rows, summary and manifest. |
| Evidence | Four opted-in runs supplied 100 events. Every row carried the exact canonical digest. An additional 23-row standard run preserved the original schema. The later integrated reader reproduced both summary formats from an original provenance run. The archive recheck matched 100 extended rows and 23 legacy rows to their Parquet peers. All five completion receipts matched the recorded digests. The historical reviews passed for event behavior and compatibility. The criterion recommendation is retrospective. All ten local commands returned zero. The full suite had 968 passes and one skip. The boundary suite had 49 passes and the same Windows directory-symlink privilege skip. The dependency audit excluded the editable project. |
| Limitations | The configuration_hash field applies to the governed provenance_v1 selector. The default v1 wire retains config_hash. No field equivalence or change to legacy callers is needed. The first review probe failed in setup. A corrected environment setting preserved the assertions and the repeat passed. Independent reviewers designed and judged the probes, which a local runner executed. |
| Behavior | pass · Independent behavior review (e054898c) · 53687df69f929eb7ec8f21e5f0ac546ff929e4ad55695ae3df6de84ffcec49b2 Explicit pass for the reviewed event behavior after a fixture correction. |
| Compatibility | pass · Independent compatibility review (e054898c) · 693640c3ba989d25e0f36ae7116a6621aa345f9b94b2dfaac666ce17c35a5d0c Explicit pass for legacy calls, replay and regeneration. |
| Validation | pass · Local gate verification (e054898c) · b59773153525d81ddee9ccd1daeceeabce4b1d278a7c35a77d3311f8b394ecd2 All ten local gate commands returned zero. The Windows directory-symlink privilege case was skipped. |
| Recommendation | Accept. The explicit field, canonical identity and v1 replay satisfy the direct route in WP12. No equivalence decision is invoked. |
| Accept | Recognizes the tested raw-field contract and preserves the existing default schema. |
| Defer | Leaves the raw configuration identity row partial despite direct verification on both formats. |

#### R-MD-079 · Record wall-clock emission time without changing deterministic replay

| Decision evidence | Record |
| --- | --- |
| Original requirement | \| `created_at` \| timestamp \| Wall-clock provenance; excluded from semantic hash where appropriate \| |
| Original criterion | A changed wall timestamp affects physical provenance as specified while semantic replay remains stable. |
| Head | e054898c35d71099d4cd77b1160b711c12371eaf |
| Base | 27de5456e15772d705505bee366fcc626ae0d3f5 |
| Tree | e4b8cc541c0884fe310e7e1eb05af382861a2afb |
| Positive | `tests/unit/test_diagnostic_records.py::test_created_at_changes_only_physical_event_identity` A controlled clock changes both physical files for the same run ID and event while preserving the raw semantic hash. |
| Negative | `tests/scenario/test_raw_event_provenance.py::test_refreshed_peers_cannot_substitute_provenance` An in-window edit retains semantic content but breaks receipt verification. Out-of-window, noncanonical and oversized timestamps fail. |
| Compatibility | `tests/unit/test_diagnostic_records.py::test_wire_models_match_v1_artifacts` The original wire retains its exact event field set. |
| Evidence | All 100 opted-in timestamps were canonical UTC within the run interval. Two mission runs with identical configuration had distinct physical digests and equal raw and summary semantic hashes. The controlled clock test independently isolates time from run identity. A one-microsecond overrun failed content verification. Changing time within the interval still invalidated the original receipt. Six earlier archives verified against their own producers. The historical reviews passed for event behavior and compatibility. The criterion recommendation is retrospective. All ten local commands returned zero. The full suite had 968 passes and one skip. The boundary suite had 49 passes and the same Windows directory-symlink privilege skip. The dependency audit excluded the editable project. |
| Limitations | The governed provenance_v1 timestamp is a cooperative local clock. Sequence and simulated tick retain ordering authority. No clock calibration, external timestamping or historical backfill is claimed. The first review probe failed in setup. A corrected environment setting preserved the assertions and the repeat passed. Independent reviewers designed and judged the probes, which a local runner executed. |
| Behavior | pass · Independent behavior review (e054898c) · 53687df69f929eb7ec8f21e5f0ac546ff929e4ad55695ae3df6de84ffcec49b2 Explicit pass for the reviewed event behavior after a fixture correction. |
| Compatibility | pass · Independent compatibility review (e054898c) · 693640c3ba989d25e0f36ae7116a6621aa345f9b94b2dfaac666ce17c35a5d0c Explicit pass for legacy calls, replay and regeneration. |
| Validation | pass · Local gate verification (e054898c) · b59773153525d81ddee9ccd1daeceeabce4b1d278a7c35a77d3311f8b394ecd2 All ten local gate commands returned zero. The Windows directory-symlink privilege case was skipped. |
| Recommendation | Accept. The controlled-clock comparison distinguishes physical identity from semantic replay. The negative cases separately establish the receipt boundary. |
| Accept | Recognizes the tested physical and semantic treatment of emitted time. |
| Defer | Leaves timestamp handling partial. The controlled-clock and receipt evidence remain available for reconsideration. |

### Documentation clarification

The [fourteen-decision audit](../docs/work_orders/ACCEPTANCE_INTEGRITY.md)
confirmed the original R-FM-023 criterion and the two separate disposition and
criterion fields. The R-MD-082 clarification preserves scenario and condition.
The integrated roster stays unchanged. This checkout includes the separate
clarification at `2ad1d09dff16` and eight direct test references.

## Engineering follow-up

**Technically implemented, awaiting verification** · R-EC-097, R-EC-099

This field marks a bounded implementation with a traceable revision and
outstanding criterion checks. It conveys no review verdict. Remaining
partial and open items stay with engineering.

[Download the full CSV](ACCEPTANCE_QUEUE.csv). Each governed row appears
once, with its source unit and original criterion. The CSV also carries 119
draft methods and three explicitly deferred items outside the governed totals.
Use the [source ledger](REMAINING_SCOPE_RECONCILIATION.csv) for the original
wording, remaining behavior and dependencies. The formal ledger state stays
separate from the dated engineering classification. Standing controls, technical
dependencies, owner blocks and scientific reservations can overlap other states.

Generated by `python tools/owner_queue.py --write`. Verify with `--check`.
