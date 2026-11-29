# Session handoff · Verified switching cost

[PR #38](https://github.com/mthiessmeier/pacd-simulation/pull/38) is the public development draft on `codex/wp12-verified-switching-cost`. The PR description records its exact review head, test results, pinned comparison and independent review evidence. The owner controls merge.

## Accepted base

The owner approved [PR #37](https://github.com/mthiessmeier/pacd-simulation/pull/37) at `8c9a8cf65e48705b143be3c03a04f5800853f2be`. The public branch, pull ref and GitHub head matched that SHA. Both independent reports and the prior evidence index matched the published digests. The merge commit `849a778926829308ad4f83b5e80a0c9e67e00522` has parents `0cd8fac40e87dd2a34cc21685e38c23984f418be` and `8c9a8cf65e48705b143be3c03a04f5800853f2be` and the approved tree `b4c74f9b3351dc33a61eb29cdda228974e668c76`. Two fresh checkouts matched remote main. [Previous handoff](https://github.com/mthiessmeier/pacd-simulation/blob/849a778926829308ad4f83b5e80a0c9e67e00522/status/SESSION_HANDOFF.md)

## Increment and verification

Work order `3e71b2f3e7d2951d9508e129e1b93e523e89ad22` and implementation `b983dbb4177c653c7666f4f39dfbbe71b6098702` cover the sensing application of R-MD-027 / POL-004 (SC-07/17, WP07/WP08/WP12). The opt-in `metrics --switching-cost` reader sums verified bound prices. MIS-005 supplies the mission cost of each switch by exact request, action and execution identity. Costs retain distinct units and the report includes modeled sensing exposure. The two-application accounting test exercises distinct prices in a controlled stream. The governed episode currently admits one application and its restoration. [Work order](../docs/work_orders/VERIFIED_SWITCHING_COST_v1.0.md)

Ruff and source typing passed, as did the nine unit controls for the existing metrics. Rebuild with `uv sync --offline --frozen --all-groups --python 3.13.15` and run `uv run --offline --frozen --no-sync pytest -q -rs`. The lock SHA-256 is `9f26007914de69326d048181ae199754c2085a9e203ca8e4511384038c415f63`. The private packet under `review/pr38` retains exact verification commands, scenario and configuration identities, seed and attempt bindings, run receipts and review digests or references to their retained locations. Development seeds are 424242 and 424243.

Classification `NON_REPORTABLE_DIAGNOSTIC`. Multi-opportunity runtime accounting, the other operator classes, coordination, calibrated cost and benefit, failed-episode safety and the separate H6 study retain their registered scope. The next step is independent assessment of the published head and owner disposition. [Remaining implementation plan](../docs/REMAINING_IMPLEMENTATION_PLAN.md)
