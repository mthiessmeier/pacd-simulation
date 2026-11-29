# Session handoff · Passive profile belief reliability

[PR #39](https://github.com/mthiessmeier/pacd-simulation/pull/39) is the public development draft on `codex/wp12-passive-profile-reliability`. Its description records the exact review head, pinned diagnostic comparison, frozen suites and independent review evidence. The owner controls merge.

## Accepted base

The owner approved [PR #38](https://github.com/mthiessmeier/pacd-simulation/pull/38) at `3db0d4b8e260e3c72112e7562c095c2f1baf967b`. The branch, pull ref and PR head agreed. Both independent reports and the evidence index matched the published digests. GitHub merged that head into `33f54b59fa4ce71aeedc8582f6b86bf6b96cc988`, with parents `849a778926829308ad4f83b5e80a0c9e67e00522` and `3db0d4b8e260e3c72112e7562c095c2f1baf967b` and the approved tree `f1d1f6717f73851d6f805b864cac10f223adfa73`. Two fresh checkouts matched remote main. [Previous handoff](https://github.com/mthiessmeier/pacd-simulation/blob/33f54b59fa4ce71aeedc8582f6b86bf6b96cc988/status/SESSION_HANDOFF.md)

## Increment and verification

Work order `63ca09243025c84ef48ff526e65d53b649385ceb` and implementation `0d68f214800e7e44d9aac8b820bdf3971891a7bd` cover the passive sensing case of R-MD-028 / POL-005 (SC-05/07/17, WP04/WP08/WP12). The new `diagnostic_sensing_beliefs.yaml` fixture pins six probes for one synthetic session. The opt-in `metrics --profile-reliability` reader compares dated estimates with verified end-of-tick state. Its denominator includes stale comparable estimates and excludes missing pairs. The accepted detectability-weighted exposure model remains available alongside this measure. [Work order](../docs/work_orders/PASSIVE_PROFILE_RELIABILITY_v1.0.md)

The initial 50 checks and a separate retained-estimate tampering test passed. Rebuild with `uv sync --offline --frozen --all-groups --python 3.13.15` and run `uv run --offline --frozen --no-sync pytest -q -rs`. The lock SHA-256 is `9f26007914de69326d048181ae199754c2085a9e203ca8e4511384038c415f63`. The private `review/pr39` packet records commands, configuration and seed-registry hashes, exact code revision, development seeds 424242 and 424243, invocation IDs, incomplete attempts and review evidence. The fixed and disabled comparisons use identical probes, with an unscripted sensing control, ordinary containment, legacy completion, a repeat and an unlaunched slot.

Classification `NON_REPORTABLE_DIAGNOSTIC`. The estimate script and age threshold are explicit fixture assumptions. General belief models, POL-006, additional operator classes, cost calibration, failed-episode safety and the separate H6 study retain their registered scope. The next step for this PR is independent review of the exact head and owner disposition. [Remaining implementation plan](../docs/REMAINING_IMPLEMENTATION_PLAN.md)
