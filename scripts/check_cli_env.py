"""Does an installed CLI environment hold the versions uv.lock pins?

The daily's ``supernote`` command runs outside the repo's venv, so it can resolve its
dependencies on its own and drift from the lock: on 7 Dec 2026 its Pillow was 13.0.0
against the lock's 12.2.0, and the same page text wrapped differently on the daily and
on the daemons. This check exports the lock (never a hand-copied list), asks the given
interpreter what it has installed, and fails on every version that differs or is absent.

    uv run python scripts/check_cli_env.py            # the installed CLI environment
    uv run python scripts/check_cli_env.py --python .venv/bin/python
    uv run python scripts/check_cli_env.py --pins pins.txt   # a saved export
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIN = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9._+!-]+)\s*(?:;\s*(.*))?$"
)
EXPORT = (
    "uv",
    "export",
    "--frozen",
    "--no-dev",
    "--no-emit-project",
    "--no-emit-workspace",
    "--no-header",
    "--no-annotate",
    "--no-hashes",
    "--format",
    "requirements-txt",
)  # the lock as a constraints file: pins only, no hashes, no annotations
VERSIONS_CODE = """\
import importlib.metadata as m, json, sys
out = {}
for name in json.loads(sys.argv[1]):
    try:
        out[name] = m.version(name)
    except m.PackageNotFoundError:
        pass
print(json.dumps(out))
"""


def pins_of(text: str) -> dict[str, str]:
    """name -> version for every exported pin whose environment marker holds here."""
    from packaging.markers import Marker

    pins: dict[str, str] = {}
    for line in text.splitlines():
        match = PIN.match(line)
        if not match:
            continue
        name, version, marker = match.groups()
        if marker and not Marker(marker).evaluate():
            continue
        pins[name.lower()] = version
    return pins


def lock_pins(root: Path = ROOT) -> dict[str, str]:
    exported = subprocess.run(
        EXPORT, cwd=root, check=True, capture_output=True, text=True
    )
    return pins_of(exported.stdout)


def installed_versions(python: Path, names: list[str]) -> dict[str, str]:
    """What `python` has installed, asked of that interpreter itself."""
    asked = subprocess.run(
        [str(python), "-c", VERSIONS_CODE, json.dumps(names)],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(asked.stdout)


def mismatches(pins: dict[str, str], version_of) -> list[str]:
    """One line per pin that is installed at another version, or not installed."""
    bad: list[str] = []
    for name, want in sorted(pins.items()):
        have = version_of(name)
        if have is None:
            bad.append(f"{name}: not installed, lock pins {want}")
        elif have != want:
            bad.append(f"{name}: {have} installed, lock pins {want}")
    return bad


def tool_python() -> Path:
    tool_dir = subprocess.run(
        ["uv", "tool", "dir"], check=True, capture_output=True, text=True
    ).stdout.strip()
    return Path(tool_dir) / "paia-supernote" / "bin" / "python"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--python", type=Path, default=None, help="the interpreter to check"
    )
    parser.add_argument(
        "--pins", type=Path, default=None, help="a saved export to check against"
    )
    args = parser.parse_args(argv)

    python = args.python or tool_python()
    if not python.exists():
        print(f"no CLI environment at {python}; run scripts/install-cli.sh")
        return 2
    pins = pins_of(args.pins.read_text()) if args.pins else lock_pins()
    have = installed_versions(python, list(pins))
    bad = mismatches(pins, have.get)
    if bad:
        print(f"{python} does not hold uv.lock:")
        for line in bad:
            print(f"  {line}")
        print("run scripts/install-cli.sh to reinstall under the lock")
        return 1
    print(f"ok: {len(pins)} packages match uv.lock ({python})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
