# Copyright (C) 2026 jpkrajewski

import os
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from guards.event import ROOT, Guard, HookEvent, Verdict, block

NAME = "semgrep_rules"
SEMGREP = "uvx --quiet --python 3.13 semgrep@1.187.0"
FLAGS = ("--metrics=off", "--disable-version-check", "-q", "--emacs")
RULE_TESTS = ".semgrep/"
TIMEOUT_S = 50.0
SETTINGS_VARIABLE = "SEMGREP_SETTINGS_FILE"
SETTINGS_FILE = "settings.yml"
SETTINGS_PREFIX = "semgrep-settings-"
WHOLE_REPO = "whole repo: bash scripts/semgrep.sh -> reports/semgrep/latest.txt"
FAILED = "semgrep could not check {path} (exit {code}): {error}"
NOT_RUN = "semgrep could not check {path}: {error}"


class Ruleset(BaseModel):
    model_config = ConfigDict(frozen=True)

    config: str
    since_head: bool
    heading: str

    def command(self, path: str) -> list[str]:
        baseline = ["--baseline-commit", "HEAD"] if self.since_head else []
        return [
            *semgrep_cli(),
            "scan",
            "--config",
            self.config,
            *baseline,
            *FLAGS,
            path,
        ]


class Scanned(BaseModel):
    ruleset: Ruleset
    code: int
    output: str
    error: str


RULESETS = (
    Ruleset(
        config=".semgrep.yml",
        since_head=False,
        heading="Owner's semgrep rules (.semgrep.yml) broken in {path}:",
    ),
    Ruleset(
        config=".semgrep/new-code.yml",
        since_head=True,
        heading=(
            "New slop (.semgrep/new-code.yml, only what this change adds since HEAD)"
            " in {path}:"
        ),
    ),
)


def timeout_s() -> float:
    given = os.environ.get("CLAUDE_GUARDS_SEMGREP_TIMEOUT_S", "")
    if given.isdecimal() and int(given) > 0:
        return float(given)
    return TIMEOUT_S


def semgrep_cli() -> list[str]:
    return shlex.split(os.environ.get("CLAUDE_GUARDS_SEMGREP") or SEMGREP)


def started(ruleset: Ruleset, path: str, settings_root: str) -> subprocess.Popen[str]:
    environment = os.environ.copy()
    own_settings = Path(tempfile.mkdtemp(dir=settings_root)) / SETTINGS_FILE
    environment[SETTINGS_VARIABLE] = str(own_settings)
    return subprocess.Popen(
        ruleset.command(path),
        cwd=ROOT,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


def finished(
    ruleset: Ruleset,
    scan: subprocess.Popen[str],
    deadline: float,
) -> Scanned:
    left = max(deadline - time.monotonic(), 0.1)
    output, error = scan.communicate(timeout=left)
    return Scanned(ruleset=ruleset, code=scan.returncode, output=output, error=error)


def scanned_in_parallel(path: str) -> list[Scanned]:
    deadline = time.monotonic() + timeout_s()
    running: list[subprocess.Popen[str]] = []
    with tempfile.TemporaryDirectory(prefix=SETTINGS_PREFIX) as settings_root:
        try:
            for ruleset in RULESETS:
                running.append(started(ruleset, path, settings_root))
            results: list[Scanned] = []
            for ruleset, scan in zip(RULESETS, running, strict=True):
                results.append(finished(ruleset, scan, deadline))
        finally:
            for scan in running:
                if scan.poll() is None:
                    scan.kill()
                    scan.wait()
    return results


def check(event: HookEvent) -> Verdict | None:
    path = event.relative
    if not path.endswith(".py") or path.startswith(RULE_TESTS):
        return None
    try:
        results = scanned_in_parallel(path)
    except (OSError, subprocess.TimeoutExpired) as error:
        return block(NAME, NOT_RUN.format(path=path, error=error))
    found: list[str] = []
    for result in results:
        if result.code != 0:
            failure = FAILED.format(
                path=path,
                code=result.code,
                error=result.error[-500:],
            )
            return block(NAME, failure)
        if result.output.strip():
            heading = result.ruleset.heading.format(path=path)
            found.append(f"{heading}\n{result.output.strip()}")
    if not found:
        return None
    found.append(WHOLE_REPO)
    return block(NAME, "\n\n".join(found))


GUARD = Guard(
    name=NAME,
    events=frozenset({"PostToolUse"}),
    tools=frozenset({"Edit", "Write", "MultiEdit"}),
    check=check,
)
