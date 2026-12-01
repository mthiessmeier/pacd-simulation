# Simulated approval burden

OPS-003 asks for approval requests, wait time, timeout and override count. R-MD-058 maps this to WP06/WP12 and SC-11/17. TM-019 covers queue behavior and TM-060 covers operational burden. The owner authorized another public development draft after the PR #21 merge. D-017, DEC-038 and the existing independent verification and release rules apply.

## Units and population

Report this optional measure for a verified, completed, guarded synthetic episode. An escalation is a governor decision to refer. A request begins when the queue admits its bound package. Count queue-capacity and other admission refusals separately. An admission does not establish approval, dispatch or action execution.

Account for each admitted request from submission until its matching approval, denial or expiry. A request still pending at the verified episode horizon contributes the observed wait through that tick. Label it pending and leave its terminal tick null. Its final duration is unknown. Match by originating referral, subject and request digest across both existing binding versions.

Count elapsed simulation ticks over the half-open interval from admission to closure or horizon. A same-tick resolution has zero wait. Sum individual waits in **request-ticks** so simultaneous waiting by different requests contributes separately. Publish the admitted-request rows, observed totals by outcome, and the mean and denominator for resolved requests. A zero denominator yields a null mean. Keep expired reviews separate from timed-out diagnostic attempts. No current guarded contract emits a simulated override. Report override count as null with its unsupported status.

## Controlled diagnostic

A governed two-subject fixture admits requests at ticks 2 and 5 under static review. Capacity is two, delay and validity are four ticks, and the horizon is tick 8. The first request reaches approval at tick 6. The other remains pending. The predicted observations are four resolved ticks, three censored ticks and seven request-ticks. Under corroborated review the same inputs yield zero admissions. Prespecify both conditions and development seeds 424242 and 424243. Use existing capacity-one, sensing, historic v1 and unguarded fixtures as controls and preserve an unlaunched plan slot.

## Acceptance

With `diagnostic_episode_burden.yaml`, `episode_burden_v1` includes `operational_burden_json` in both native episode files. It preserves actual condition submissions, diagnostic probes, eligible specialist offers, admissions, open reviews, observed request-ticks, resolved waits and observed vetoes. The terminal source supplies the governed scenario and original condition. Both match their recorded identities. An unavailable queue or veto measurement remains null. The validator checks the original submission, role ballot, request, ruling and governed horizon before assigning values.

For the separate `matched_worker_resources_v1` profile the existing worker measures episode process CPU through summary generation and peak memory through that sample. Those observations belong to the specific worker and measurement interval. The native burden profile records explicit null CPU and memory, as its raw events contain no sample of that interval. Combining actual process samples with raw-regenerated native burden requires a separately defined observation interval and independent verification of its source. The installed `--operational-burden` reader continues to expose actual samples under the existing worker profile.

1. Independently reconcile admissions, per-request waits, expiries and censored rows to the raw governed events. Compare total request-ticks with the area under the number of open reviews. Exercise overlap, same-tick closure, denial, expiry after the last valid tick, horizon censoring, refusal and downstream dispatch outcomes.
2. Release the extension at `metrics.guarded_review.approval_burden` through the existing `pacd-sim metrics --approval-burden` run, pinned plan and pinned register paths. Their episode digests must agree. Preserve default hashes, historical binding behavior and composition with GOV-002, CAL-006 and MIS-002.
3. Invalid, failed, timed-out and incomplete attempts keep their status and null episode measurements. A verified unguarded episode omits the extension. Retest the reportable interlock, frozen environments, source reconciliation and independent exact-head review.

## Residual scope

The operational burden view adds the episode context requested by R-MD-093. Use `pacd-sim metrics RUN --operational-burden` or the existing plan and register readers. It cites the submitted candidates, separately identifies synthetic probes, and counts specialist offers when that condition records ballots. Simulated request ticks include elapsed waits through the retained horizon. The worker's CPU samples use process nanoseconds, and the peak resident memory uses bytes. The original manifest record supplies the samples, measurement windows and peak method. A shared process or absent measurement retains its own unavailable status. Per-episode observations require verified completion.

An observed request-tick measures elapsed queue time. Staff effort, calibrated cost and human-subject burden require other evidence. The sourceâ€™s preferred direction assumes equivalent safety and outcomes. Simulated override and modification, GOV-003, fair cross-condition interpretation, failed-episode safety, calibration and the separate H6 study retain their original acceptance criteria. Classification `NON_REPORTABLE_DIAGNOSTIC`. [Source ledger](../../status/REMAINING_SCOPE_RECONCILIATION.csv) Â· [Remaining implementation plan](../REMAINING_IMPLEMENTATION_PLAN.md)


## Native process observation in matched diagnostics

Select `diagnostic_process_burden.yaml` for either matched reviewing condition. The worker reads its process CPU clock after input validation and again immediately before appending the final raw event. The raw record declares both endpoints in nanoseconds and their difference. Its kernel high-water memory value covers the lifetime of the dedicated process through that sample, including startup. Shared-process runs record null dedicated CPU and memory. An unavailable kernel memory reading preserves its method and leaves memory null independently of CPU. No timing value is imputed.

Both physical `episode_process_v1` peers reconstruct simulated burden and the preterminal observation from the same raw stream. The preterminal record binds the occurrence, configuration, condition and exact preceding physical row. The worker independently returns its sample digest to the parent. The parent checks the digest against the complete retained episode before issuing its receipt. The original later worker profile still samples after summary generation. The verifier checks common identity and scope, ordered lifetime peaks and nested CPU intervals. These checks establish consistency and custody of the observed readings. No fresh reading can recreate the historical process.

The verified metrics view exposes `sampled_burden` for this opt-in format. A physical process-observation digest distinguishes repeated occurrences. The normalized raw and summary identities use the three versioned instrument declarations in place of the changing observation only in this profile. The counts on the simulated clock remain in the normalized identity. Receipt-bound artifact digests cover the entire observation. A failed, invalid, timed-out or incomplete attempt cannot release completed process measurements.


## Time at each queue depth and the distribution of waits

Use `pacd-sim metrics RUN --approval-queue-distribution` or supply a pinned comparison plan or attempt register. The opt-in view adds `guarded_review.approval_queue_distribution` to verified guarded episode metrics. It uses the same bound admissions and first terminal responses as OPS-003. Each request occupies the half-open interval from submission to closure or to the verified horizon. At a shared tick the net change takes effect for the next elapsed interval. A same-tick approval counts as a resolved zero wait. An instantaneous queue size has no positive elapsed time.

The depth histogram gives ticks at each observed number of open requests. Its total is the episode horizon. Its depth-weighted sum equals the sum of observed request waits. Its maximum is the largest queue that persisted over positive time. A positive empty interval has depth zero. A zero horizon has no measured time-average or peak depth. The resolved wait histogram, exact mean and median, longest duration and every tied request digest describe the admitted and resolved population. Pending requests supply separate lower bounds. Any pending request leaves the all-request maximum unknown. A refusal before admission adds no wait. An unmodeled queue has no distribution. An unsuccessful attempt has no completed measurements.

For the staggered horizon-eight fixture the queue spends two ticks empty, five at depth one and one at depth two. The area is seven request-ticks. The resolved wait is four ticks and the pending lower bound is three. These are simulated engineering measurements under draft OPS-003. Human staffing levels, costs, protocol thresholds and cross-episode inference remain reserved.
