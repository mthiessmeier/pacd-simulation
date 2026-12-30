"""Measure the coverage denominator on a separate, unprivileged analyst runner.

Run the reviewed copy under the locked interpreter with -I. The input is a
read-only UTF-8 export of the exact Git blobs, including the source tree.
Never import the project, load its config into coverage.py or run tests here.
"""

from __future__ import annotations

import hashlib
import json
import platform
import sys
import tomllib
from pathlib import Path
from typing import Any

import coverage
from coverage.misc import join_regex
from coverage.parser import PythonParser


def digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256((data + "\n").encode("ascii")).hexdigest()


def measure(root: Path) -> dict[str, Any]:
    project = (root / "pyproject.toml").read_bytes()
    lock = (root / "uv.lock").read_bytes()
    python = (root / ".python-version").read_text(encoding="ascii").strip()
    options = tomllib.loads(project.decode())["tool"]["coverage"]
    versions = [
        p["version"] for p in tomllib.loads(lock.decode())["package"] if p["name"] == "coverage"
    ]
    if (
        versions != [coverage.__version__]
        or python != platform.python_version()
        or options
        != {
            "run": {"branch": True, "source": ["pacd_sim"]},
            "report": {"show_missing": True, "skip_covered": False},
        }
    ):
        raise ValueError("unreviewed analyzer or coverage configuration")
    analyzer = coverage.Coverage(config_file=False, branch=True, data_file=None)
    exclude = join_regex(analyzer.get_exclude_list("exclude"))
    sources = {}
    surface = {}
    for path in sorted((root / "src").rglob("*.py")):
        if path.is_symlink() or path.resolve(strict=True) != path:
            raise ValueError("indirect input")
        name = path.relative_to(root).as_posix()
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        blob = hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest()
        sources[name] = dict(blob=blob, lines=len(text.splitlines()))
        parser = PythonParser(text=text, filename=name, exclude=exclude)
        parser.parse_source()
        exits = parser.exit_counts()
        arcs = sorted(
            [a, b] for a, b in parser.arcs() if exits.get(a, 0) > 1 and b not in parser.excluded
        )
        surface[name] = dict(
            lines=sorted(parser.statements), arcs=arcs, excluded=sorted(parser.excluded)
        )
    if not sources:
        raise ValueError("missing package")
    key = digest(
        dict(
            sources=sources,
            python=python,
            coverage=coverage.__version__,
            project=hashlib.sha256(project).hexdigest(),
            lock=hashlib.sha256(lock).hexdigest(),
        )
    )
    return dict(coverage_surfaces={key: digest(surface)}, inventory=surface)


if __name__ == "__main__":
    (directory,) = sys.argv[1:]
    print(json.dumps(measure(Path(directory).resolve(strict=True)), sort_keys=True))
