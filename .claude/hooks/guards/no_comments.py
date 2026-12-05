# Copyright (C) 2026 jpkrajewski

import subprocess
import sys
lazy from pathlib import Path

from guards.event import ROOT, Guard, HookEvent, Verdict, block

NAME = "no_comments"
CHECKER = ROOT / "scripts" / "check_no_comments.py"
GETATTR_CHECKER = ROOT / "scripts" / "check_no_getattr.py"
CHECK_TIMEOUT_S = 30
FOUND = (
    "NO COMMENTS, NO DOCSTRINGS, EVER (owner 2026-11-20): "
    "{spots}. Remove them; a descriptive name says it. "
    "Only machine directives stay (# noqa, # type: "
    "ignore, # fmt:, # pragma, # silent: <reason>)."
)


def spots_of(paths: list[str], script: Path = CHECKER) -> list[str]:
    done = subprocess.run(
        [sys.executable, str(script), *paths],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=CHECK_TIMEOUT_S,
        check=False,
    )
    spots = done.stdout.splitlines()
    if done.returncode == 0 or (done.returncode == 1 and spots):
        return spots
    raise subprocess.CalledProcessError(
        done.returncode,
        script.name,
        stderr=done.stderr,
    )


def check(event: HookEvent) -> Verdict | None:
    if not event.relative:
        return None
    spots = spots_of([event.relative])
    return block(NAME, FOUND.format(spots=", ".join(spots))) if spots else None


GUARD = Guard(
    name=NAME,
    events=frozenset({"PostToolUse"}),
    tools=frozenset({"Edit", "Write", "MultiEdit"}),
    check=check,
)
