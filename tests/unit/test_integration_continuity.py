"""Exercise the admission boundary without acquiring authority or contacting GitHub."""

import importlib
from datetime import timedelta
from pathlib import Path

import pytest

from .integration_fixtures import Fixture
from .integration_personal_fixtures import enable_personal, past, session
from .test_integration_owner import OwnerWorld
from .test_integration_validation import read


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    f = Fixture(tmp_path, monkeypatch)
    enable_personal(f)
    return f


def test_closed_handoff_does_not_create_an_owner(profile: Fixture) -> None:
    f = profile
    record = past(f)
    result = importlib.import_module("integration.continuity").handoff(record)
    assert result["handoff"] == f.spec["personal"]["handoff"]
    assert result["registries"] == [f.digest("first"), f.digest("second")]
    assert "holder" not in result


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "sequence",
        "missing",
        "same",
        "held",
        "authority",
        "suspended",
        "late",
        "release",
        "operation",
        "registry",
        "head",
        "checkpoint",
    ],
)
def test_resealed_faulty_handoff_still_blocks(profile: Fixture, fault: str) -> None:
    f = profile
    data = past(f)
    released = data["engineering"][0]
    ack, end = data["governance"]
    if fault == "sequence":
        ack["sequence"] = True
    if fault == "same":
        ack["campaign_id"] = end["campaign_id"] = released["campaign_id"]
    if fault == "held":
        end["ownership"] = "PR50"
    if fault == "authority":
        ack["authority_granted"] = True
    if fault == "suspended":
        end["integration_suspended"] = False
    if fault == "late":
        ack["utc"] = end["utc"]
    if fault == "release":
        released["activation"] = "unavailable"
    if fault == "operation":
        end["integration_operations"] = ["push"]
    if fault == "registry":
        ack["pr51_observed_tip"] = f.digest("substituted")
    if fault == "head":
        end["head"] = f.head
    if fault == "checkpoint":
        end["registry_checkpoint_digest"] = f.digest("wrong")
    del released["sha256"], ack["sha256"], end["sha256"]
    released["sha256"] = f.digest(released)
    ack["acknowledged_release_digest"] = end["acknowledged_release_digest"] = released["sha256"]
    ack["sha256"] = f.digest(ack)
    end["previous_sha256"] = ack["sha256"]
    end["sha256"] = f.digest(end)
    if fault == "missing":
        data["governance"].pop()
    with pytest.raises(ValueError):
        importlib.import_module("integration.continuity").handoff(data)


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault",
    [
        "active",
        "exclusive",
        "retired",
        "live",
        "epoch",
        "future",
        "adoption",
        "without-canary",
        "skip",
        "prior",
        "head",
        "journal",
        "target",
        "owner",
    ],
)
def test_engineering_requires_current_owner_and_both_integrations(
    profile: Fixture, fault: str
) -> None:
    f = profile
    c = importlib.import_module("integration.continuity")
    pin = session(f, "owner-51", f.head)

    def evaluate(key: str) -> None:
        c.continuity(f.trust, key, stage="owner-51", main=f.base, target=f.head, now=f.now)

    evaluate(pin)
    item = read(f, pin)
    if fault == "active":
        item["operations"] = ["merge"]
    if fault == "exclusive":
        item["other_holders"] = ["campaign"]
    if fault == "retired":
        item["current"]["reservation"] = item["released"]
    if fault == "live":
        item["observed_at"] = f.stamp(f.now - timedelta(seconds=120))
    if fault == "epoch":
        item["epoch"] += 1
    if fault == "future":
        item["observed_at"] = f.stamp(f.now + timedelta(seconds=1))
    if fault == "adoption":
        item["post"].pop(0)
    if fault == "without-canary":
        item["post"].pop()
    if fault in ("skip", "prior", "head", "journal"):
        result = read(f, item["post"][1])
        if fault == "skip":
            result["hosted"]["jobs"][0]["skips"] = 1
        if fault == "prior":
            result["parents"].reverse()
        if fault == "head":
            result["main"] = f.head
        if fault == "journal":
            receipt = read(f, result["receipt"])
            receipt["journal"] = receipt["registry"]
            result["receipt"] = f.store(receipt)
        item["post"][1] = f.store(result)
    if fault == "target":
        item["target"] = f.base
    if fault == "owner":
        item["holder"] = f.spec["people"]["developer"]
    with pytest.raises(ValueError):
        evaluate(f.store(item))


@pytest.mark.negative
@pytest.mark.parametrize(
    "fault", ["architecture", "failure", "authority", "stale", "replaced", "side", "prefix"]
)
def test_governance_requires_current_review_and_complete_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, 50)
    request = f.request()
    if fault in ("architecture", "failure", "authority"):
        del request["receipts"][fault]
    if fault in ("stale", "replaced"):
        key = request["decisions"]["governance"]["administration"]
        payload = read(f, key)["payload"]
        if fault == "stale":
            live = f.observation["continuity"]
        else:
            live = f.store(dict(read(f, payload["details"]["continuity"]), exclusive=False))
        body = dict(payload["details"], continuity=live)
        raw = f.sign("administration", payload["subject"], body, issued=payload["issued"])
        request["decisions"]["governance"]["administration"] = f.save(raw.decode())
    if fault in ("side", "prefix"):
        scope = read(f, f.observation["scope"])
        if fault == "side":
            scope["side_images"][f.head] = scope["base_inputs"]
        else:
            scope["early_history"].popitem()
        with pytest.raises(ValueError, match="unused side history|unreviewed historical prefix"):
            f.owner._history(f.trust, f.observation, scope)
        return
    with pytest.raises(ValueError, match="unexpected evidence fields|coordination changed"):
        f.owner.preflight(f.trust, request, f.now)


def test_long_run_does_not_extend_final_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = OwnerWorld(tmp_path, monkeypatch, 50)
    original = f.binding["observation"]
    later = f.now + timedelta(seconds=180)
    # Replay the earlier scheduling snapshot at challenge time. Validation
    # remains within its original limit. Live decisions expire independently.
    assert f.owner._subject(f.trust, original, later)[0] == f.binding
    with pytest.raises(ValueError, match="stale attestation"):
        f.owner.preflight(f.trust, f.request(), later)


def test_provisioning_is_inert(profile: Fixture) -> None:
    plan = importlib.import_module("integration.personal").provision()
    assert (
        not plan["settings_changes"]
        and not plan["authority_granted"]
        and not plan["deployment_ready"]
    )
    settings = plan["registration_settings"]
    assert set(settings) == {"recovery", "review", "verifier", "executor"}
    assert len(plan["isolated_roles"]) == 13 and len(plan["signing_roles"]) == 9
    for role, item in settings.items():
        assert not item["public"] and not item["hook_attributes"]["active"]
        perms = item["default_permissions"]
        assert [k for k, v in perms.items() if v == "write"] == [
            dict(
                review="pull_requests",
                recovery="administration",
                verifier="checks",
                executor="contents",
            )[role]
        ]
    assert plan["required_rules"] == profile.r.templates()
