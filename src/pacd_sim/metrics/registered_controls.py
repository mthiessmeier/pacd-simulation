"""Account for declared and observed benign cases over every pinned plan slot."""

from collections import Counter
from typing import cast

from pacd_sim.reproducibility.canonical import canonical_sha256
from pacd_sim.reproducibility.registered_scripts import DeclaredCase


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
