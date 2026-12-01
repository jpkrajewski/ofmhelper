# Copyright (C) 2026 jpkrajewski

import re
from pathlib import Path
lazy from collections.abc import Iterator

from guards.event import ROOT, Guard, HookEvent, Verdict, block, deny
from guards.shell import HEREDOC, program_name, shell_statements, statements
from guards.shell_writes import SCRIPTED_WRITE, changed_by_this_call

NAME = "no_rewrite"
SHELLS = frozenset({"Bash", "PowerShell"})
IN_PLACE_EDIT = re.compile(r"\b(?:sed|perl)\s+(?:-\S+\s+)*(?:-\w*i|--in-place)")
SAFE_PROGRAMS = frozenset({"git", "ruff", "test.sh"})
READ_PROGRAMS = frozenset(
    {"grep", "rg", "cat", "head", "tail", "less", "wc", "diff", "sed"},
)
INTERPRETERS = frozenset(
    {
        "python",
        "python3",
        "py",
        "uv",
        "perl",
        "node",
        "sh",
        "bash",
        "pwsh",
        "powershell",
    },
)
PATH_RUN = r"[\w./\\:~-]{1,260}"
PY_END = r"\.py(?![\w.])"
PY_TOKEN = re.compile(rf"{PATH_RUN}{PY_END}")
OPEN_FOR_WRITE = r"\bopen\((?=[^)]*(?:,\s*|mode\s*=\s*)['\"][rbt]*[wax+])"
CODE_WRITE = (
    rf"write_text|write_bytes|{OPEN_FOR_WRITE}|Set-Content|Out-File|Add-Content"
)
CODE_WRITE_CALL = re.compile(CODE_WRITE)
WRITE_LINE = re.compile(
    rf"(?:{CODE_WRITE})[^\n;&|]*{PY_END}|"
    rf"{PATH_RUN}{PY_END}['\"]?\)\.(?:write_text|write_bytes)\(|"
    rf"\b(?:sed|perl)\s+(?:-\S+\s+)*(?:-\w*i|--in-place)[^\n;&|]*{PY_END}",
)
REDIRECT_TO_PY = re.compile(
    rf"(?:>>?|\btee\s+(?:-\w+\s+)*)\s*[\"']?([^\s\"';|&<>]{{1,260}}{PY_END})",
)
SHELL_DENIED = (
    "{paths}: an existing .py in the repo is written "
    "from the shell. Change an existing .py with "
    "the Edit tool: the ruff hook formats it and the edit shows what changed."
)
USE_EDIT = (
    "{path} exists: change it with Edit, not Write. "
    "The ruff hook reformats a file after every "
    "write, so a second Write fails 'modified since "
    "read', and a whole-file rewrite hides what "
    "changed."
)
SHELL_REWRITE = (
    "{paths}: an existing .py was rewritten from the "
    "shell. Change an existing .py with Edit: "
    "the ruff hook formats it and the edit shows "
    "what changed. Check the rewrite now with "
    "git diff -- {paths}."
)


def py_targets(command: str, redirects_only: bool = False) -> set[str]:  # noqa: FBT001, FBT002
    spots = [] if redirects_only else [f[0] for f in WRITE_LINE.finditer(command)]
    spots += [found.group(1) for found in REDIRECT_TO_PY.finditer(command)]
    return {token for spot in spots for token in PY_TOKEN.findall(spot)}


def words_targets(words: list[str]) -> set[str]:
    program = program_name(words[0])
    text = " ".join(words)
    if program in SAFE_PROGRAMS:
        return set()
    reads = program in READ_PROGRAMS and not IN_PLACE_EDIT.search(text)
    return py_targets(text, redirects_only=reads)


def heredoc_targets(event: HookEvent) -> set[str]:
    targets: set[str] = set()
    for found in HEREDOC.finditer(event.command):
        start = event.command.rfind("\n", 0, found.start()) + 1
        lead = statements(
            event.command[start : found.end(1)],
            event.tool_name != "PowerShell",
        )
        programs = {s.program for s in lead}
        if not programs or programs & INTERPRETERS:
            body = found.group(4)
            targets |= py_targets(body) | scripted_targets(body)
    return targets


def scripted_targets(script: str) -> set[str]:
    if not CODE_WRITE_CALL.search(script):
        return set()
    return set(PY_TOKEN.findall(script))


def cd_targets(event: HookEvent, start: Path) -> Iterator[Path]:
    for statement in shell_statements(event):
        if statement.program == "cd" and len(statement.words) > 1:
            yield start / statement.words[1]


def search_bases(event: HookEvent) -> list[Path]:
    start = Path(event.cwd or ROOT)
    return [start, *cd_targets(event, start)]


def outside_script_text(word: str, bases: list[Path]) -> str:
    for base in bases:
        path = base / word
        if not path.is_file() or existing_in_repo(word, [base]):
            continue
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except (
            OSError
        ):  # silent: an unreadable script is judged by what its call writes
            return ""
    return ""


def script_file_targets(event: HookEvent, bases: list[Path]) -> set[str]:
    found: set[str] = set()
    for statement in shell_statements(event):
        if statement.program not in INTERPRETERS:
            continue
        for word in statement.words[1:]:
            if PY_TOKEN.fullmatch(word):
                found |= scripted_targets(outside_script_text(word, bases))
    return found


def command_targets(event: HookEvent, bases: list[Path]) -> set[str]:
    found = heredoc_targets(event) | script_file_targets(event, bases)
    for statement in shell_statements(event):
        for words in (statement.words, *statement.piped_to):
            found |= words_targets(words)
    return found


def existing_in_repo(token: str, bases: list[Path]) -> str:
    for base in bases:
        path = base / token
        try:
            if path.is_file():
                return path.resolve().relative_to(ROOT.resolve()).as_posix()
        except ValueError:  # silent: a file outside the repo is not ours to guard
            continue
    return ""


def refused_before_shell(event: HookEvent) -> Verdict | None:
    if event.tool_name not in SHELLS:
        return None
    bases = search_bases(event)
    found: set[str] = set()
    for token in command_targets(event, bases):
        if path := existing_in_repo(token, bases):
            found.add(path)
    paths = sorted(found)
    return deny(NAME, SHELL_DENIED.format(paths=" ".join(paths))) if paths else None


def rewritten_from_shell(event: HookEvent) -> list[str]:
    if not SCRIPTED_WRITE.search(event.command) or IN_PLACE_EDIT.search(event.command):
        return []
    return [
        f.path
        for f in changed_by_this_call(event)
        if not f.is_new and f.path.endswith(".py")
    ]


def after_shell(event: HookEvent) -> Verdict | None:
    if event.tool_name not in SHELLS:
        return None
    paths = rewritten_from_shell(event)
    return block(NAME, SHELL_REWRITE.format(paths=" ".join(paths))) if paths else None


def check(event: HookEvent) -> Verdict | None:
    if event.hook_event_name == "PostToolUse":
        return after_shell(event)
    if event.tool_name in SHELLS:
        return refused_before_shell(event)
    path = event.relative
    if event.tool_name != "Write" or not path.endswith(".py"):
        return None
    return deny(NAME, USE_EDIT.format(path=path)) if (ROOT / path).is_file() else None


GUARD = Guard(
    name=NAME,
    events=frozenset({"PreToolUse", "PostToolUse"}),
    tools=frozenset({"Write", *SHELLS}),
    check=check,
)
