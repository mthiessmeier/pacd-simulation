# R-MD-109 · Recover the applicable limitations of a diagnostic run

The owner authorized this pilot, the local execution harness and both independent reviews. Budget two to four hours for the pilot. The acceptance criterion is that a reviewer can recover the applicable fixture, verification, model and missingness limitations from observed provenance and detect modification. Source MD-109, WP12/WP15. The [phase schedule](../AUTONOMOUS_PHASES.md) holds the standing rules.

1. Pin the accepted writer/reader and legacy fixtures. Record one opted-in synthetic identity fixture without a mission time series and one with bounded binary mission availability. Record expected distinctions before running.
2. Bind a versioned limitation profile in controlled configuration. Type the manifest representation, preserve omission and prior canonical hashes. Reject unknown or explicit-null fields, incompatible profiles and duplicate or missing limitations.
3. Produce and verify through the ordinary diagnostic and verify commands. Use the governed scenario, independently checked replay and existing receipt bindings. Challenge substituted, removed or transplanted limitations even after recomputing ordinary checksums. Preserve failed/incomplete attempt semantics. Keep a legacy repeat.
4. Run focused tests, public diagnostic cases, archived v1 replay and the full phase gates. Record expected and observed outcomes, config/seed identities and failures in the bounded local evidence packet. Make small commits and continue without a milestone approval.
5. A fresh behavior reviewer checks the controlling source, observed records, assumptions and safety. A fresh compatibility reviewer checks legacy wire formats, configuration hashes, supported scenarios and public interfaces. Remediate and obtain both reviews against the final commit. A running clock cannot waive an obligation.

Scope covers opt-in development diagnostics and legacy compatibility. Retain the ledger status until the recorded criterion has independent evidence. Do not use missing coverage as a measured zero. Preserve the existing local cooperative verification assurance and non-reportable classification.

## Reproduce the two cases

In the candidate's frozen project environment run these commands from its root. Each launch generates a distinct run ID and invocation. Use each returned run_dir with the existing verify command.

```powershell
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_limitations_identity.yaml --baseline configs/defenders/diagnostic_baseline.yaml --seed 424242
pacd-sim diagnostic --scenario configs/scenarios/diagnostic_limitations_mission.yaml --baseline configs/defenders/static_review.yaml --seed 424242
pacd-sim verify <run_dir>
```

For a verified completed run the manifest and verification result both contain `limitations`. Read its run_id and config_hash together. The identity fixture models scripted synthetic state and supplies no mission-availability timeline. The guarded fixture models binary dependency availability over a finite simulated horizon. Observations beyond that horizon and real-world magnitude of harm are unavailable. Both use local cooperative content, path and receipt binding. A failed or incomplete attempt cannot supply a verified completed-run limitation record. Legacy inputs omit the profile and keep their wire form.
