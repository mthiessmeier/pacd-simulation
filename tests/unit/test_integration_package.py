"""Exercise the real isolated entry points with synthetic NON_REPORTABLE_DIAGNOSTIC data."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from conftest import REPO_ROOT

BUILDER = REPO_ROOT / "tools/build_integration.py"
SOURCES = REPO_ROOT / "tools/integration"
REVISION = "a" * 40
ISOLATED = ("-B", "-I", "-S")


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _wire(data: object) -> bytes:
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _call(
    cwd: Path,
    *arguments: str | Path,
    program: Path | str = BUILDER,
    flags: tuple[str, ...] = ISOLATED,
    stdin: bytes = b"",
    deny: bool = False,
) -> bytes:
    env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR"}}
    env.update(TEMP=str(cwd), TMP=str(cwd), TMPDIR=str(cwd), PYTHONPATH=str(cwd))
    result = subprocess.run(
        [sys.executable, *flags, program, *arguments],
        cwd=cwd,
        env=env,
        input=stdin,
        capture_output=True,
        timeout=20,
        check=False,
    )
    if deny:
        assert result.returncode != 0 and result.stdout == b""
        assert b"Traceback" not in result.stderr and b"shadow" not in result.stderr
    else:
        assert result.returncode == 0 and result.stderr == b"", result.stderr
    return result.stdout


def _export(folder: Path) -> Path:
    folder.mkdir()
    # The test checkout may contain interpreter caches. Stage only the sources.
    for file in SOURCES.iterdir():
        if file.suffix in {".py", ".json"}:
            (folder / file.name).write_bytes(file.read_bytes())
    return folder


@dataclass(frozen=True)
class Package:
    manifest: Path
    manifest_pin: str
    archive: Path
    archive_pin: str


def _build(folder: Path, source: Path) -> Package:
    manifest = folder / "source.json"
    archive = folder / "control.pyz"
    receipt = _call(folder, "inventory", source, REVISION, manifest)
    manifest_pin = _hash(manifest.read_bytes())
    assert json.loads(receipt) == {"manifest_sha256": manifest_pin}
    # These fixture pins exercise the interface only. Production pins are external.
    built = _call(folder, "build", source, manifest, manifest_pin, archive)
    archive_pin = _hash(archive.read_bytes())
    assert json.loads(built) == {"manifest_sha256": manifest_pin, "archive_sha256": archive_pin}
    return Package(manifest, manifest_pin, archive, archive_pin)


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> Package:
    folder = tmp_path_factory.mktemp("isolated")
    return _build(folder, _export(folder / "integration"))


@pytest.mark.reproducibility
def test_repeat_build_contents_and_isolated_launch(package: Package, tmp_path: Path) -> None:
    source = _export(tmp_path / "export")
    for path in source.iterdir():
        os.utime(path, (1_000_000_000, 1_000_000_000))
    shadow = b'raise RuntimeError("shadow module imported")\n'
    for name in ("hashlib.py", "json.py", "sitecustomize.py", "zipfile.py", "pacd_sim.py"):
        (tmp_path / name).write_bytes(shadow)
    (tmp_path / "integration").mkdir()
    (tmp_path / "integration/__init__.py").write_bytes(shadow)
    (tmp_path / "policy-v1.json").write_bytes(b"{}")
    repeat = _build(tmp_path, source)
    assert repeat.manifest.read_bytes() == package.manifest.read_bytes()
    assert repeat.archive.read_bytes() == package.archive.read_bytes()

    with zipfile.ZipFile(repeat.archive) as archive:
        manifest = json.loads(repeat.manifest.read_bytes())
        names = {f"integration/{file.name}" for file in source.iterdir()}
        assert set(manifest["files"]) == names | {"__main__.py"}
        assert archive.namelist() == sorted(names | {"__main__.py", "integration/source.json"})
        assert archive.read("integration/source.json") == repeat.manifest.read_bytes()
        for entry in archive.infolist():
            assert entry.compress_type == zipfile.ZIP_STORED
            assert entry.date_time == (1980, 1, 1, 0, 0, 0)
        for name in names:
            data = archive.read(name)
            assert data == (SOURCES / Path(name).name).read_bytes()
            assert manifest["files"][name] == _hash(data)

    # Launch outside the source export and with conflicting import roots.
    before = set(tmp_path.rglob("*"))
    expected = (SOURCES / "policy-v1.json").read_bytes()
    verified = ("run", package.archive, package.archive_pin)
    identity = _call(tmp_path, *verified, "identity")
    assert json.loads(identity) == {
        "repository": "mthiessmeier/pacd-simulation",
        "revision": REVISION,
        "mode": "offline",
        "archive_sha256": package.archive_pin,
        "manifest_sha256": package.manifest_pin,
        "policy_sha256": _hash(expected),
        "policy_version": json.loads(expected)["version"],
        "evidence_class": "NON_REPORTABLE_DIAGNOSTIC",
    }
    assert _call(tmp_path, *verified, "policy") == expected
    assert _call(tmp_path, package.archive_pin, "identity", program=package.archive) == identity
    assert set(tmp_path.rglob("*")) == before


def test_every_packaged_module_imports_with_stdlib_only(package: Package, tmp_path: Path) -> None:
    # Exercise modules that are intentionally unreachable from the diagnostic CLI.
    probe = """
import hashlib, importlib, sys, zipfile
from pathlib import Path
archive, pin = sys.argv[1:]
if hashlib.sha256(Path(archive).read_bytes()).hexdigest() != pin:
    raise SystemExit("fixture changed")
sys.path.insert(0, archive)
with zipfile.ZipFile(archive) as bundle:
    for name in bundle.namelist():
        if name.startswith("integration/") and name.endswith(".py"):
            module = name.removesuffix("/__init__.py").removesuffix(".py")
            importlib.import_module(module.replace("/", "."))
"""
    assert _call(tmp_path, probe, package.archive, package.archive_pin, program="-c") == b""


@pytest.mark.negative
@pytest.mark.parametrize("change", ["policy", "script", "extra", "directory", "hardlink"])
def test_source_substitution(package: Package, tmp_path: Path, change: str) -> None:
    source = _export(tmp_path / "export")
    match change:
        case "policy":
            (source / "policy-v1.json").write_bytes(b"{}")
        case "script":
            (source / "rules.py").write_text('raise RuntimeError("shadow script")')
        case "extra":
            (source / "sitecustomize.py").write_bytes(b"pass")
        case "directory":
            (source / "__pycache__").mkdir()
        case "hardlink":
            (tmp_path / "alias").hardlink_to(source / "rules.py")
    out = tmp_path / "refused.pyz"
    _call(tmp_path, "build", source, package.manifest, package.manifest_pin, out, deny=True)
    assert not out.exists()


@pytest.mark.negative
def test_inventory_and_build_treat_source_as_data(tmp_path: Path) -> None:
    source = _export(tmp_path / "export")
    (source / "__init__.py").write_bytes(b'raise SystemExit("shadow import")\n')
    package = _build(tmp_path, source)
    # Never launch an unreviewed inventory, even in this negative fixture.
    with zipfile.ZipFile(package.archive) as archive:
        assert archive.read("integration/__init__.py") == (source / "__init__.py").read_bytes()


@pytest.mark.negative
def test_replaced_or_ambiguous_manifest(package: Package, tmp_path: Path) -> None:
    source = _export(tmp_path / "export")
    altered = tmp_path / "candidate.json"
    out = tmp_path / "refused.pyz"
    original = package.manifest.read_bytes()
    altered.write_bytes(original.replace(REVISION.encode(), b"b" * 40))
    _call(tmp_path, "build", source, altered, package.manifest_pin, out, deny=True)
    for bad in (
        b'{"revision":"duplicate",' + original[1:],
        original.replace(b"integration/rules.py", b"../rules.py"),
        original.replace(b"\n", b"\r\n"),
    ):
        altered.write_bytes(bad)
        _call(tmp_path, "build", source, altered, _hash(bad), out, deny=True)
    assert not out.exists()


@pytest.mark.negative
def test_unsafe_paths_and_preserved_output(package: Package, tmp_path: Path) -> None:
    source = _export(tmp_path / "export")
    out = tmp_path / "refused.pyz"
    for root in (Path("export"), source / ".." / "export"):
        _call(tmp_path, "inventory", root, REVISION, out, deny=True)
    _call(tmp_path, "inventory", source, "main", out, deny=True)
    _call(tmp_path, "inventory", source, REVISION, source / "nested", deny=True)
    assert not (source / "nested").exists() and not out.exists()
    out.write_bytes(b"retain")
    _call(tmp_path, "build", source, package.manifest, package.manifest_pin, out, deny=True)
    assert out.read_bytes() == b"retain"
    alias = tmp_path / "copy.pyz"
    alias.write_bytes(package.archive.read_bytes())
    (tmp_path / "alias").hardlink_to(alias)
    _call(tmp_path, "run", alias, package.archive_pin, "identity", deny=True)


@pytest.mark.negative
def test_separate_launcher_checks_before_import(package: Package, tmp_path: Path) -> None:
    changed = tmp_path / "substituted.pyz"
    with zipfile.ZipFile(package.archive) as src, zipfile.ZipFile(changed, "w") as dst:
        for name in src.namelist():
            raw = src.read(name)
            if name in {"__main__.py", "integration/__init__.py"}:
                raw = b'raise SystemExit("shadow code executed")\n'
            dst.writestr(name, raw)
    _call(tmp_path, "run", changed, package.archive_pin, "identity", deny=True)
    # Even a rehashed inconsistent package cannot replace the embedded manifest.
    _call(tmp_path, "run", changed, _hash(changed.read_bytes()), "identity", deny=True)
    with zipfile.ZipFile(changed, "a") as dst:
        dst.writestr("../extra.py", b"pass")
    _call(tmp_path, "run", changed, _hash(changed.read_bytes()), "identity", deny=True)
    trailer = tmp_path / "trailer.pyz"
    trailer.write_bytes(package.archive.read_bytes() + b"trailing data")
    _call(tmp_path, "run", trailer, _hash(trailer.read_bytes()), "identity", deny=True)


@pytest.mark.negative
def test_isolation_pin_and_command_required(package: Package, tmp_path: Path) -> None:
    (tmp_path / "hashlib.py").write_bytes(b'raise SystemExit("shadow import")\n')
    for prefix, program in ((("run", package.archive), BUILDER), ((), package.archive)):
        _call(tmp_path, *prefix, "identity", program=program, deny=True)
        _call(tmp_path, *prefix, "0" * 64, "identity", program=program, deny=True)
        _call(
            tmp_path,
            *prefix,
            package.archive_pin,
            "identity",
            program=program,
            flags=("-B", "-S"),
            deny=True,
        )
    for command in (("activate",), ("identity", "extra"), ("render", "10", "10"), ("sign",)):
        _call(tmp_path, "run", package.archive, package.archive_pin, *command, deny=True)


def _observation(details: list[dict[str, Any]]) -> dict[str, Any]:
    effective: list[dict[str, Any]] = []
    for index, payload in enumerate(details, start=100):
        # Model the administrator's readback from the actual actor list.
        owner = any(actor["actor_type"] == "User" for actor in payload["bypass_actors"])
        payload.update(
            id=index,
            source_type="Repository",
            source="mthiessmeier/pacd-simulation",
            current_user_can_bypass="pull_requests_only" if owner else "never",
        )
        effective.extend(
            {
                **rule,
                "ruleset_id": index,
                "ruleset_source": payload["source"],
                "ruleset_source_type": "Repository",
            }
            for rule in payload["rules"]
        )
    return {"rulesets": details, "effective": effective}


def test_offline_render_and_strict_readback(package: Package, tmp_path: Path) -> None:
    launch = ("run", package.archive, package.archive_pin)
    details = json.loads(_call(tmp_path, *launch, "render", "10", "11"))
    assert details[0]["bypass_actors"] == []
    assert details[1]["bypass_actors"][-1]["actor_id"] == 11
    data = _observation(details)
    readback = (*launch, "readback", "10", "11")
    good = _wire(data)
    assert json.loads(_call(tmp_path, *readback, stdin=good)) == {
        "mode": "offline",
        "comparison": "match",
        "ruleset_ids": [100, 101],
    }
    for bad in (
        b'{"effective":[],' + good[1:],
        _wire({**data, "extra": True}),
        _wire({**data, "effective": data["effective"][1:]}),
        good.replace(b'"never"', b'"always"'),
        good.replace(b'"never"', b'"pull_requests_only"'),
        good.replace(b'"current_user_can_bypass":"never",', b""),
        good.replace(b'"integration_id":10', b'"integration_id":12'),
        good.replace(
            b'"required_approving_review_count":1', b'"required_approving_review_count":true'
        ),
    ):
        assert bad != good
        _call(tmp_path, *readback, stdin=bad, deny=True)


def test_isolated_sole_owner_plan_and_bad_inputs(package: Package, tmp_path: Path) -> None:
    verified = ("run", package.archive, package.archive_pin)
    data = json.loads(_call(tmp_path, *verified, "personal-plan"))
    assert data["mode"] == "offline" and data["authority_granted"] is False
    assert data["settings_changes"] == []
    assert len(data["required_rules"]) == 2 and len(data["registration_settings"]) == 4
    for name in ("owner-handoff", "owner-history", "owner-preflight", "personal-preparation"):
        _call(tmp_path, *verified, name, stdin=b"{}\n", deny=True)


def test_trial_collector_needs_only_prior_installations(package: Package, tmp_path: Path) -> None:
    start = ("run", package.archive, package.archive_pin)
    policy = json.loads(_call(tmp_path, *start, "policy"))
    trial = dict(
        owner=3705277,
        owner_type="User",
        visibility="private",
        private=True,
        repository="mthiessmeier/isolated-trial",
        repository_id=10001,
        number=44,
        base_ref="refs/heads/main",
        base=REVISION,
        head="b" * 40,
        tree="c" * 40,
        policy=_hash(_call(tmp_path, *start, "policy")),
        workflow=policy["workflow_sha256"],
        archive=package.archive_pin,
        epoch=1,
        actor=1234,
        app=301,
        installation=601,
    )
    settings = dict(
        kind="personal-trial-v1",
        trial=trial,
        activated_after="2030-01-01T00:00:00Z",
        apps=dict(review=301, recovery=302, executor=303, verifier=304),
        installations=dict(review=601, recovery=602, executor=603, verifier=604),
    )

    def put(item: object) -> str:
        raw = _wire(item)
        pin = _hash(raw)
        with (tmp_path / pin).open("xb") as stream:
            stream.write(raw)
        return pin

    pin = put(settings)
    result = _call(tmp_path, *start, "personal-trial", pin, tmp_path)
    assert json.loads(result) == dict(
        mode="offline",
        action="personal-trial",
        collector=pin,
        authority_granted=False,
        deployment_ready=False,
    )
    for item in (
        dict(settings, trial=dict(trial, base="d" * 40)),
        dict(settings, rules=[1, 2]),
        dict(settings, trial=dict(trial, archive="e" * 64)),
    ):
        _call(tmp_path, *start, "personal-trial", put(item), tmp_path, deny=True)
