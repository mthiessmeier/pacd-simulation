"""Both proposed main rulesets and their check sources must agree with the real workflow."""

import json
import re

import yaml
from conftest import REPO_ROOT


def test_owner_and_checks_are_independent_rulesets() -> None:
    folder = REPO_ROOT / "docs/governance/integration"
    validation = json.loads((folder / "required-validation.json").read_text())
    owner = json.loads((folder / "owner-update.json").read_text())
    for proposed in (validation, owner):
        assert proposed["enforcement"] == "active" and proposed["target"] == "branch"
        assert proposed["conditions"] == {
            "ref_name": {"include": ["refs/heads/main"], "exclude": []}
        }
    assert owner["rules"] == [{"type": "update"}]
    assert owner["bypass_actors"] == [
        {
            "actor_type": "Integration",
            "actor_id": "$EXECUTOR_APP_ID",
            "bypass_mode": "pull_request",
        },
    ]
    assert validation["bypass_actors"] == []
    rules = {rule["type"]: rule.get("parameters", {}) for rule in validation["rules"]}
    assert set(rules) == {"pull_request", "required_status_checks", "deletion", "non_fast_forward"}
    assert rules["pull_request"]["required_approving_review_count"] == 1
    assert rules["pull_request"]["dismiss_stale_reviews_on_push"] is True
    assert rules["pull_request"]["require_last_push_approval"] is True
    assert rules["pull_request"]["required_review_thread_resolution"] is True
    assert rules["pull_request"]["allowed_merge_methods"] == ["merge"]
    assert rules["required_status_checks"]["strict_required_status_checks_policy"] is True

    workflow = yaml.load(
        (REPO_ROOT / ".github/workflows/pacd-validation.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert workflow["on"] == {
        "push": {"branches": ["main"]},
        "pull_request": {
            "branches": ["**"],
            "types": ["opened", "synchronize", "reopened", "edited", "ready_for_review"],
        },
    }
    assert workflow["permissions"] == {"contents": "read"}
    jobs = workflow["jobs"]
    required = rules["required_status_checks"]["required_status_checks"]
    assert len(required) == 3
    assert required[-1] == {
        "context": "PACD evidence and authorization",
        "integration_id": "$VERIFIER_APP_ID",
    }
    checks = required[:2]
    assert (
        {job["name"] for job in jobs.values()}
        == {check["context"] for check in checks}
        == {"PACD lint and types", "PACD unit tests"}
    )
    assert all(check["integration_id"] == 15368 for check in checks)
    commands = {}
    for key, job in jobs.items():
        assert job["runs-on"] == "windows-2025" and "permissions" not in job
        steps = job["steps"]
        assert re.fullmatch(r"actions/checkout@[a-f0-9]{40}", steps[0]["uses"])
        assert steps[0]["with"]["persist-credentials"] == "false"
        assert re.fullmatch(r"astral-sh/setup-uv@[a-f0-9]{40}", steps[1]["uses"])
        assert steps[1]["with"] == {"version": "0.12.5", "enable-cache": "false"}
        commands[key] = [step["run"] for step in steps[2:]]
        assert "uv sync --frozen --all-groups" in commands[key]
    assert "uv lock --check" in commands["lint"]
    assert "uv run --frozen --no-sync ruff check ." in commands["lint"]
    assert "uv run --frozen --no-sync ruff format --check ." in commands["lint"]
    assert (
        "uv run --frozen --no-sync mypy src tests "
        "docs/application_demo/regenerate.py --no-incremental" in commands["lint"]
    )
    assert (
        commands["unit"][-1] == "uv run --frozen --no-sync pytest -q -p no:cacheprovider tests/unit"
    )
