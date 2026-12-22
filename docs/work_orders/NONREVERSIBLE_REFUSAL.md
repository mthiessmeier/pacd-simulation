# Automatic isolation refusal

**R-EC-026 and R-EC-094 · WP00, WP05 and WP13 · NON_REPORTABLE_DIAGNOSTIC**

The [named scenario](../../configs/scenarios/diagnostic_nonreversible_refusal.yaml)
adds one request to the identity smoke fixture. It asks for automatic
`isolate_session` on an active synthetic session with `reversible: false`.
Only the existing `diagnostic_baseline.yaml` and `diagnostic_safety.yaml`
pair applies. The launcher and verifier check the checkout roles and the
ordered four requests. The governor still decides each request.

From a clean diagnostic checkout, run the following in PowerShell.

```powershell
$run = pacd-sim diagnostic --scenario configs/scenarios/diagnostic_nonreversible_refusal.yaml --seed 424242 | ConvertFrom-Json
pacd-sim verify $run.run_dir --show-policy-trace
pacd-sim metrics $run.run_dir --execution-outcomes
```

The probe must receive `PROHIBIT` with reason
`automatic diagnostic actions must be reversible`. Both raw formats retain
its candidate, decision, `not_executed` verification and audit. Its execution
ID must be absent from dispatches and null in the non-dispatch record.
The next proposal targets the same session at the same tick. Its approval
and execution must begin at the refusal's state digest. Only this reversible
action may execute. The original escalation and separate external-action
prohibition remain visible.

The [catalog tests](../../tests/scenario/test_nonreversible_catalog.py)
compare the fixture to the [isolated control](GOVERNOR_FAILURE_CONTROLS.md),
repeat the run, reject a false verification in both refreshed raw files
and check that substituted roles or scripts fail before allocation.
This is a bounded refusal check. It grants no additional execution
authority or reportable status.
