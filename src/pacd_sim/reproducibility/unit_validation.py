"""Content-pinned results of a local unit-suite invocation, joined to a verified producer."""

import hashlib
import ntpath
import re
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from pacd_sim.reproducibility.canonical import canonical_json_bytes
from pacd_sim.reproducibility.manifest import strict_json_loads
from pacd_sim.reproducibility.paths import assert_direct_workspace_path
from pacd_sim.reproducibility.receipts import read_stable_bytes
from pacd_sim.schema import Sha256Digest, StrictFrozenModel

type PhaseOutcome = Literal["passed", "failed", "skipped", "xfailed", "xpassed"]
type TestId = Annotated[str, Field(min_length=1, max_length=2048)]
type Commit = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
type CollectionChange = Literal["skipped", "failed", "deselected"]


class UnitCase(StrictFrozenModel):
    setup: PhaseOutcome | None
    call: PhaseOutcome | None
    teardown: PhaseOutcome | None

    def outcome(self) -> str:
        phases = (self.setup, self.call, self.teardown)
        for exceptional in ("failed", "xpassed", "xfailed", "skipped"):
            if exceptional in phases:
                return exceptional
        return "passed" if phases == ("passed", "passed", "passed") else "incomplete"


def unit_node(node: str, *, collection: bool) -> bool:
    path, separator, case = node.partition("::")
    if collection and not separator and path in {".", "tests", "tests/unit"}:
        return True
    parts = path.split("/")
    if parts[:2] != ["tests", "unit"] or len(parts) < 3:
        return False
    if any(not part or part in (".", "..") or ntpath.isreserved(part) for part in parts):
        return False
    if "\\" in path or any(ord(ch) < 32 for ch in node):
        return False
    if separator:
        return bool(case) and path.endswith(".py")
    return collection


class UnitValidationRecord(StrictFrozenModel):
    profile: Literal["pytest_tests_unit_v1"]
    evidence_label: Literal["NON_REPORTABLE_DIAGNOSTIC"]
    record_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    code_commit: Commit
    lockfile_sha256: Sha256Digest
    python_version: Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
    pytest_version: Annotated[str, Field(min_length=1, max_length=80)]
    exit_code: Annotated[int, Field(ge=0, le=255)]
    cases: Annotated[dict[TestId, UnitCase], Field(max_length=50_000)]
    collection_exceptions: Annotated[dict[TestId, CollectionChange], Field(max_length=50_000)]

    @model_validator(mode="after")
    def _unit_scope(self) -> Self:
        if any(not unit_node(node, collection=False) for node in self.cases):
            raise ValueError("Validation case outside the declared unit suite")
        if any(
            not unit_node(node, collection=kind != "deselected")
            for node, kind in self.collection_exceptions.items()
        ):
            raise ValueError("Validation collection exception outside the unit suite")
        if self.cases.keys() & self.collection_exceptions.keys():
            raise ValueError("A collection exception cannot also be an executed case")
        return self

    def assessment(self) -> dict[str, object]:
        counts = Counter(case.outcome() for case in self.cases.values())
        collection = Counter(self.collection_exceptions.values())
        if (
            self.exit_code not in (0, 5)
            or counts["failed"]
            or counts["xpassed"]
            or collection["failed"]
        ):
            status = "FAILED"
        elif (
            self.exit_code == 5
            or not self.cases
            or counts["incomplete"]
            or collection["deselected"]
        ):
            status = "INCOMPLETE"
        elif counts["skipped"] or counts["xfailed"] or collection["skipped"]:
            status = "COMPLETED_WITH_SKIPS"
        else:
            status = "PASSED"
        return {
            "profile": self.profile,
            "status": status,
            "case_counts": dict(sorted(counts.items())),
            "collection_exceptions": dict(sorted(collection.items())),
            "exit_code": self.exit_code,
            "code_commit": self.code_commit,
            "record_id": self.record_id,
        }


def pinned_unit_bytes(workspace: Path, record_id: str, pin: str) -> bytes:
    """Read the direct, bounded record and require its exact enrolled bytes."""
    if re.fullmatch("[0-9a-f]{32}", record_id) is None or re.fullmatch("[0-9a-f]{64}", pin) is None:
        raise ValueError("A canonical validation identifier and SHA-256 pin are required")
    path = assert_direct_workspace_path(
        workspace / "var" / "validation" / record_id / "unit.json", workspace
    )
    data = read_stable_bytes(path, max_bytes=16 * 1024**2)
    if hashlib.sha256(data).hexdigest() != pin:
        raise ValueError("The retained unit validation differs from its supplied pin")
    return data


def read_unit_validation(
    workspace: Path, record_id: str, pin: str, manifest: dict[str, object]
) -> dict[str, object]:
    data = pinned_unit_bytes(workspace, record_id, pin)
    raw = strict_json_loads(data.decode("utf-8"), source="unit validation")
    record = UnitValidationRecord.model_validate(raw)
    if canonical_json_bytes(record) != data or record.record_id != record_id:
        raise ValueError("The validation record differs from its canonical identity")
    if (
        manifest.get("dirty_state") is not False
        or record.code_commit != manifest.get("code_commit")
        or record.lockfile_sha256 != manifest.get("lockfile_hash")
        or record.python_version != manifest.get("python_version")
    ):
        raise ValueError("Unit validation does not match the verified diagnostic producer")
    return record.assessment() | {
        "record_sha256": pin,
        "in_run_test_status": manifest["test_status"],
    }
