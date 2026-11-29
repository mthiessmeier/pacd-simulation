# Session handoff · Verified switching frequency

[PR #37](https://github.com/mthiessmeier/pacd-simulation/pull/37) is the open public development draft on `codex/wp12-verified-switching-frequency`. Use its description for the exact review head, test results, plan and register hashes, independent reviews and retained evidence index. The owner controls merge.

## Accepted base

The owner approved [PR #36](https://github.com/mthiessmeier/pacd-simulation/pull/36) at `f1bc299d99b245852b6939061c6db57ec0fb1bc2`. The review head matched the live pull ref and both independent reports matched the published digests. The merge commit `0cd8fac40e87dd2a34cc21685e38c23984f418be` has parents `e0fce257c859a4b6612c6bf2b6480c747ec32b63` and `f1bc299d99b245852b6939061c6db57ec0fb1bc2` and the approved tree `37a543d3032b80f9226280e08fb78fcde8722f7f`. Two fresh checkouts matched remote main. [Previous handoff](https://github.com/mthiessmeier/pacd-simulation/blob/0cd8fac40e87dd2a34cc21685e38c23984f418be/status/SESSION_HANDOFF.md)

## Increment and verification

Work order `bcf3fa5d0e1ff8f4f9145567f5d6b0ab867e32f1` and implementation `78dded5c4be62ae7517a32c57dc8a6918f1771c0` cover the executable sensing contract of R-MD-026 / POL-003 (SC-07/17, WP07/WP08/WP12). The opt-in `metrics --switching-frequency` view records verified forward and return profile changes, their ticks and bound action identities. Elapsed time is the interval from tick zero to the manifest horizon. A successful same-tick restoration contributes a second change. Operational spend uses the existing sensing charge. Episode mission unavailability uses the existing unweighted mission clock. [Work order](../docs/work_orders/VERIFIED_SWITCHING_FREQUENCY_v1.0.md)

Reconstruct with `uv sync --offline --frozen --all-groups --python 3.13.15` and run `uv run --offline --frozen --no-sync pytest -q -rs`. Lock SHA-256 is `9f26007914de69326d048181ae199754c2085a9e203ca8e4511384038c415f63`. Ruff and strict typing passed before handoff. The private packet under `review/pr37` records the full verification against the published head, exact commands, scenario/configuration identities, code revision, seeds 424242 and 424243, invocation IDs and attempt outcomes. The development comparison includes ordinary containment, withheld changes, a legacy completion, a repeated cell and an unlaunched attempt.

Classification `NON_REPORTABLE_DIAGNOSTIC`. Policy selection currently stays fixed within an episode. Additional operator classes, policy changes, coordination, calibrated costs, failed-episode safety and the separate H6 study retain their scope. The next step for this PR is independent review of the exact head and owner disposition. [Remaining implementation plan](../docs/REMAINING_IMPLEMENTATION_PLAN.md)
