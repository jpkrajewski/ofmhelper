# Copyright (C) 2026 jpkrajewski

import os
import shlex
import subprocess

from guards.event import ROOT, Guard, HookEvent, Verdict, block

NAME = "semgrep_rules"
SEMGREP = "uvx --quiet --python 3.13 semgrep@1.187.0"
SCAN = [
    "scan",
    "--config",
    ".semgrep.yml",
    "--metrics=off",
    "--disable-version-check",
    "-q",
    "--emacs",
]
TIMEOUT_S = 60
FOUND = (
    "Owner's semgrep rules (.semgrep.yml) broken in {path}:\n{findings}\n"
    "whole repo: bash scripts/semgrep.sh -> reports/semgrep/latest.txt"
)
FAILED = "semgrep could not check {path} (exit {code}): {error}"
NOT_RUN = "semgrep could not check {path}: {error}"


def semgrep_cli() -> list[str]:
    return shlex.split(os.environ.get("CLAUDE_GUARDS_SEMGREP") or SEMGREP)


def scanned(path: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*semgrep_cli(), *SCAN, path],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_S,
        check=False,
    )


def check(event: HookEvent) -> Verdict | None:
    path = event.relative
    if not path.endswith(".py"):
        return None
    try:
        ran = scanned(path)
    except (OSError, subprocess.TimeoutExpired) as error:
        return block(NAME, NOT_RUN.format(path=path, error=error))
    if ran.returncode != 0:
        failure = FAILED.format(path=path, code=ran.returncode, error=ran.stderr[-500:])
        return block(NAME, failure)
    findings = ran.stdout.strip()
    return block(NAME, FOUND.format(path=path, findings=findings)) if findings else None


GUARD = Guard(
    name=NAME,
    events=frozenset({"PostToolUse"}),
    tools=frozenset({"Edit", "Write", "MultiEdit"}),
    check=check,
)
