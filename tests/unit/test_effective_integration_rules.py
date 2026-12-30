"""Verify full detail and effective-branch evidence, including duplicated rules."""

import importlib
from types import ModuleType
from typing import Any

import pytest
from conftest import REPO_ROOT


@pytest.fixture
def policy(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools"))
    return importlib.import_module("integration.rules")


def fixture(policy: ModuleType) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    details = policy.render(10, 11)
    effective = []
    for n, payload in enumerate(details, 100):
        payload.update(
            id=n,
            source_type="Repository",
            source=policy.REPOSITORY,
            current_user_can_bypass="never",
        )
        for rule in payload["rules"]:
            effective.append(
                {
                    **rule,
                    "ruleset_id": n,
                    "ruleset_source": policy.REPOSITORY,
                    "ruleset_source_type": "Repository",
                }
            )
    return details, effective


def test_settings(policy: ModuleType) -> None:
    import json

    folder = REPO_ROOT / "docs/governance/integration"
    files = ["required-validation.json", "owner-update.json"]
    assert policy.templates() == [json.loads((folder / f).read_bytes()) for f in files]
    details, effective = fixture(policy)
    details[0]["rules"].reverse()
    details[1]["bypass_actors"].reverse()
    assert policy.verify_rules(10, 11, details[::-1], effective[::-1]) == (100, 101)


@pytest.mark.negative
@pytest.mark.parametrize("number", [False, True, -1, 0, 11, 15368, 3705277, 2**53, "10", None])
def test_render_requires_distinct_installed_app_numbers(policy: ModuleType, number: object) -> None:
    with pytest.raises(ValueError):
        policy.render(number, 11)
    with pytest.raises(ValueError):
        policy.render(11, number)


@pytest.mark.negative
@pytest.mark.parametrize(
    "case",
    [
        "actor",
        "override",
        "effective",
        "disabled",
        "missing",
        "origin",
        "foreign",
        "update",
        "alias",
        "app",
        "force",
        "stale",
        "check",
        "conversation",
        "last",
        "boolean",
        "shape",
        "extra",
        "status",
        "review",
        "owner",
        "scope",
        "can-bypass",
        "absent-validation",
        "absent-update",
        "ambiguous",
        "owner-route",
        "merge",
        "substitute",
        "checkout",
        "source",
        "declared",
    ],
)
def test_rules_deny_incomplete_or_weakened_evidence(policy: ModuleType, case: str) -> None:
    details, effective = fixture(policy)
    validation, update = details
    pr = validation["rules"][2]["parameters"]
    status = validation["rules"][3]["parameters"]
    checks = status["required_status_checks"]
    match case:
        case "actor":
            update["bypass_actors"][0]["actor_id"] = 10
        case "override":
            validation["bypass_actors"] = update["bypass_actors"]
        case "effective":
            effective.pop()
        case "disabled":
            update["enforcement"] = "evaluate"
        case "missing":
            del validation["bypass_actors"]
        case "origin":
            effective[0]["ruleset_source_type"] = "Organization"
        case "foreign":
            validation["source"] = "untrusted/repository"
        case "update":
            update["bypass_actors"][0]["bypass_mode"] = "always"
        case "alias":
            update["id"] = validation["id"]
        case "app":
            checks[-1]["integration_id"] = 15368
        case "force":
            del validation["rules"][1]
        case "stale":
            status["strict_required_status_checks_policy"] = False
        case "check":
            checks.pop()
        case "conversation":
            pr["required_review_thread_resolution"] = False
        case "last":
            pr["require_last_push_approval"] = False
        case "boolean":
            pr["required_approving_review_count"] = True
        case "shape":
            validation["rules"][0]["parameters"] = {"unknown": True}
        case "extra":
            effective.append(effective[0])
        case "status":
            checks[1]["context"] = "other producer"
        case "review":
            pr["dismiss_stale_reviews_on_push"] = False
        case "owner":
            update["current_user_can_bypass"] = "pull_requests_only"
        case "scope":
            validation["conditions"]["ref_name"]["exclude"] = ["refs/heads/main"]
        case "absent-validation":
            del validation["current_user_can_bypass"]
        case "absent-update":
            del update["current_user_can_bypass"]
        case "ambiguous":
            update["current_user_can_bypass"] = None
        case "owner-route":
            update["bypass_actors"].append(
                {"actor_type": "User", "actor_id": policy.OWNER, "bypass_mode": "pull_request"}
            )
        case "can-bypass":
            validation["current_user_can_bypass"] = "always"
        case "merge":
            pr["allowed_merge_methods"].append("squash")
        case "substitute":
            effective[0]["ruleset_id"] = 101
        case "checkout":
            validation["target"] = "tag"
        case "source":
            effective[0]["ruleset_source"] = "other/other"
        case "declared":
            details.append(validation)
        case _:
            pytest.fail("unknown fixture")
    with pytest.raises(ValueError):
        policy.verify_rules(10, 11, details, effective)
