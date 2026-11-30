"""Account for declared and observed benign cases over every pinned plan slot."""

from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import TypedDict, cast

from pacd_sim.comparison import ComparisonInputs
from pacd_sim.configuration import ScenarioConfig
from pacd_sim.constants import DIAGNOSTIC_SCENARIO_FILES
from pacd_sim.harness.run import _assert_controlled_config, load_yaml_config
from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.reportable import git_commit, git_is_dirty


class DeclaredCase(TypedDict):
    event_id: str
    subject_id: str | None
    source_tick: int


type ScriptKey = tuple[str, str, str]
type Declarations = dict[ScriptKey, list[DeclaredCase]]


def declared_scripts(repo: Path, expected: Iterable[ComparisonInputs]) -> Declarations:
    """Resolve ordered scripts by their pinned content, including fixtures sharing a name."""
    out: Declarations = {}
    try:
        head = git_commit(repo)
        if git_is_dirty(repo):
            return out
    except OSError:
        return out
    wanted = {(head, e.scenario, e.events_sha256) for e in expected if e.code_commit == head}
    for filename in DIAGNOSTIC_SCENARIO_FILES:
        if not wanted:
            break
        try:
            source = load_yaml_config(
                _assert_controlled_config(repo / "configs/scenarios" / filename, repo)
            )
            key = (head, str(source["name"]), canonical_sha256(source["events"]))
            if key not in wanted:
                continue
            scenario = ScenarioConfig.model_validate(source)
        except (OSError, ValueError, KeyError):
            continue
        out[key] = [
            {"event_id": e.id, "subject_id": e.identity_id, "source_tick": e.tick}
            for e in scenario.events
            if e.kind == "benign_administrative"
        ]
        wanted.remove(key)
    # A changed checkout cannot supply declarations for a previous selection.
    try:
        if git_commit(repo) != head or git_is_dirty(repo):
            return {}
    except OSError:
        return {}
    return out


def slot_controls(
    declarations: list[DeclaredCase] | None,
    verified: dict[str, object] | None,
    reason: str,
) -> dict[str, object]:
    if verified is not None:
        cases = cast(list[dict[str, object]], verified["cases"])
        return {
            "source": "verified_episode",
            "episode_controls_sha256": canonical_sha256(verified),
            "cases": [
                {
                    key: case[key]
                    for key in ("event_id", "source_tick", "subject_id", "status", "reason")
                }
                | {"case_sha256": canonical_sha256(case)}
                for case in cases
            ],
        }
    return {
        "source": "pinned_script" if declarations is not None else "script_unavailable",
        "episode_controls_sha256": None,
        "cases": None
        if declarations is None
        else [
            {**case, "status": "unassessed", "reason": reason, "case_sha256": None}
            for case in declarations
        ],
    }


def control_denominators(slots: list[dict[str, object]]) -> dict[str, object]:
    counts: Counter[str] = Counter()
    unknown = verified = 0
    for slot in slots:
        if slot["source"] == "verified_episode":
            verified += 1
        cases = cast(list[dict[str, object]] | None, slot["cases"])
        if cases is None:
            unknown += 1
        else:
            counts.update(str(case["status"]) for case in cases)
    classified = counts["violated"] + counts["satisfied"]
    return {
        "format": "pacd-registered-benign-controls-v1",
        "registered_attempts": len(slots),
        "verified_attempts": verified,
        "unbound_script_attempts": unknown,
        "known_declared_cases": counts.total(),
        "total_declared_cases": None if unknown else counts.total(),
        "classified_cases": classified,
        "satisfied_cases": counts["satisfied"] if classified else None,
        "violated_cases": counts["violated"] if classified else None,
        "unassessed_known_cases": counts["unassessed"],
    }
