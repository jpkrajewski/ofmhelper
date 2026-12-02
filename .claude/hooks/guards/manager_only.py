# Copyright (C) 2026 jpkrajewski

import re

from guards.event import ROOT, Guard, HookEvent, Markers, Verdict, deny
from guards.git import outside_this_repo, subcommand
from guards.shell import Statement, program_name, shell_statements
from guards.shell_writes import SCRIPTED_WRITE

NAME = "manager_only"
OVERRIDE_MARKER = "manager-may-edit"
OVERRIDE_WORDS = re.compile(r"\bmanager may edit\b", re.IGNORECASE)
REFUSED = (
    "The main session is the manager (CLAUDE.md ROLES, manager skill): brief an "
    "agent for this change. Your job: evidence, research, brief, judge, report."
)
EDITS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
SHELLS = frozenset({"Bash", "PowerShell"})
AGENT_GIT = frozenset({"commit", "push", "add", "apply"})
DOC_PATH = re.compile(r"(?:^|/)CLAUDE\.md$")
CODE_PATH = re.compile(
    r"^(?:src|tests|scripts|alembic|\.claude/hooks|\.github)/|^\.semgrep"
    r"|^(?:pyproject\.toml|uv\.lock)$|(?:^|/)(?:Dockerfile|docker-compose)[^/]*$"
    r"|\.(?:py|js|css|html|sql)$",
)
ABSOLUTE = re.compile(r"^(?:[A-Za-z]:)?/|^~")
REDIRECT = re.compile(r"^\d?>>?(.*)$")
COPIES = frozenset({"cp", "mv"})
CONTENT_WRITERS = frozenset({"tee", "set-content", "out-file", "add-content"})
IN_PLACE = frozenset({"sed", "perl"})
PYTHON = re.compile(r"\bpython(?:3(?:\.\d+)?)?(?:\.exe)?\b", re.IGNORECASE)
PYTHON_TARGETS = (
    re.compile(
        r"Path\(\s*r?([\"'])(?P<path>[^\"']+)\1\s*\)\s*\.\s*write_(?:text|bytes)",
    ),
    re.compile(r"open\(\s*r?([\"'])(?P<path>[^\"']+)\1\s*,\s*r?[\"'][wax]"),
    re.compile(r"(?:shutil|os)\.\w+\([^,()]+,\s*r?([\"'])(?P<path>[^\"']+)\1"),
)


def remembered_override(event: HookEvent) -> None:
    if not event.is_owner_prompt:
        return
    markers = Markers.of(event)
    if OVERRIDE_WORDS.search(event.prompt):
        markers.set(OVERRIDE_MARKER)
    else:
        markers.clear(OVERRIDE_MARKER)


def is_code(relative: str) -> bool:
    return (
        bool(relative)
        and not DOC_PATH.search(relative)
        and bool(CODE_PATH.search(relative))
    )


def repo_prefixes() -> tuple[str, ...]:
    posix = ROOT.resolve().as_posix().lower()
    drive, _, rest = posix.partition(":")
    return (posix, f"/{drive}{rest}") if rest else (posix,)


def repo_relative(token: str) -> str:
    path = token.strip("\"'").replace("\\", "/")
    for prefix in repo_prefixes():
        if path.lower().startswith(prefix + "/"):
            return path[len(prefix) + 1 :]
    if ABSOLUTE.match(path):
        return ""
    return path.removeprefix("./")


def written_paths(words: list[str]) -> list[str]:
    program = program_name(words[0])
    arguments = words[1:]
    plain = [word for word in arguments if not word.startswith(("-", ">"))]
    targets: list[str] = []
    for index, word in enumerate(arguments):
        if found := REDIRECT.match(word):
            targets += [found[1]] if found[1] else arguments[index + 1 : index + 2]
    if program in CONTENT_WRITERS:
        targets += plain
    if program in IN_PLACE and any(word.startswith("-i") for word in arguments):
        targets += plain
    if program in COPIES and plain:
        targets.append(plain[-1])
    return targets


def formats_code(statement: Statement) -> bool:
    if statement.program == "ruff":
        return "format" in statement.words or "--fix" in statement.words
    return statement.program == "patch"


def shell_writes_code(event: HookEvent) -> bool:
    if not SCRIPTED_WRITE.search(event.command):
        return False
    for statement in shell_statements(event):
        if formats_code(statement):
            return True
        for words in (statement.words, *statement.piped_to):
            if any(is_code(repo_relative(path)) for path in written_paths(words)):
                return True
    if not PYTHON.search(event.command):
        return False
    for pattern in PYTHON_TARGETS:
        for found in pattern.finditer(event.command):
            if is_code(repo_relative(found["path"])):
                return True
    return False


def runs_agent_git(event: HookEvent) -> bool:
    for statement in shell_statements(event):
        if statement.program != "git" or outside_this_repo(statement, event):
            continue
        if next(iter(subcommand(statement)), "") in AGENT_GIT:
            return True
    return False


def does_agent_work(event: HookEvent) -> bool:
    if event.tool_name in EDITS:
        return is_code(event.relative)
    return shell_writes_code(event) or runs_agent_git(event)


def check(event: HookEvent) -> Verdict | None:
    if event.agent_id:
        return None
    if event.hook_event_name == "UserPromptSubmit":
        remembered_override(event)
        return None
    if not does_agent_work(event):
        return None
    markers = Markers.of(event)
    if markers.has(OVERRIDE_MARKER):
        markers.clear(OVERRIDE_MARKER)
        return None
    return deny(NAME, REFUSED)


GUARD = Guard(
    name=NAME,
    events=frozenset({"PreToolUse", "UserPromptSubmit"}),
    tools=frozenset({*EDITS, *SHELLS}),
    check=check,
)
