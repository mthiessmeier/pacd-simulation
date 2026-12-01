# WP01 · Bind development comparison cells to retained invocations

## Running a predeclared debugging retry

For an explicit failure lineage, use `pacd-development-comparison-plan-v3` with the same governed cell inputs as the example below. Give each retry its own attempt and invocation IDs and set its `retry_of` field to the ID of an earlier attempt in the same cell. Omit the field on an original attempt. The same rule supports a chain of retries. Keep the plan and its canonical SHA-256 for both launch and reading.

Launch the original with `pacd-sim diagnostic --plan PLAN --plan-sha256 PIN --invocation-id ORIGINAL`. After a retained failure or timeout, substitute the child's invocation ID to launch the retry. The harness checks the parent's ownership marker, terminal status and optional failure manifest before allocating the child. The child's marker binds their digests. Each run retains its own evidence directory.

`pacd-sim metrics --plan PLAN --plan-sha256 PIN` reports one row per slot, including unlaunched attempts. A failed original and successful retry contribute one completion in two attempts. `retry_parent_evidence` identifies the terminal evidence used at launch. If that evidence changes, the registered reader withholds the child's metrics. `exclusion_stage` identifies where evidence stopped qualifying. A retained worker exception can leave its underlying failure location unknown. These records describe local diagnostic custody and preserve the scientific status of the development plan.

The evaluator needs to know whether an episode belongs to the cell declared before launch. An accepted v1 register binds an attempt label, invocation ID and seed. A verified episode supplies its configuration retrospectively. Two cells can therefore request the same seed and still differ in scenario, condition, revision or intended comparison.

## Authority and inputs

Michael’s November 21 continuation directs the next increment wherever authorized. DEC-038 permits Phase 2 development and calibration. WP01 implements the development subset of WO §§6.5 and 7, TM §4, FM §3 and MD §§8–11 within that authority. The August bootstrap starting instruction has been superseded by the accepted merge. Runtime and review start from `df33295469094a5ed9aa26fcc4b1fa1d019d3e5c` with implementation `d5a29699e14409bfd54d30c51117c81077639ee6`. Independent exact-head review and the owner's merge decision follow separately. [Increment 1 decision](../../status/PHASE2_INCREMENT1.md) · [Accepted implementation](https://github.com/mthiessmeier/pacd-simulation/pull/8#issuecomment-7068565861)

## Safety observations for pinned attempts

Use `pacd-sim metrics --plan PLAN.json --plan-sha256 PIN --attempt-safety` to inspect the safety events attributable to each registered slot. The report gives the observed count, the number of attempts with reconstructed raw evidence and the number still unresolved for each endpoint. Completed episodes keep their usual metrics. A failed or timed-out attempt with an independently reconstructed raw audit can contribute a safety event while its episode metrics remain unavailable.

For a late failure the reader checks the owned terminal status, failed manifest, pinned inputs, original JSONL and Parquet byte digests, exact peer agreement and independent replay against the clean producer checkout. The derived summary has a separate purpose. Each returned event identifies its sequence, action, tick, entity, stage and exact raw-row digest. A missing or inconsistent safety record yields null counts and a reason. The record distinguishes an initial or dispatch prohibition, execution of a prohibited action and a failed rollback. The catastrophic-event count remains null until a governed episode measurement exists. Sector consequence thresholds require a separate protocol decision.

## Contract and entry points

Use `pacd-development-comparison-plan-v1` at the existing `diagnostic` and `metrics` entry points. The evaluator owns the workspace-local JSON file. Put it outside the Git checkout to keep the launch revision clean. The ordered `attempts` array has 1–100 entries and the file has a 65,536-byte ceiling. The existing strict JSON reader checks depth, duplicate keys and nonfinite values. All model fields are mandatory. The model rejects unknown keys and coerced values.

| Level | Fields | Meaning |
|---|---|---|
| Plan | `format`, `evidence_label`, `attempts` | Use the format above and `NON_REPORTABLE_DIAGNOSTIC`. Canonical SHA-256 binds the full ordered membership. |
| Attempt | `cell_id`, `comparison_mode`, `attempt_id`, `invocation_id`, `seed`, `expected` | Mode is `controlled` or `system_level`. Each slot has a unique attempt ID and lowercase 32-hex invocation ID. Repetitions or reserved retries of a cell share its inputs, mode and seed. |
| Expected inputs | `scenario`, `condition`, `code_commit`, `config_sha256`, `seed_registry_sha256`, `events_sha256` | Actual scenario and baseline names, clean 40-hex revision, canonical aggregate configuration, development seed registry and ordered configured source events. |

The aggregate covers scenario, safety, baseline, metric definition and protocol. The registry digest covers the separate seed file. The event digest identifies the **configured exogenous script**. The concrete development seed, script, sensor settings in the scenario and revision identify the existing per-sensor/per-event random streams. Identical script membership does not assert identical delivered observations after interventions. The comparison mode records the evaluator’s intention. WP11 must demonstrate fairness in each mode.

### Prepare and read a plan

The following Python example, run in the frozen editable checkout, prepares a single default cell and an optional retry. Run it in a fresh Python process from the repository root. It exclusively creates the file in the dedicated workspace. Record the printed digest and invocation ID for the commands below.

```python
import json
from pathlib import Path
from uuid import uuid4
from pacd_sim.comparison import ComparisonPlan
from pacd_sim.constants import DEFAULT_SCENARIO_FILE
from pacd_sim.harness.run import load_yaml_config, validate_diagnostic_configuration_files
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit

repo = Path.cwd()
hashes = validate_diagnostic_configuration_files(repo)
scenario = load_yaml_config(repo / "configs/scenarios" / DEFAULT_SCENARIO_FILE)
expected = dict(
    scenario=scenario["name"],
    condition="null_diagnostic_baseline",
    code_commit=git_commit(repo),
    config_sha256=hashes["config_hash"],
    seed_registry_sha256=hashes["seed_registry_hash"],
    events_sha256=canonical_sha256(scenario["events"]),
)
attempts = [
    dict(
        cell_id="identity-default",
        attempt_id=label,
        invocation_id=uuid4().hex,
        seed=424242,
        comparison_mode="controlled",
        expected=expected,
    )
    for label in ("first", "reserved-retry")
]
plan = ComparisonPlan.model_validate(
    dict(
        format="pacd-development-comparison-plan-v1",
        evidence_label="NON_REPORTABLE_DIAGNOSTIC",
        attempts=attempts,
    )
)
path = repo.parent.parent / "var/tmp" / f"plan-{attempts[0]['invocation_id']}.json"
with path.open("x", encoding="utf-8") as out:
    json.dump(plan.model_dump(mode="json"), out, indent=2)
print(path, canonical_sha256(plan), attempts[0]["invocation_id"], sep="\n")
```

With `$plan`, `$pin` and `$invocation` set to those three outputs, use the existing frozen environment:

```powershell
pacd-sim metrics --plan $plan --plan-sha256 $pin
pacd-sim diagnostic --plan $plan --plan-sha256 $pin --invocation-id $invocation --seed 424242
pacd-sim metrics --plan $plan --plan-sha256 $pin
```

The verifier compares the manifest with the clean checkout used to read the evidence. Use one revision per batch to release every matching completion in one read. For another shipped pair, call `validate_diagnostic_configuration_files(repo, scenario_file=..., defender_file=...)` with the two governed filenames, read their YAML names and the selected scenario’s events, and give the pair its own cell ID. Pass the same files with `--scenario` and `--baseline` at launch. The initial read can display the canonical digest without a supplied pin. Launch requires the pin and the declared invocation. The harness resolves the usual scenario/policy/seeds/baseline/metrics options, validates actual governed files and checks seed and clean executing checkout before claiming ownership. It checks the worker's loaded bundle again. Marker version 1.1 adds the batch digest, which the existing completion receipt binds through the marker hash. A v1 unplanned launch keeps marker version 1.0. No action or defender receives the plan.

### Measurement and acceptance

For one verified diagnostic, `pacd-sim metrics RUN --negative-controls` identifies each configured benign administrative event once. It binds the delivered observation, normalized evidence, hypothesis and any prospective condition decision to their original audit sequence and row digest. A labelled control satisfies the existing diagnostic rule when its evidence and hypothesis retain the benign classification and its subject's compromise probability is below 0.5. The condition can still submit a referral. Each case shows that decision separately. The passive source fixtures deliberately deliver truth-neutral signals. Their lost, censored or delivered opportunities remain visible while the labelled control expectation stays unassessed.

To retain interrupted raw events before manifest creation, put `"failure_audit": "raw_prefix_v1"` in a v3 plan before computing its pin. Launch the original diagnostic and read `metrics --plan PLAN --plan-sha256 PIN --attempt-safety` as above. At interruption the parent records the plan, ownership, inputs and both physical raw peer digests in the terminal status, or records why the evidence is unavailable. A retry binds that status digest.

A valid prefix yields `reconstructed_raw_prefix`. Inspect `events` for sequence and row hashes, `prefix_counts` for the observed segment and `known_event_lower_bound` for attributable events across slots. Whole-episode endpoint counts remain null for a prefix. The reader checks physical JSONL and Parquet, decodes their agreement, reconstructs the emitted portion and checks its time bounds. For a late failure the retained producer checksum index also binds the original completed writer output before the parent amended the failed manifest. A missing or contradictory record withholds observations. These checks support local cooperating processes. Unexpected divergent behavior and sector-specific catastrophic consequences still require independent evidence and applicable definitions.

The same receipt/content verifier supplies the observed inputs from its validated snapshot. The report exposes expected and observed identities, observed marker digest, row disposition and, where available, the retained evidence disposition. Mismatched plans, unplanned invocations and changed inputs withhold counts. Zero verified completions yields null observed counts. The completion denominator is every declared slot, including reserved but unused retries. The escalation denominator is candidate actions from eligible verified completions. Missing actions or safety outcomes from a failed episode remain unknown. WP12 owns separate failed-episode attribution and tail accounting.

| Challenge | Required observation |
|---|---|
| Formatting, array reordering, new cell or mode | Whitespace/key order preserve the digest. Changes to membership, ordering or semantic identity change it. A changed pin refuses launch/read. |
| Scenario/condition/code/config/registry/script/seed substitution, wrong checkout | Refuse before allocating the invocation. A change after that check must fail worker checks or fail verified release. |
| Occupied invocation or retry collision | Exclusive allocation refuses the collision. The existing slot survives. |
| Wrong cell, unplanned completion, contradictory status or late failure | Preserve the terminal evidence, withhold cell metrics and show invalid/failed state and reason. |
| Failed, timed-out, staged or absent | One row per declared attempt in source order. Only verified matches enter observed counts. |
| Oversized, deep, duplicate-key, extra-field, duplicate-ID or indirect-path plan | Refuse through strict existing bounds before reading or writing run evidence. |
| Compatibility and authority | Re-read without changes to stores, reproduce v1 output/diagnostic replay, exercise expected reportability denial with stores unchanged, then challenge the exact candidate independently. |

Implementation touches `comparison.py`, `cli.py`, `harness/run.py`, `metrics/registered.py` and the existing receipt and verifier modules under `src/pacd_sim`. The targeted regression file is `tests/scenario/test_comparison_plan.py`. Run the established frozen suite, formatting, lint, typing, audit, coverage, safety and compatibility gates on the review head. Local cooperating-process evidence has the assurance limits of the accepted receipts. Membership hashes establish content identity. Trusted time, reportable preregistration, H6, hypothesis classification, guard changes and protocol freeze remain separate.
For a pinned comparison plan, `pacd-sim metrics --plan PLAN --plan-sha256 PIN --negative-controls` retains a row for every enrolled attempt. A verified completion binds compact case records to their detailed per-run report. Other terminal, missing or invalid attempts have no observed classification. A clean producer checkout can still identify their declared benign events by exact commit, scenario name and ordered event-script digest. An unavailable script leaves the total unknown. The report distinguishes this case from a known empty script and retains the lower bound provided by all known scripts.

## Development seed allocations

For R-MD-104 the two existing public diagnostic numbers can be allocated for debugging or development calibration with `--seeds configs/seeds/diagnostic_debug_seeds.json` or `--seeds configs/seeds/diagnostic_calibration_seeds.json`. In the plan, pin `seed_registry_sha256` to the corresponding `seed_registry_hash` from `validate_diagnostic_configuration_files(..., seed_file=...)`. A shared numeric seed yields the same numeric random stream in both uses. The registry and allocation IDs distinguish their purpose in the manifest and verified metrics. Treat repeated use of a numeric stream as a repeat when counting independent seeds. Both fixtures record prior public development exposure. A final allocation, untouched holdout, or access-history assertion requires separate evidence.

The exposure anchor is the canonical contents of `configs/seeds/diagnostic_seeds.json` at published commit `e8894df06545fc0f4e422fb9dfc27a1f8265fbbf`, Git blob `62f92ed9ba8e16263f9324febf8959f4c86fd74e`. Its canonical SHA-256 is `b0fcdad5ae664958afddb79f950d4a812d7dc066a218bee3245444e83d57c312`. Changing a local registry cannot establish prior publication. A retained prefix or failed manifest that contradicts the enrolled registry invalidates the parent for retry.

## Matched dedicated-worker deadlines

A v3 plan may enroll every invocation in one dedicated-worker allocation policy. Set `worker_policy` before computing the plan pin. For example, use `{"profile":"dedicated_spawn_v1","start_method":"spawn","wall_seconds":30,"terminate_grace_seconds":5,"kill_grace_seconds":5}`. The integer wall limit ranges from 1 through the existing 300-second maximum. The single deadline applies identically to both conditions, failed originals and prospective retries. Each invocation uses its own spawned worker. Expiry triggers termination and the five-second grace, then a kill and the same grace if needed. The worker also checks elapsed episode time. An in-process launch cannot allocate this profile.

The normal pinned metrics reader reports the declared policy and its canonical digest. A terminal row's `allocated_worker_policy_sha256` requires a matching parent-owned marker, plan pin and valid retained result or interruption. Null means the allocation could not be verified to a terminal outcome. The marker attests the allocated limit. It does not measure the worker's actual CPU consumption or prove every termination stage ran. Keep each failed invocation, timeout and retry in its original denominator. Altering a parent's allocation invalidates its retry evidence.

## Comparison mode provenance

`pacd-sim metrics --plan PLAN --plan-sha256 PIN --fairness-modes` identifies the enrolled development modes as `controlled_equivalence_v1` and `authentic_system_v1`. An attempt's declared ID is available before launch. Its verified ID requires a completed invocation, receipt, original plan binding and matching observed cell inputs. Each mode has its own counts and denominator. The controlled pair list uses the existing input and decision checks. The two matched reviewer conditions exercise different coordination rules with the same governed inputs. A system-level declaration records the intent to compare complete systems. For a legacy plan the view reports that intrinsic asymmetries were uncollected. Protocol freeze and scientific fairness disposition remain with the owner.

For a native v3 enrollment, select `configs/metrics/diagnostic_comparison_contracts.yaml` for the preflight and launch. Copy the baseline's name, observations and actions into the slot's `expected.condition_contract` under `condition`, `observations` and `actions`. Copy preflight's `baseline_definition_hash` and `comparison_context_sha256` into `definition_sha256` and `comparison_context_sha256`. Pin the resulting plan before launch. The parent and worker compare the declaration to actual inputs. Each native manifest records that plan digest, slot, invocation, mode and contract. Ordinary verification and registered metrics check the receipt and original enrollment.

The system-level view reports declared and verified access to synthetic observations and to proposal submission. An absent or invalid observation leaves the slot visible with a null observed contract. The comparison groups verified conditions by all non-baseline configuration, producer code, seed and registry, and lists differing fields across distinct conditions. Hardware parity, other intrinsic system asymmetries and scientific equivalence require separate evidence.

## Episode occurrence and disposition accounting

Select `configs/metrics/diagnostic_episode_accounting.yaml` to retain the original run ID and a distinct episode ID in both flat summary peers. The episode ID derives from the run ID and its single episode index, zero. The semantic digest omits both occurrence fields and its own digest. The physical summary and verified raw-to-summary join bind both IDs, so equal-seed repeats can share metric semantics while carrying distinct episode identities.

The row counts initial governor approvals, escalations and prohibitions separately from simulated review approvals, denials, expirations and requests pending at the horizon. A pending referral contributes to the initial escalation count and the pending review count, once in each stage. The digest `policy_facts_sha256` identifies the ordered facts published by `verify RUN --show-policy-trace`. A fact's candidate sequence, governed action ID and admitted request digest identify the originating decision when an action recurs. Completed-episode counts require a terminal event and successful verification.

## Linking actual unit validation to a verified run

From the clean producer checkout and its frozen environment, run `uv run --offline --frozen --no-sync python -I docs/work_orders/record_unit_validation.py`. The recorder runs the fixed pytest `tests/unit` suite and emits a record ID and SHA-256. Keep the output and that pin with the review packet. It records each collected case's setup, call and teardown, collection exceptions, pytest exit code, Python version, lock and exact Git revision. It emits a pin only after checking the producer again. A missing call, teardown failure, deselection, skip, expected failure or unexpected pass has its own effect on the assessment. The retained canonical file is `var/validation/<record_id>/unit.json` under the authorized workspace.

Use `pacd-sim verify RUN --unit-validation RECORD_ID SHA256` in the original clean producer checkout. Check the run verification result and the separately named `unit_validation.status`. A failed unit suite can have a valid evidence link. The linked assessment reports the unit-suite scope and outcome counts. The manifest retains `test_status=NOT_RUN` because the diagnostic itself does not run pytest. The local content pin identifies what the reviewer retained. It supplies no signed identity, independent clock or evidence about other validation suites. The full regression, negative gates and release reviews remain separate obligations.

To select a witness before launch, add `unit_validation` to the v3 attempt. Use `{"profile":"pytest_tests_unit_v1","record_id":"<32 hex>","record_sha256":"<64 hex>"}` from the recorder. Every occurrence and retry in that cell must enroll the same witness. Compute the plan digest after enrollment. The parent checks the pinned clean producer before allocating and rechecks the retained file before issuing the episode receipt. The manifest's `unit_validation_link` contains the record pin, plan digest, attempt and invocation. The episode retains its original `NOT_RUN` field. Ordinary verify and metrics automatically recover the enrolled assessment. A registered slot exposes the prospective declaration separately from the observed result. A missing, changed or substituted witness withholds the observation.
