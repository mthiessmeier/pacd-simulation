# PACD campaign index · v1

Use a name or identifier with [registry search](CAMPAIGN_REGISTRY.md). The first
five dates denote retained index timestamps. The next two denote commit times.
Later rows distinguish local checkpoints from public development bases. The private
registry binds later commits, evidence, limitations, reviews and next steps.
Neither this catalogue nor an earlier review grants authority.

| UTC date | Searchable name | Stable ID | Source revision | Qualification |
| --- | --- | --- | --- | --- |
| 2026-11-30 | PACD run limitations pilot | `autonomous-phase-plan-20261129` | `27de5456e157` | Pilot with two fixtures |
| 2026-11-30 | PACD raw event provenance | `event-provenance-20261129` | `e054898c35d7` | Raw provenance |
| 2026-11-30 | PACD synthetic diagnostics | `campaign-20261130` | `e8894df06545` | Snapshot audit only, live refresh unavailable |
| 2026-11-30 | PACD dictionary and catalogues | `dictionary-campaign-20261130` | `337b6aef6505` | Original 91/92 and failed limitations run |
| 2026-12-01 | PACD mission and process evidence | `mission-campaign-20261130` | `0f3997c4408c` | Access gaps on recheck |
| 2026-12-01 | PACD integration and pause | `closeout-20261201` | `b78cff029293` | PR #47 merged at b409c1d9 |
| 2026-12-01 | PACD owner acceptance followup | `acceptance-20261201` | `94e42a536ab4` | Original #48 record, superseded by the correction |
| 2026-12-22 | PACD Passive Delay Recovery | `passive-delay-20261221` | `69adc24d3821` | Local delivery after recovery. Distinct PR #49 projection. |
| 2026-12-22 | PACD Observation Quality and Guarded Recovery | `evidence-quality-20261222` | `0b0ef60a524c` | Local checkpoint based on the delivered passive campaign |
| 2026-12-22 | PACD Observation Quality Public Delivery | `observation-delivery-20261222` | `dda95c021c29` | Public dependency for the stacked branch. Verify the later candidate and receipts separately. |

The original 337b6aef delivery failure, two later successful repeats, later
92/92 sweep and final 93/93 cohort are separate observations. The first
invocation retained no completion receipt. R-MD-109 remains partial. Of
16,225 indexed mission files, 16,169 matched on recheck and 56 were
inaccessible. The underlying 93-case episode store could not be reread.
Use historical observations only within those limits.

Main at b409c1d9 integrates the reviewed 0f3997c4 tree via #45 and the #47
closeout. Its ledger recorded 32 accepted and 307 outstanding. Main at
`0364cb5a` includes corrected #48 head `548f7b52`, bringing the ledger to
46 accepted and 293 outstanding. Leave #43 separate.
Keep R-MD-084 reserved and R-EC-061 and GEN-003 in draft.
