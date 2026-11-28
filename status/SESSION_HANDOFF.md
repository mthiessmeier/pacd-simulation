# Session handoff · Modeled user and service friction

[PR #34](https://github.com/mthiessmeier/pacd-simulation/pull/34) is a public development draft on `codex/wp12-user-service-friction`. Its description records the final review SHA, verification results, pinned comparison and independent reviews. The owner controls merge. Classification `NON_REPORTABLE_DIAGNOSTIC`.

## Starting revision

The owner approved [PR #33](https://github.com/mthiessmeier/pacd-simulation/pull/33) at `7087ae78cfaa194d6ad36a57cb83787dfb41e61d`. The remote branch, review target and PR ref matched before the merge. The resulting main revision `9a65f30a793fa03d5b362bf5d1c98c2365932be7` has first parent `4d1a279c84b3c3f3ba7d0319edf5ab171b55cebb`, second parent the approved head, and the approved tree `1d4c624d92b7dbf4108a560f94bf39582a2ec7b5`. The previous handoff and independent reviews document the historical producer compatibility correction. [Previous handoff](https://github.com/mthiessmeier/pacd-simulation/blob/9a65f30a793fa03d5b362bf5d1c98c2365932be7/status/SESSION_HANDOFF.md)

## Increment and review

Work order `9e1dbce822b073e3430865c931125e3d23274118` and implementation `c8b15b6d502b1578d630eaca34ee5e751450d7b1` cover the measurable session-isolation and service-interruption components of R-MD-022 (MIS-006, SC-02/17, WP02/WP12). The existing `metrics` command accepts `--user-service-friction` for a guarded episode, pinned plan or pinned register. It reports each affected duration and the counts of transitions, with equal development weights. The denominator is the sum of session-ticks and service-ticks possible over the verified horizon. Undefined fractions are null. [Work order](../docs/work_orders/USER_SERVICE_FRICTION_v1.0.md)

The initial focused run passed all 23 tests in `test_user_service_friction.py` and `test_function_availability.py`. Ruff checks passed. The frozen lock SHA-256 is `9f26007914de69326d048181ae199754c2085a9e203ca8e4511384038c415f63`. Run `uv sync --offline --frozen --all-groups` in a fresh checkout, then `uv run --frozen --no-sync pytest -q -rs`. Exact-head release checks, the per-command evidence and the pinned comparison are retained locally under `review/pr34`. The plan binds configurations, events, code, seed registry and invocation IDs for development seeds 424242 and 424243. It includes a repeated cell, a legacy control and an unlaunched attempt.

## Metrics isolation correction

The full suite on initial candidate `b42b86099fa91775a9c509f1f31eb2c9a2048b35` caught an import of environment types from the metrics package. The original reviewers' passes and failed suite are retained under `review/pr34` and `t/p34`. The correction moves environment-to-observation conversion into the existing guarded replay verifier. Metrics consumes immutable observations. Re-run `tests/unit/test_metrics_isolation.py` with the scenario tests when reviewing this change. Corrected-head evidence uses fresh comparison pins and a separate directory, `review/pr34/verified-candidate`. The PR description binds the final commit, test logs and independent reviews.

The next action is independent review of the corrected candidate, followed by owner disposition. Reauthentication, access-denial events, calibrated weights, failed-episode safety and the separate H6 study remain open. The existing source ledger preserves the full requirement. [Remaining plan](../docs/REMAINING_IMPLEMENTATION_PLAN.md)
