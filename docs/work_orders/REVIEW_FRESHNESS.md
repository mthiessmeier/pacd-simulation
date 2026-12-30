# Evidence age at referral and dispatch

**R-MD-049 · draft CAL-006 · R-WO-064 · R-TM-011/012/029/043 · R-EC-027**

This evaluator view applies the [existing three-tick clock](SENSING_FRESHNESS_ATTRIBUTION_v1.0.md)
to two guarded review conditions. Only a completely verified local
`NON_REPORTABLE_DIAGNOSTIC` episode can contribute. Use one of these forms
in the project environment.

```text
pacd-sim metrics RUN_DIR --review-freshness
pacd-sim metrics --plan PLAN --plan-sha256 PIN --review-freshness
pacd-sim metrics --register REGISTER --register-sha256 PIN --review-freshness
```

Find `review_freshness` under `metrics.guarded_review`. A plan or register
requires the original digest. The attempt ledger retains every unobserved,
failed, invalid or missing slot with null episode metrics. Defaults and
unsupported conditions keep their existing representation. The separate
`--sensing-freshness` option retains its original selection conditions.

## Which evidence counted

* Static signal review uses the observation that caused a real referral.
* Corroborated review uses that observation and the last elevated delivery
  for the same subject that the planner actually retained. A low reading
  clears this memory. An expired reading cannot supply corroboration. A
  same-tick tie keeps the last delivery in processing order. Repeated readings
  may have the same source. Corroboration does not imply independence.
* A suppressed proposal is absent from the candidate count. A pending,
  denied or expired referral still counts as a candidate. Execution requires
  a separate approved dispatch and its verification. Exact restoration
  leaves the execution in the count.
* Each record binds the [opaque reading keys](VERIFIED_EVIDENCE_CONTEXT_v1.0.md),
  observation and decision sequences, visible input digest and evidence
  prefix through the decision. The execution also binds the concrete action,
  request, execution, verification and any rollback. Later readings cannot
  replace either original input. Hidden scenario labels and truth-dependent
  confidence are excluded.

Subtract the original measurement tick from each stage tick. Every required
age must be at most three for a fresh classification. If any age exceeds
three, complete support is stale. Incomplete attribution stays unknown.
The trace reports separate fresh, stale and unknown counts and the
underlying records. It defines no additional stage rate. A disallowed or
unverifiable episode supplies no completed measurement.

## Checks by hand

With seed 424242 the guarded benign and adverse controls give the same
visible inputs. Static review refers at tick 2 and dispatches at tick 4 on
a measurement from tick 1. Age three is fresh. Corroborated review refers
at tick 3 and dispatches at tick 5. The current measurement from tick 2
has age three. The second tied observation from tick 1 has age four, so
the execution is stale. The mission rollback control restores its dispatch
at tick 6 and retains its five-tick evidence age.

The [command tests](../../tests/scenario/test_review_freshness.py) also
check three- and four-tick passive delay, complete loss, missing reference,
missing verification, a damaged raw peer and the prior sensing wire.
This view measures the development rule. It changes no planner, dispatch
permission, estimator, activation threshold or scientific decision.
