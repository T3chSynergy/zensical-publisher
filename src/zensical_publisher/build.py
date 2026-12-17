"""``zensical build`` im Arbeitsordner einer Website aufrufen und Warnungen einsammeln."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
WARNING_LINE = re.compile(r"^\s*Warning:\s*(?P<msg>.+?)\s*$")
LOCATION = re.compile(r"\[\s*(?P<loc>[^\[\]\s]+:\d+(?::\d+)?)\s*\]")
DEFAULT_TIMEOUT = 1800


@dataclass(frozen=True)
class BuildWarning:
    message: str
    location: str | None = None

    def __str__(self) -> str:
        return f"{self.location}: {self.message}" if self.location else self.message


@dataclass
class BuildResult:
    exit_code: int
    seconds: float
    warnings: list[BuildWarning] = field(default_factory=list)
    output: str = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def tail(self, lines: int = 20) -> str:
        return "\n".join(self.output.splitlines()[-lines:])


def parse_warnings(output: str) -> list[BuildWarning]:
    """Liest Warnungen aus der Ausgabe von Zensical (Farbcodes werden entfernt)."""
    lines = ANSI.sub("", output).splitlines()
    warnings = []
    for i, line in enumerate(lines):
        if match := WARNING_LINE.match(line):
            location = None
            for follow in lines[i + 1 : i + 3]:
                if loc := LOCATION.search(follow):
                    location = loc.group("loc")
                    break
            warnings.append(BuildWarning(match.group("msg"), location))
    return warnings


def run_build(project_dir: Path, *, strict: bool, timeout: int = DEFAULT_TIMEOUT) -> BuildResult:
    """Baut die Website in ``project_dir`` (mit ``zensical.toml``) sauber neu."""
    cmd = [sys.executable, "-m", "zensical", "build", "--clean"]
    if strict:
        cmd.append("--strict")
    env = {**os.environ, "NO_COLOR": "1", "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    start = time.monotonic()
    try:
        proc = subprocess.run(  # noqa: S603 - feste Argumente, kein Shell-Aufruf
            cmd,
            cwd=project_dir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        output = ANSI.sub("", str(exc.stdout or "") + str(exc.stderr or ""))
        return BuildResult(124, time.monotonic() - start, output=output + "\nZeitüberschreitung")
    output = ANSI.sub("", proc.stdout + proc.stderr)
    return BuildResult(proc.returncode, time.monotonic() - start, parse_warnings(output), output)
