# Session handoff · Shared service dependencies

[PR #30](https://github.com/mthiessmeier/pacd-simulation/pull/30) is the public development draft on `codex/wp02-shared-service-topology`. Its description records the final review target, exact verification results and independent dispositions. The next action is independent review at the published candidate, followed by a separate owner merge decision. [WP02 work order](../docs/work_orders/SHARED_SERVICE_TOPOLOGY_v1.0.md)

| Record | Identity or evidence |
|---|---|
| Accepted PR #29 | `9045c535ee27f99ea752c8cb970d934e02625581`. Both independent reviews passed this revision. The verified private evidence index has SHA-256 `de2ea6b34ee3b84f4fd4641796d3db65a439df8766451ad53e6bad0e5e03547a`. |
| Verified main | Merge `d0172b4a0e2455beeff281ec1979ed7b0ce97aef` has ordered parents `c9b3620db74a40cbd5bdd917acae7fa8d051beaa` and the approved PR #29 head. The approved head and merge have tree `6b50235b3d2203dd5e923848bc3f55f29b1fd87e`. |
| Feature history | The WP02 work order begins at `6066782`. The graph change, fixtures and 25 regression cases are at `044b4ec748964962b3f994df5192001121a4ee42`. The PR head includes this handoff. |
| Scope and authority | R-EC-022, R-WO-076, R-TM-013 and SC-01/02/15. The owner authorized the PR #29 merge and the next public development draft under AGENTS.md, DEC-038 and D-017. The drafts #9, #11 and #24 were open at preflight. |
| Environment | CPython 3.13.15, uv 0.12.5, lock SHA-256 `2ed6b7134df13ce28adaed91bbed4198251fb98e46618f98608cfb8db6047b69`. |

The matched eight-tick diagnostics distinguish loss of SaaS from loss of the cloud service shared with the command application. The local path keeps operations available until the static guard isolates session A at tick six. Both graph views expose configured asset kind. Each observed mission has eight possible ticks. An unlaunched attempt retains null metrics. The development seeds are 424242 and 424243.

The workspace evidence directory `review/pr30` contains the merge record and check logs. The PR description supplies the sealed index and review hashes when available. Continue broader enterprise, trust, privilege, graded availability, repair, calibration and failure-safety work under the [remaining plan](../docs/REMAINING_IMPLEMENTATION_PLAN.md). H6 retains its separate human-study requirement. Classification `NON_REPORTABLE_DIAGNOSTIC`. [Previous handoff](https://github.com/mthiessmeier/pacd-simulation/blob/9045c535ee27f99ea752c8cb970d934e02625581/status/SESSION_HANDOFF.md)
