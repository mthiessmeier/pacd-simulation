# Raw reconstruction and verified completion

[R-MD-097](../../status/REMAINING_SCOPE_RECONCILIATION.csv) requires the flat
episode summaries to regenerate from raw events alone. Under the R-MD-084
interpretation, `EVENT_CHAIN_COMPLETED` records the worker's terminal event.
The parent can still fail after both summary files have been written.
Only successful verification of the attempt, its receipt and the applicable
evidence permits release of completed-only measurements.

## Reproduce the check

Use a fresh temporary directory under the approved workspace and the frozen
environment. Run the [matrix](../../tests/reproducibility/test_raw_completion_matrix.py)
from the checkout root. Set `$Fresh` to an unused path before running pytest,
which clears an existing base directory.

```powershell
if (Test-Path -LiteralPath $Fresh) { throw 'Choose an unused temporary path' }
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --basetemp $Fresh -vv tests/reproducibility/test_raw_completion_matrix.py
```

Each case uses local synthetic `NON_REPORTABLE_DIAGNOSTIC` inputs. Two slots
in a pinned plan have the same settings and seed and distinct invocation IDs.
The first invocation raises an exception after writing its manifest. The
second finishes and obtains a receipt. The test reads the second slot with
the receipt withheld and with its summary digest changed, then restores the
original.

| Raw event format | CSV and Parquet summary format |
| --- | --- |
| Legacy, `provenance_v1`, `attributed_v1`, `definition_ids_v1` | Legacy |
| `episode_ids_v1` | `episode_identity_v1` |
| `episode_accounting_v1`, `episode_occurrence_v1` | `episode_accounting_v1` |
| `episode_execution_v1`, `episode_controls_v1`, `episode_burden_v1`, `episode_process_v1`, `episode_mission_v1`, `episode_calibration_v1`, `episode_sensing_evidence_v1` | Same name as the selected raw format |

The case list covers each declared format once. Multiple metric profiles may
select the same format. The process case enrolls two matched pairs and runs
the independent role in each pair. The other two slots remain unlaunched.
The shared test process preserves unavailable dedicated CPU and memory
readings.

## What to inspect

1. Each reconstruction starts with a copy of only `events.parquet` in an
   empty directory. `summarize_raw_events` writes new CSV and Parquet files.
   The separately decoded JSONL rows must yield the same typed row.
   Both regenerated files must match the originals byte for byte.
2. Check the raw and summary semantic hashes against the retained manifest.
   The test independently projects the typed summary before hashing it.
   Occurrence identifiers and the self-digest stay out of that projection.
   The process profile keeps the instrument and sampling windows in the
   projection and the full observation in both physical summaries.
3. Inspect `metrics RUN` and `metrics --plan … --plan-sha256 … --terminal-evidence`.
   The failed slot retains its terminal marker and has no completed metrics.
   The completion count falls from one to zero while the second receipt is
   missing or invalid. The denominator stays at four for the process case
   and two for every other case. Restoring the original receipt must
   reproduce the original report.
4. The occurrence case also tries to rebuild summaries from another
   invocation against the original file digests. A mismatch must prevent
   output creation. Substituting each raw or derived file with a semantically
   equal file from the other invocation must also prevent release through
   the original receipt. The test checks the identities, modification times
   and SHA-256 of all four retained files.

Standalone reconstruction demonstrates internal consistency. It cannot
authenticate a historical producer. Keep the original records, receipt and
[provenance checks](RAW_EVENT_PROVENANCE.md) for that purpose. This diagnostic
does not dispose of an earlier failure or close either requirement.
