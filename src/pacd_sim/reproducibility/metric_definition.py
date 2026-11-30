"""Content identity for the draft reference and the installed diagnostic calculation rules."""

import hashlib
from collections.abc import Mapping
from importlib.resources import files
from typing import Literal, Self

from pydantic import ConfigDict

from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.schema import DraftMetricDictionary, Sha256Digest


class MetricDefinitionIdentity(DraftMetricDictionary):
    """Bind the source draft, governed metric input and versioned calculation implementation."""

    model_config = ConfigDict(revalidate_instances="always")
    calculation_profile: Literal["pacd-diagnostic-calculations-v1"]
    calculation_sha256: Sha256Digest
    metric_input_sha256: Sha256Digest

    @classmethod
    def from_config(cls, metric_input: Mapping[str, object]) -> Self:
        reference = DraftMetricDictionary.model_validate(metric_input["metric_dictionary"])
        return cls(
            **reference.model_dump(),
            calculation_profile="pacd-diagnostic-calculations-v1",
            calculation_sha256=calculation_rules_sha256(),
            metric_input_sha256=canonical_sha256(metric_input),
        )


def calculation_rules_sha256() -> str:
    """Bind downstream reducers, verified-input projections and comparison/schema contracts."""
    package = files("pacd_sim")
    resources = {
        name: package.joinpath(name)
        for name in ("comparison.py", "configuration.py", "constants.py", "schema.py")
    }
    for directory in ("metrics", "reproducibility"):
        for resource in package.joinpath(directory).iterdir():
            if resource.is_file() and resource.name.endswith(".py"):
                resources[f"{directory}/{resource.name}"] = resource
    if (
        not {"metrics/summarize.py", "metrics/dispositions.py", "reproducibility/verify.py"}
        <= resources.keys()
    ):
        raise ValueError("Incomplete diagnostic calculation source set")
    return canonical_sha256(
        {
            name: hashlib.sha256(resource.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
            for name, resource in resources.items()
        }
    )


def enrollment_definition(metric_input: Mapping[str, object]) -> dict[str, str]:
    """Only a dictionary-enrolled input expands the existing comparison contract."""
    if "metric_dictionary" not in metric_input:
        return {}
    return {
        "metric_dictionary_sha256": canonical_sha256(
            MetricDefinitionIdentity.from_config(metric_input)
        )
    }
