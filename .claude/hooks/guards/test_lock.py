# Copyright (C) 2026 jpkrajewski

import subprocess

from guards.event import (
    ROOT,
    TEST_LOCK,
    Guard,
    HookEvent,
    Verdict,
    deny,
    live_writers,
    test_run_since,
)
from guards.shell import SHELL_PROGRAMS, program_name, shell_statements

NAME = "test_lock"
EDITS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
SHELLS = frozenset({"Bash", "PowerShell"})
OTHER_BUILDERS = (
    "{count} other builders edit this checkout: finish your edits and report; "
    "the main session runs the tests once all are done."
)
GIT_TIMEOUT_S = 5
WAIT = (
    "scripts/test.sh is running (since {since}): a "
    "half-written file under src/ or tests/ breaks "
    "its collection and the whole run ends NOT "
    "GREEN. Wait for it to end, or stop it first."
)
PUSH_WAIT = (
    "The pre-push suite is running (since {since}): "
    "pre-commit refuses the push when a tracked "
    "file changes during its run, so {path} waits. "
    "Edit only untracked paths (new files, "
    "reports/) until it ends."
)


def running_preset() -> str:
    try:
        first = TEST_LOCK.read_text(encoding="utf-8").split(maxsplit=1)
    except FileNotFoundError:  # silent: the run ended meanwhile
        return ""
    return first[0] if first else ""


def tracked_by_git(relative: str) -> bool:
    try:
        done = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "--error-unmatch", "--", relative],
            capture_output=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (
        OSError,
        subprocess.TimeoutExpired,
    ):  # silent: unknown = tracked, the edit waits
        return True
    return done.returncode == 0


def runs_test_script(event: HookEvent) -> bool:
    for statement in shell_statements(event):
        if program_name(statement.words[0]) == "test.sh":
            return True
        launched = statement.program in SHELL_PROGRAMS and len(statement.words) > 1
        if launched and program_name(statement.words[1]) == "test.sh":
            return True
    return False


def refused_shared_test_run(event: HookEvent) -> Verdict | None:
    if not event.agent_id or not runs_test_script(event):
        return None
    writers = live_writers(event)
    others = len(writers) - writers.count(event.agent_id)
    if not others:
        return None
    return deny(NAME, OTHER_BUILDERS.format(count=others))


def refused_edit_during_run(event: HookEvent) -> Verdict | None:
    since = test_run_since()
    if not event.relative or not since:
        return None
    if running_preset() == "push":
        if tracked_by_git(event.relative):
            return deny(NAME, PUSH_WAIT.format(since=since, path=event.relative))
        return None
    if event.relative.startswith(("src/", "tests/")):
        return deny(NAME, WAIT.format(since=since))
    return None


def check(event: HookEvent) -> Verdict | None:
    if event.tool_name in SHELLS:
        return refused_shared_test_run(event)
    return refused_edit_during_run(event)


GUARD = Guard(
    name=NAME,
    events=frozenset({"PreToolUse"}),
    tools=frozenset({*EDITS, *SHELLS}),
    check=check,
)
