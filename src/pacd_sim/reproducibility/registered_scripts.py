"""Read-only reconstruction of the controlled event scripts named in a pinned plan."""

from collections.abc import Iterable
from pathlib import Path
from typing import TypedDict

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
