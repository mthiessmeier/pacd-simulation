"""Strict receipt bytes and detached OpenSSH verification for a trusted caller.

The deployment supplies the trusted key, executable, and isolated process (including
temporary storage). This module grants no role, freshness, or authorization.
"""

import base64
import json
import os
import subprocess
import tempfile
from pathlib import Path

_NAMESPACE = "pacd-integration-v1"
_IDENTITY = "receipt"
_ALGORITHM = b"ssh-ed25519"


def _checked(value: object) -> object:
    if value is None or type(value) is bool:
        return value
    if type(value) is int and abs(value) < 2**53:
        return value
    if type(value) is str:
        value.encode("utf-8")  # Reject surrogates, including aliases of valid scalar pairs.
        return value
    if type(value) is list:
        return [_checked(item) for item in value]
    if type(value) is dict:
        result: dict[str, object] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("expected a string key")
            key.encode("utf-8")
            result[key] = _checked(item)
        return result
    raise ValueError("unsupported receipt value")


def canonical(payload: object) -> bytes:
    """Sort keys by Unicode code point, escape to ASCII, and terminate with one LF."""
    try:
        text = json.dumps(
            _checked(payload),
            sort_keys=True,
            ensure_ascii=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return (text + "\n").encode("ascii")
    except (ValueError, RuntimeError):
        raise ValueError("invalid integration receipt") from None


def _field(data: bytes) -> bytes:
    return len(data).to_bytes(4, "big") + data


def _decode(encoded: str) -> bytes:
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise ValueError("invalid SSH encoding") from None
    if base64.b64encode(data).decode("ascii") != encoded:
        raise ValueError("noncanonical SSH encoding")
    return data


def _public_blob(public_key: str) -> bytes:
    # 12 characters for the prefix and 68 for the two SSH fields (51 bytes).
    # No signer options, comments or extra lines.
    if (
        type(public_key) is not str
        or len(public_key) != 80
        or not public_key.startswith("ssh-ed25519 ")
    ):
        raise ValueError("invalid integration key")
    data = _decode(public_key.removeprefix("ssh-ed25519 "))
    if len(data) != 51 or data != _field(_ALGORITHM) + _field(data[-32:]):
        raise ValueError("invalid integration key")
    return data


def validate_key(public_key: str) -> None:
    """Check the canonical Ed25519 public-key encoding. Enrollment is external."""
    _public_blob(public_key)


def _signature(signature: str, key: bytes) -> bytes:
    """Accept one OpenSSH block wrapped at 70 columns, with an optional last newline."""
    if type(signature) is not str or len(signature) > 1024:
        raise ValueError("invalid signature")
    newline = "\r\n" if "\r" in signature else "\n"
    lines = signature.removesuffix(newline).split(newline)
    if (
        len(lines) < 3
        or lines[0] != "-----BEGIN SSH SIGNATURE-----"
        or lines[-1] != "-----END SSH SIGNATURE-----"
        or any(len(line) != 70 for line in lines[1:-2])
        or not 1 <= len(lines[-2]) <= 70
    ):
        raise ValueError("invalid signature armor")

    # Require a single SSHSIG v1 record with no reserved data or trailing fields.
    # OpenSSH alone verifies the signature over the exact input bytes.
    record = _decode("".join(lines[1:-1]))
    prefix = b"SSHSIG\x00\x00\x00\x01" + _field(key) + _field(_NAMESPACE.encode()) + _field(b"")
    suffix = _field(_field(_ALGORITHM) + _field(record[-64:]))
    if not any(record == prefix + _field(digest) + suffix for digest in (b"sha512", b"sha256")):
        raise ValueError("invalid signature record")
    return ("\n".join(lines) + "\n").encode("ascii")


def _private_file(folder: str, contents: bytes) -> Path:
    # Exclusive creation, owner-only on POSIX. Close before Windows OpenSSH
    # reopens the file. The enclosing TemporaryDirectory owns cleanup.
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
        stream.write(contents)
        return Path(stream.name)


def verify(public_key: str, message: bytes, signature: str, *, executable: Path) -> None:
    """Raise ValueError unless the deployment's local OpenSSH verifier succeeds."""
    try:
        armor = _signature(signature, _public_blob(public_key))
        name = "ssh-keygen.exe" if os.name == "nt" else "ssh-keygen"
        if (
            type(message) is not bytes
            or not isinstance(executable, Path)
            or not executable.is_absolute()
            or executable.anchor.startswith(("\\\\", "//"))
            or executable.name != name
            or executable.resolve(strict=True) != executable
            or not executable.is_file()
        ):
            raise ValueError("invalid verifier input")

        # Python 3.13+ creates a private directory (0700, restricted ACL on Windows).
        with tempfile.TemporaryDirectory(prefix="pacd-verify-") as folder:
            signers = _private_file(folder, f"{_IDENTITY} {public_key}\n".encode("ascii"))
            detached = _private_file(folder, armor)
            env = {"TMP": folder, "TEMP": folder, "TMPDIR": folder}
            if os.name == "nt":
                # Windows OpenSSH needs ProgramData. Keep its lookup inside custody.
                env.update(SystemRoot=os.environ["SystemRoot"], ProgramData=folder)
            subprocess.run(
                [
                    executable,
                    "-Y",
                    "verify",
                    "-f",
                    signers,
                    "-I",
                    _IDENTITY,
                    "-n",
                    _NAMESPACE,
                    "-s",
                    detached,
                ],
                cwd=folder,
                env=env,
                input=message,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=True,
            )
    except (KeyError, ValueError, OSError, subprocess.SubprocessError):
        raise ValueError("integration signature verification failed") from None
