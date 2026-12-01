# Copyright (C) 2026 jpkrajewski

import os
import shlex
import subprocess

from pydantic import BaseModel, ConfigDict

from guards.event import ROOT, Guard, HookEvent, Verdict, block

NAME = "semgrep_rules"
SEMGREP = "uvx --quiet --python 3.13 semgrep@1.187.0"
FLAGS = ("--metrics=off", "--disable-version-check", "-q", "--emacs")
RULE_TESTS = ".semgrep/"
TIMEOUT_S = 12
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


def semgrep_cli() -> list[str]:
    return shlex.split(os.environ.get("CLAUDE_GUARDS_SEMGREP") or SEMGREP)


def started(ruleset: Ruleset, path: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        ruleset.command(path),
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )


def finished(ruleset: Ruleset, scan: subprocess.Popen[str]) -> Scanned:
    try:
        output, error = scan.communicate(timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        scan.kill()
        scan.communicate()
        raise
    return Scanned(ruleset=ruleset, code=scan.returncode, output=output, error=error)


def scanned_in_parallel(path: str) -> list[Scanned]:
    running: list[subprocess.Popen[str]] = []
    try:
        for ruleset in RULESETS:
            running.append(started(ruleset, path))
        results: list[Scanned] = []
        for ruleset, scan in zip(RULESETS, running, strict=True):
            results.append(finished(ruleset, scan))
    except subprocess.TimeoutExpired:
        for scan in running:
            scan.kill()
        raise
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
