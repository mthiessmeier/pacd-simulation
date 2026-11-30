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
    """Include transitive calculations, including domain helpers outside the reducer modules."""
    resources = {}
    pending = [("", files("pacd_sim"))]
    while pending:
        prefix, directory = pending.pop()
        for child in directory.iterdir():
            name = prefix + child.name
            if child.is_dir() and child.joinpath("__init__.py").is_file():
                pending.append((name + "/", child))
            elif child.is_file() and child.name.endswith(".py"):
                resources[name] = hashlib.sha256(
                    child.read_text(encoding="utf-8").encode("utf-8")
                ).hexdigest()
    if (
        not {"metrics/summarize.py", "metrics/dispositions.py", "reproducibility/verify.py"}
        <= resources.keys()
    ):
        raise ValueError("Incomplete diagnostic calculation source set")
    return canonical_sha256(resources)


def enrollment_definition(metric_input: Mapping[str, object]) -> dict[str, str]:
    """Only a dictionary-enrolled input expands the existing comparison contract."""
    if "metric_dictionary" not in metric_input:
        return {}
    return {
        "metric_dictionary_sha256": canonical_sha256(
            MetricDefinitionIdentity.from_config(metric_input)
        )
    }
