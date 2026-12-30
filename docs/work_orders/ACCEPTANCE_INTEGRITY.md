# December 22, 2026 · Audit of the fourteen December 1 decisions

The original reconciliation at `d70510d8abb27d6d9729c402f06b0e69bc33c9f3`
defines the acceptance criteria. Compare it to the reviewed implementation
`0f3997c4408c100d00dc6de90ea6a595bdb2fa2b`, the pre-decision tree at
`b409c1d94167f24d90eb00aac3bb516d14b69fa2`, the [original entry](https://github.com/mthiessmeier/pacd-simulation/commit/94e42a536ab4b27669e6a3ae24a580227849ea32),
the [corrected entry](https://github.com/mthiessmeier/pacd-simulation/commit/548f7b52cb104412f8f9e76d65b278fd74dc5288)
and [integrated tree](https://github.com/mthiessmeier/pacd-simulation/commit/0364cb5a715922382f104030daa3042ba108a02f).
The integrated tree equals the corrected tree. Count each of the fourteen
decisions once. This audit covers CPU-only synthetic `NON_REPORTABLE_DIAGNOSTIC`
engineering.

## Findings

**R-FM-023 · False positive.** The [ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv)
uses `remaining_acceptance` for the disposition. Its independent
`acceptance_criteria` field still reads “A matched timeout/retry fixture retains
both invocation IDs and proves the same limits applied to both conditions.”
The dedicated worker fixture checks both timed-out originals and two separate
successful retries. Changing one parent's bound limit disqualifies its
lineage. The other condition stays observable. No per-stage resource
equivalence is inferred. A separate parser probe allowed unequal retry links
outside this fixture. This limits broader fairness claims. It does not change
the original matched-fixture result.

**R-MD-082 · Incomplete description.** The original criterion reads “A valid
run for another condition or scenario cannot release a measurement for this
cell.” It is intact in the ledger and the [decision table](../../status/DECISIONS.md).
The December 22 clarification supplies the missing scenario dimension in the
limitation. Positive controls show that the intended cell retains a measurement.
The independent review reran 84 distinct cited cases and five supplementary
checks on the integrated tree. In separate scenario and condition checks,
three intact donor substitutions per plan withheld measurements. The donor
remained eligible in its own cell. The unissued slot remained incomplete.
A fabricated digest alone cannot demonstrate this distinction.

All 558 source texts and criteria matched. The reviewed test names and sources
are traceable to the implementation revision. Eight direct file links were
missing from six ledger rows. The underlying cases were already referenced
through the review records. No cases or decisions were removed.

| Requirement | What the check preserves | Additional direct test files |
| --- | --- | --- |
| R-FM-023 | Common limits, attempts and lineage | Already linked |
| R-MD-070 | Scenario identity | Already linked |
| R-MD-071 | Condition identity under equal seed and event count | Already linked |
| R-MD-075 | Action-chain attribution on policy mismatch | Already linked |
| R-MD-081 | Distinct occurrences despite equivalent semantic content | test_diagnostic_replay.py, test_native_process_summary.py |
| R-MD-082 | Both enrolled scenario and condition | test_definition_events.py, test_identified_summary.py |
| R-MD-087 | Pending review, denial and prohibition remain distinct | Already linked |
| R-MD-088 | Verification or explicit absence for each execution | test_native_execution_summary.py |
| R-MD-090 | Benign control and observed mission harm | test_native_control_summary.py |
| R-MD-094 | Raw peer agreement and substitution detection | test_identified_summary.py |
| R-MD-095 | Independent summary digest and edit detection | Already linked |
| R-MD-096 | Correct producer revision | test_producer_checkout.py |
| R-MD-103 | Metric identity and mixed-version withholding | Already linked |
| R-MD-107 | Unit witness and revision identity, including adverse outcomes | Already linked |

## Reproduce

Use a clean approved checkout with the complete Git history, the frozen
environment and fresh disposable workspace scratch. Run this read-only
comparison from the repository root. It preserves exact CSV field contents.

```python
import csv
import io
import subprocess

path = "status/REMAINING_SCOPE_RECONCILIATION.csv"


def rows(ref):
    raw = subprocess.check_output(["git", "show", ref + ":" + path])
    records = list(csv.DictReader(io.StringIO(raw.decode(), newline=""), strict=True))
    result = {r["source_unit_id"]: r for r in records}
    assert len(result) == len(records) == 558
    return result


base = rows("d70510d8")
for ref in ("0f3997c4", "b409c1d9", "94e42a53", "548f7b52", "0364cb5a", "HEAD"):
    current = rows(ref)
    assert current.keys() == base.keys()
    for key in base:
        for column in ("original_text", "requirement_id", "acceptance_criteria"):
            assert current[key][column] == base[key][column], (ref, key, column)
    for key in ("FM-023", "MD-082"):
        print(ref, key, current[key]["remaining_acceptance"], current[key]["acceptance_criteria"])
```

The following focused suite passed all 62 cases at `0364cb5a`. Use a new
temporary path. Never point pytest at a retained directory.

```powershell
if (Test-Path -LiteralPath $Fresh) { throw 'Use a fresh workspace scratch directory' }
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --basetemp $Fresh -v `
  tests/scenario/test_worker_policy.py tests/scenario/test_retry_lineage.py `
  tests/scenario/test_episode_provenance.py tests/scenario/test_definition_events.py `
  tests/scenario/test_identified_summary.py tests/scenario/test_comparison_plan.py `
  tests/scenario/test_registered_metrics.py tests/negative/test_invocation_receipts.py
```

Retain the earlier adverse outcomes, including the original R-MD-109 failure
without a receipt. R-MD-084 has an approved interpretation and remains open
for formal acceptance. R-EC-061 remains draft. This review authorizes no
scientific protocol, reportable run or integration.
