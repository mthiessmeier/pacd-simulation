"""Optional evaluator projections preserve the established positional record constructors."""

from inspect import Parameter, signature

from pacd_sim.metrics.registered import Outcome
from pacd_sim.reproducibility.evidence_validation import RetainedEvidenceValidation
from pacd_sim.reproducibility.verify import VerificationResult, VerifiedSummary


def test_readers_keep_the_original_summary_positions() -> None:
    previous = (
        "episode",
        "csv_sha256",
        "parquet_sha256",
        "observations",
        "comparison_inputs",
        "guarded_review",
        "evidence_readings",
        "coordination_evidence",
        "attempt_safety",
        "worker_resources",
        "negative_controls",
        "operational_burden",
        "control_responses",
    )
    values = tuple(object() for _ in previous)
    bound = signature(VerifiedSummary).bind(*values)
    assert tuple(bound.arguments) == previous
    assert all(bound.arguments[name] is value for name, value in zip(previous, values, strict=True))


def test_added_projections_require_their_names() -> None:
    for record, names in (
        (Outcome, ("loss_input",)),
        (RetainedEvidenceValidation, ("mission_model_sensitivity",)),
        (VerificationResult, ("source_conflict",)),
        (VerifiedSummary, ("loss_input", "mission_model_sensitivity")),
    ):
        for name in names:
            option = signature(record).parameters[name]
            assert option.kind is Parameter.KEYWORD_ONLY and option.default is None
