"""Render and verify the two repository rulesets from a protected installation.

A rendering is inert. Readback requires complete admin-visible details AND the
effective branch rules. Never use candidate-provided settings as expectations.
"""

import argparse
import json
from typing import Any

from .attest import canonical

REPOSITORY = "mthiessmeier/pacd-simulation"
REPOSITORY_ID = 1343360770
OWNER = 3705277
ACTIONS = 15368
HOSTED = ("PACD lint and types", "PACD unit tests")
ATTESTED = "PACD evidence and authorization"
MAIN = "refs/heads/main"
Object = dict[str, Any]


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def number(value: object) -> bool:
    return type(value) is int and 0 < value < 2**53


def _payloads(verifier: int | str, executor: int | str) -> list[Object]:
    def branch(name: str, actors: list[Object], rules: list[Object]) -> Object:
        return {
            "name": name,
            "target": "branch",
            "enforcement": "active",
            "conditions": {"ref_name": {"include": [MAIN], "exclude": []}},
            "bypass_actors": actors,
            "rules": rules,
        }

    checks: list[Object] = [{"context": c, "integration_id": ACTIONS} for c in HOSTED]
    checks.append({"context": ATTESTED, "integration_id": verifier})
    validation = branch(
        "Main reviewed validation",
        [],
        [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {
                "type": "pull_request",
                "parameters": {
                    "required_approving_review_count": 1,
                    "dismiss_stale_reviews_on_push": True,
                    "require_code_owner_review": False,
                    "require_last_push_approval": True,
                    "required_review_thread_resolution": True,
                    "allowed_merge_methods": ["merge"],
                },
            },
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "do_not_enforce_on_create": False,
                    "required_status_checks": checks,
                },
            },
        ],
    )
    update = branch(
        "Main integration through reviewed pull requests",
        [
            {"actor_type": "Integration", "actor_id": executor, "bypass_mode": "pull_request"},
        ],
        [{"type": "update"}],
    )
    return [validation, update]


def templates() -> list[Object]:
    return _payloads("$VERIFIER_APP_ID", "$EXECUTOR_APP_ID")


def render(verifier: int, executor: int) -> list[Object]:
    require(
        number(verifier) and number(executor) and len({verifier, executor, OWNER, ACTIONS}) == 4,
        "invalid App identities",
    )
    return _payloads(verifier, executor)


def _normalize(settings: Object) -> Object:
    # GitHub may return rules, actors and checks in a different order. Preserve
    # duplicates and the exact JSON type of each value. Ignore no rule parameters.
    result: Object = json.loads(canonical(settings))
    for key in ("bypass_actors", "rules", "required_status_checks"):
        if key in result:
            require(type(result[key]) is list, "malformed ruleset list")
            result[key] = sorted((_normalize(x) for x in result[key]), key=canonical)
    if "parameters" in result:
        result["parameters"] = _normalize(result["parameters"])
    return result


def verify_rules(
    verifier: int, executor: int, details: list[Object], effective: list[Object]
) -> tuple[int, int]:
    """Check the full two-ruleset response and all pages of rules for main."""
    return _verify_repository(verifier, executor, details, effective, REPOSITORY)


def _verify_repository(
    verifier: int, executor: int, details: list[Object], effective: list[Object], repository: str
) -> tuple[int, int]:
    expected = render(verifier, executor)
    require(
        type(details) is list and len(details) == 2 and type(effective) is list,
        "incomplete rules readback",
    )
    metadata = {
        "id",
        "node_id",
        "created_at",
        "updated_at",
        "_links",
        "source",
        "source_type",
        "current_user_can_bypass",
    }
    ids: list[int] = []
    rules: list[Object] = []
    for payload in expected:
        matches = [x for x in details if x.get("name") == payload["name"]]
        require(len(matches) == 1, "missing ruleset")
        item = matches[0]
        identity = item.get("id")
        require(
            number(identity)
            and item.get("source") == repository
            and item.get("source_type") == "Repository",
            "wrong repository rules",
        )
        # The isolated owner reads both rules. During automation all updates
        # must use the executor, even if a prior check still displays success.
        require(item.get("current_user_can_bypass") == "never", "missing or unexpected bypass")
        actual = {k: v for k, v in item.items() if k not in metadata}
        require(canonical(_normalize(actual)) == canonical(_normalize(payload)), "rule drift")
        ids.append(item["id"])
        for rule in payload["rules"]:
            rules.append(
                {
                    **rule,
                    "ruleset_id": identity,
                    "ruleset_source": repository,
                    "ruleset_source_type": "Repository",
                }
            )
    require(len(set(ids)) == 2, "shared ruleset")
    require(
        canonical(_normalize({"rules": effective})) == canonical(_normalize({"rules": rules})),
        "ineffective main protection",
    )
    return ids[0], ids[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Render only. No network or activation.")
    parser.add_argument("--verifier-app", type=int, required=True)
    parser.add_argument("--executor-app", type=int, required=True)
    args = parser.parse_args()
    print(json.dumps(render(args.verifier_app, args.executor_app), indent=2))


if __name__ == "__main__":
    main()
