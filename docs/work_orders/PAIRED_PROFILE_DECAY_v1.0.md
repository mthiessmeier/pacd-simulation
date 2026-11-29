# POL-006 work order · Paired passive profile reliability

R-MD-029 (MD-029, SC-05/07/17, WP04/WP08/WP12) asks how the same modeled reliability changes after verified defensive variation, with a mission-cost companion. The original metric dictionary, section 4, defines a draft proxy. This owner-authorized increment applies it to the PR #39 passive observer of a single synthetic sensing session. [Requirement ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) · [POL-005 measurement](PASSIVE_PROFILE_RELIABILITY_v1.0.md)

## Measurement

The evaluator pins two existing probe ticks in increasing order in the scenario. Both fixed and disabled conditions use the same probes, estimates and session. At each endpoint use POL-005's end-of-tick score, including dated stale estimates. Record both full samples. Compute prior correctness minus later correctness for one comparable pair. A positive value is a decline, a negative value is improvement, and zero is measured stability. A missing estimate or truth gives zero comparable pairs and null change. An older script without a pair omits the optional view.

Identify verified sensing applications and restorations on the observed session after the first tick through the second tick inclusive. Keep each action's request, action and execution identities and event tick, including tied application and rollback. Record whether the session varied within the interval independently of whether agreement changed. For applications in that interval, use POL-004's bound operational charge and MIS-005's attributed mission cost over the episode horizon. A restoration alone incurs no new switch charge. Keep units, missing cost and measured zero distinct. The interval describes observation timing and cannot establish causation.

## Acceptance

- Use the existing verified episode, pinned plan and pinned register readers. Keep default and older option output compatible. Preserve status accounting for failed, timed-out, invalid and incomplete attempts.
- Exercise a decline after switching, a matched disabled control, missing endpoints, a negative change, same-tick rollback, both interval boundaries and a different session. Reject unregistered or unordered pair endpoints. Authenticate the scenario, configuration, episode and receipt through the existing verifier.
- Record a frozen rebuild, full regressions, two development seeds, a repeat, prior-option compatibility and independent review on the published candidate. The diagnostic covers passive sensing only. Broader observer and variation models, cost calibration, protocol freeze, safety tails and the separate H6 study remain in the delivery plan.
