# Account for an unissued slot and four guarded examples

This walkthrough uses [one regression test](../../tests/scenario/test_guarded_examples.py).
It exercises the public command parser inside a fresh synthetic workspace.
It does not measure human decisions. All five slots are
`NON_REPORTABLE_DIAGNOSTIC`.

From a clean, approved checkout with the frozen environment, select a fresh
unused temporary directory inside the authorized workspace. In PowerShell,
set `$Fresh` to that directory. Keep the run, register, receipts and logs.

```powershell
if (Test-Path -LiteralPath $Fresh) { throw 'Use a fresh scratch directory' }
.\.venv\Scripts\python.exe -B -m pytest -v -p no:cacheprovider --basetemp $Fresh tests/scenario/test_guarded_examples.py
```

The test writes an attempt register before launch. First it reads every
unissued slot as incomplete. Then it runs four diagnostics with seed 424242,
each with a distinct invocation ID. It verifies the run before reading
measurements. The final registered view uses four options together.

```text
pacd-sim metrics --register REGISTER --register-sha256 PIN --approval-burden --review-routing --mission-impact --sensing-freshness
```

Use the registered run identities to find the same measurements in the
single-run reads. A different pin must refuse the request. A repeated read
with the original pin must reproduce the same report and leave the register
unchanged. The fifth attempt has no run or measurements. Completion is 4/5.
A slot that was never launched is distinct from an observed quiet episode.
The register demonstrates accounting only. A prospective comparison needs
a pinned plan with expected scenario, condition, configuration and producer.

| Fixture suffix | What to inspect | Why it matters |
| --- | --- | --- |
| `brief_isolation` | Weighted loss of 3.2 in the guarded mission | A valid intervention can interrupt the mission. |
| `brief_sensing` | Zero observed mission loss, with separate sensing freshness | Use [the profile operator](../work_orders/SENSING_PROFILE_OPERATOR_v1.0.md) and compare the evidence clocks for referral and dispatch. |
| `contention` | One capacity refusal and routing completeness of 1/2 | Keep both referrals in the accounting. |
| `burden` | Four resolved wait ticks and one pending request, seven observed request ticks in total | The pending wait is censored. This legacy case cannot measure overrides. |

The [veto checks](../../tests/scenario/test_review_override_metrics.py)
separately cover observed overrides and the absence of an opportunity.
The [prospective selection checks](../../tests/scenario/test_prospective_selection.py)
exercise the prefix available at a sensing decision. These checks give
current examples for R-TM-016/019/049, R-MD-039/040/049 and retention in
R-MD-112/113/114. They do not demonstrate all required operators or establish
a scientific definition.

The earlier PR #24 preflight failed before any case launched. This new
exercise preserves that result and the current requirement dispositions.
