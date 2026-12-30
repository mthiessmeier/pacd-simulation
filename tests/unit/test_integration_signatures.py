"""Exercise the isolated verifier with a public, synthetic OpenSSH test vector."""

import base64
import importlib.util
import os
import subprocess
from pathlib import Path
from types import ModuleType
from typing import Never

import pytest
from conftest import REPO_ROOT

# Disposable test identity, never enrolled. Only public verification material is retained.
_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJkt/VfJE1EnHNEvOOU2pRZMx0WqQtUm+IDwQhOOeamz"
_MESSAGE = b'{"candidate":"synthetic","sequence":3}\n'
_SIGNATURE = """-----BEGIN SSH SIGNATURE-----
U1NIU0lHAAAAAQAAADMAAAALc3NoLWVkMjU1MTkAAAAgmS39V8kTUScc0S845TalFkzHRa
pC1Sb4gPBCE455qbMAAAATcGFjZC1pbnRlZ3JhdGlvbi12MQAAAAAAAAAGc2hhNTEyAAAA
UwAAAAtzc2gtZWQyNTUxOQAAAEAtznl/888QCt09MhKRJZyWP/KtgqbZCRb8V20Ixi99ER
VLDFu1ktL/crUC6Oq0gHjMezej19r7KTKvXeGadYAN
-----END SSH SIGNATURE-----
"""
_SHA256 = """-----BEGIN SSH SIGNATURE-----
U1NIU0lHAAAAAQAAADMAAAALc3NoLWVkMjU1MTkAAAAgmS39V8kTUScc0S845TalFkzHRa
pC1Sb4gPBCE455qbMAAAATcGFjZC1pbnRlZ3JhdGlvbi12MQAAAAAAAAAGc2hhMjU2AAAA
UwAAAAtzc2gtZWQyNTUxOQAAAEBR+2cJK3Qvw757USj520HZnbY83uS5TFdwcx84XyPBEq
j6tVvC22IVfoJSlT1ZSZe9pqIIs9SyFix6HkouRtIF
-----END SSH SIGNATURE-----
"""
_KEYGEN = (
    Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh-keygen.exe"
    if os.name == "nt"
    else Path("/usr/bin/ssh-keygen")
)


@pytest.fixture(scope="module")
def attest() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "attest", REPO_ROOT / "tools/integration/attest.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _record() -> bytes:
    return base64.b64decode("".join(_SIGNATURE.splitlines()[1:-1]), validate=True)


def _armor(data: bytes) -> str:
    body = base64.b64encode(data).decode("ascii")
    lines = [body[i : i + 70] for i in range(0, len(body), 70)]
    return "\n".join(["-----BEGIN SSH SIGNATURE-----", *lines, "-----END SSH SIGNATURE-----", ""])


def _forbid_launch(*args: object, **kwargs: object) -> Never:
    pytest.fail("invalid input reached the verifier")


def test_receipt_encoding(attest: ModuleType) -> None:
    value = {
        "z": {"second": True, "first": None},
        "a": ["\n\u00e9\U0001f600", False, -(2**53 - 1), 2**53 - 1],
        "\u00e9": "e\u0301",
    }
    assert attest.canonical(value) == (
        b'{"a":["\\n\\u00e9\\ud83d\\ude00",false,-9007199254740991,9007199254740991],'
        b'"z":{"first":null,"second":true},"\\u00e9":"e\\u0301"}\n'
    )
    assert attest.canonical(None) == b"null\n"
    assert attest.canonical({"sequence": 3, "candidate": "synthetic"}) == _MESSAGE


@pytest.mark.parametrize(
    "invalid",
    [
        2**53,
        -(2**53),
        1.0,
        -0.0,
        float("nan"),
        float("inf"),
        float("-inf"),
        {1: "alias"},
        {"\ud800": 1},
        "\ud83d\ude00",
        (0,),
        b"bytes",
        {1, 2},
    ],
)
def test_invalid_nested_values(attest: ModuleType, invalid: object) -> None:
    with pytest.raises(ValueError):
        attest.canonical({"nested": [invalid]})


def test_circular_receipt_is_invalid(attest: ModuleType) -> None:
    cycle: list[object] = []
    cycle.append(cycle)
    with pytest.raises(ValueError):
        attest.canonical(cycle)


def test_real_openssh_verification(attest: ModuleType) -> None:
    attest.validate_key(_KEY)
    for signature in (_SIGNATURE, _SHA256.replace("\n", "\r\n"), _SIGNATURE.rstrip("\n")):
        attest.verify(_KEY, _MESSAGE, signature, executable=_KEYGEN)


def test_real_openssh_denies_tampering(attest: ModuleType) -> None:
    for wrong in (
        _MESSAGE.replace(b"3", b"4"),
        _MESSAGE[:-1],
        _MESSAGE.replace(b"\n", b"\r\n"),
        _MESSAGE + b"\0",
        b"",
    ):
        with pytest.raises(ValueError):
            attest.verify(_KEY, wrong, _SIGNATURE, executable=_KEYGEN)
    record = _record()
    altered = _armor(record[:-1] + bytes([record[-1] ^ 1]))
    with pytest.raises(ValueError):
        attest.verify(_KEY, _MESSAGE, altered, executable=_KEYGEN)


def test_only_bare_ed25519_keys(attest: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", _forbid_launch)
    raw = base64.b64decode(_KEY.split()[1])
    for invalid in (
        None,
        _KEY.encode(),
        _KEY + "\n",
        " " + _KEY,
        _KEY + " comment",
        _KEY + "\nother " + _KEY,
        'namespaces="*" ' + _KEY,
        _KEY.replace(" ", "\t"),
        _KEY.replace("ssh-ed25519", "ssh-rsa"),
        _KEY[:-1] + "!",
        _KEY[:-1] + "\u00e9",
        _KEY[:-1] + "=",
        _KEY + "AAAA",
        "ssh-ed25519 " + base64.b64encode(raw.replace(b"ssh-ed25519", b"ssh-invalid")).decode(),
        "ssh-ed25519 " + base64.b64encode(raw.replace(b"\x00\x00\x00 ", b"\0\0\0!")).decode(),
    ):
        with pytest.raises(ValueError):
            attest.validate_key(invalid)
        with pytest.raises(ValueError):
            attest.verify(invalid, _MESSAGE, _SIGNATURE, executable=_KEYGEN)


def test_malformed_records_never_launch(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "run", _forbid_launch)
    data = _record()
    assert _armor(data) == _SIGNATURE
    for invalid in (
        None,
        _SIGNATURE.encode(),
        "x" * 1025,
        _SIGNATURE + _SIGNATURE,
        _SIGNATURE + "\n",
        _SIGNATURE + "\0",
        "ignored\n" + _SIGNATURE,
        _SIGNATURE.replace("\n", "\r\n", 1),
        _SIGNATURE.replace("\n", "\n ", 1),
        _SIGNATURE[:32] + "!" + _SIGNATURE[33:],
        _armor(data + b"\x00"),
        _armor(data[:-1]),
        _armor(data.replace(b"pacd-integration-v1", b"pacd-integration-v2")),
        _armor(data.replace(b"-v1\0\0\0\0", b"-v1\0\0\0\1!")),
        _armor(data.replace(b"sha512", b"sha000")),
        _armor(data.replace(b"SSHSIG", b"SSHSIX")),
        _armor(data[:9] + b"\x02" + data[10:]),
    ):
        with pytest.raises(ValueError):
            attest.verify(_KEY, _MESSAGE, invalid, executable=_KEYGEN)
    alternate = _KEY[:-1] + ("A" if _KEY[-1] != "A" else "B")
    attest.validate_key(alternate)
    with pytest.raises(ValueError):
        attest.verify(alternate, _MESSAGE, _SIGNATURE, executable=_KEYGEN)


def test_verifier_requires_bytes_and_absolute_program(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(subprocess, "run", _forbid_launch)
    for invalid in (
        None,
        str(_KEYGEN),
        Path(_KEYGEN.name),
        tmp_path / _KEYGEN.name,
        Path(__file__),
    ):
        with pytest.raises(ValueError):
            attest.verify(_KEY, _MESSAGE, _SIGNATURE, executable=invalid)
    for invalid_message in (_MESSAGE.decode(), bytearray(_MESSAGE), None):
        with pytest.raises(ValueError):
            attest.verify(_KEY, invalid_message, _SIGNATURE, executable=_KEYGEN)


def test_storage_failure_denies_verification(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied(*args: object, **kwargs: object) -> Never:
        raise PermissionError("unavailable")

    monkeypatch.setattr(subprocess, "run", _forbid_launch)
    monkeypatch.setattr(attest.tempfile, "NamedTemporaryFile", denied)
    with pytest.raises(ValueError, match="^integration signature verification failed$"):
        attest.verify(_KEY, _MESSAGE, _SIGNATURE, executable=_KEYGEN)


@pytest.mark.parametrize("failure", ["timeout", "unavailable", "nonzero"])
def test_private_verification_and_failure_cleanup(
    attest: ModuleType, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    seen: list[Path] = []

    def intercept(
        command: list[Path | str],
        *,
        cwd: str,
        env: dict[str, str],
        input: bytes,
        stdout: int,
        stderr: int,
        timeout: int,
        check: bool,
    ) -> Never:
        directory = Path(cwd)
        seen.append(directory)
        signers = Path(command[4])
        signature = Path(command[10])
        assert command == [
            _KEYGEN,
            "-Y",
            "verify",
            "-f",
            signers,
            "-I",
            "receipt",
            "-n",
            "pacd-integration-v1",
            "-s",
            signature,
        ]
        assert set(directory.iterdir()) == {signers, signature}
        assert signers.read_bytes() == f"receipt {_KEY}\n".encode()
        assert signature.read_bytes() == _SIGNATURE.encode()
        allowed = {"TMP": cwd, "TEMP": cwd, "TMPDIR": cwd}
        if os.name == "nt":
            allowed.update(SystemRoot=os.environ["SystemRoot"], ProgramData=cwd)
        else:
            assert directory.stat().st_mode & 0o077 == 0
            assert signers.stat().st_mode & 0o077 == 0
            assert signature.stat().st_mode & 0o077 == 0
        assert env == allowed
        assert input == _MESSAGE and stdout == stderr == subprocess.DEVNULL
        assert check and 0 < timeout <= 10
        if failure == "timeout":
            raise subprocess.TimeoutExpired("test", timeout)
        if failure == "unavailable":
            raise PermissionError("unavailable")
        raise subprocess.CalledProcessError(1, "test")

    monkeypatch.setattr(subprocess, "run", intercept)
    with pytest.raises(ValueError, match="^integration signature verification failed$") as denied:
        attest.verify(_KEY, _MESSAGE, _SIGNATURE, executable=_KEYGEN)
    assert denied.value.__suppress_context__
    assert len(seen) == 1 and not seen[0].exists()
