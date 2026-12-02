# Copyright (C) 2026 jpkrajewski

import base64
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from guards import semgrep_rules
from guards.pr_comments import COUNT
from pydantic import BaseModel, JsonValue

REPO = Path(__file__).resolve().parents[3]
DISPATCHER = REPO / ".claude" / "hooks" / "guard.py"
DEV_COMPOSE = "docker compose -f docker-compose.yml -f docker-compose.dev.yml"
REVIEWER = {
    "description": "Review the diff",
    "subagent_type": "caveman:cavecrew-reviewer",
}
KIMI = {"command": "python .claude/skills/kimi/ask.py review task.md x"}
UI_RUN = (
    f"{DEV_COMPOSE} --profile test run --rm tests "
    f"uv run --frozen python scripts/ui_check.py /spoof"
)
FRESH_PASS = "ui_check: PASS reports/ui-check/spoof-new/report.md"
OLD_PASS = "ui_check: PASS reports/ui-check/spoof-old/report.md"
FAILED = "ui_check: FAIL reports/ui-check/spoof-failed/report.md"
FAILED_AS_PASS = "ui_check: PASS reports/ui-check/spoof-failed/report.md"


class Answer(BaseModel):
    decision: str
    reason: str
    context: str
    stderr: str


class Hooks:
    def __init__(self, root: Path, session: str = "s1", agent: str = "") -> None:
        self.root = root
        self.session = session
        self.agent = agent

    def send(self, event: str, **fields: JsonValue) -> Answer:
        payload = {
            "session_id": self.session,
            "hook_event_name": event,
            "cwd": str(self.root),
            **fields,
        }
        if self.agent:
            payload["agent_id"] = self.agent
        done = subprocess.run(
            [sys.executable, str(DISPATCHER)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "CLAUDE_GUARDS_ROOT": str(self.root),
                "PYDANTIC_DISABLE_PLUGINS": "__all__",
            },
            check=True,
        )
        out = json.loads(done.stdout) if done.stdout.strip() else {}
        specific = out.get("hookSpecificOutput", {})
        return Answer(
            decision=specific.get("permissionDecision")
            or out.get("decision")
            or "allow",
            reason=specific.get("permissionDecisionReason") or out.get("reason") or "",
            context=specific.get("additionalContext") or "",
            stderr=done.stderr,
        )

    def bash(self, command: str, *, background: bool = False) -> Answer:
        tool_input = {"command": command, "run_in_background": background}
        return self.send("PreToolUse", tool_name="Bash", tool_input=tool_input)

    def prompt(self, text: str) -> Answer:
        return self.send("UserPromptSubmit", prompt=text)

    def edit(
        self,
        relative: str,
        old: str = "a",
        new: str = "b",
        when: str = "PreToolUse",
    ) -> Answer:
        tool_input = {
            "file_path": str(self.root / relative),
            "old_string": old,
            "new_string": new,
        }
        return self.send(when, tool_name="Edit", tool_input=tool_input)

    def skill(self, name: str) -> Answer:
        return self.send("PostToolUse", tool_name="Skill", tool_input={"skill": name})


FAKE_DOCKER = (
    "import pathlib, sys, time\n"
    "mode = pathlib.Path({mode!r}).read_text()\n"
    "args = sys.argv[1:]\n"
    "if args[:1] == ['info']:\n"
    "    sys.exit(1 if mode == 'down' else 0)\n"
    "if mode == 'hang':\n"
    "    time.sleep(30)\n"
    "if mode == 'fail':\n"
    "    sys.stderr.write('no such container')\n"
    "    sys.exit(1)\n"
    "if mode == 'garbage':\n"
    "    print('not a number')\n"
    "    sys.exit(0)\n"
    "busy = mode.partition(':')[2].split(',')\n"
    "for line in sys.stdin:\n"
    "    print(1 if line.split()[1].removeprefix('rq:wip:') in busy else 0)\n"
)


@pytest.fixture
def docker_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    mode = tmp_path / "docker_mode"
    mode.write_text("up")
    fake = tmp_path / "fake_docker.py"
    fake.write_text(FAKE_DOCKER.format(mode=str(mode)))
    monkeypatch.setenv("CLAUDE_GUARDS_DOCKER", f"{sys.executable} {fake}")
    return mode


FAKE_SEMGREP = (
    "import pathlib, sys\n"
    "mode = pathlib.Path({mode!r}).read_text()\n"
    "new_code = '.semgrep/new-code.yml' in sys.argv\n"
    "since_head = ' --baseline-commit HEAD ' in ' ' + ' '.join(sys.argv) + ' '\n"
    "comprehension = (sys.argv[-1] + ':3:5:error(comprehension):x = [a for a in b]:'\n"
    "    'List/dict/set comprehension: banned\\n'\n"
    "    'Typed-language standard: Go has no comprehensions')\n"
    "if '--baseline-commit' in sys.argv and not new_code:\n"
    "    sys.exit(9)\n"
    "if mode == 'found' and not new_code:\n"
    "    print(sys.argv[-1] + ':3:1:error(owner-rule):x::model_copy(update=) banned')\n"
    "if mode == 'new' and new_code and since_head:\n"
    "    print(comprehension)\n"
    "if mode == 'old' and new_code and '--baseline-commit' not in sys.argv:\n"
    "    print(comprehension)\n"
    "if mode == 'fail':\n"
    "    sys.stderr.write('invalid config')\n"
    "    sys.exit(7)\n"
    "if mode == 'hang':\n"
    "    import time\n"
    "    time.sleep(30)\n"
    "if mode == 'settings':\n"
    "    import os\n"
    "    settings = os.environ.get('SEMGREP_SETTINGS_FILE', 'shared')\n"
    "    print(sys.argv[-1] + ':1:1:error(settings):' + settings + ':')\n"
)


@pytest.fixture
def semgrep_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    mode = tmp_path / "semgrep_mode"
    mode.write_text("clean")
    fake = tmp_path / "fake_semgrep.py"
    fake.write_text(FAKE_SEMGREP.format(mode=str(mode)))
    monkeypatch.setenv("CLAUDE_GUARDS_SEMGREP", f"{sys.executable} {fake}")
    return mode


@pytest.fixture
def hooks(tmp_path: Path, docker_mode: Path, semgrep_mode: Path) -> Hooks:
    (tmp_path / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "check_no_comments.py", tmp_path / "scripts")
    shutil.copy(REPO / "scripts" / "check_no_getattr.py", tmp_path / "scripts")
    shutil.copy(REPO / "scripts" / "import_graph.py", tmp_path / "scripts")
    shutil.copy(REPO / "CLAUDE.md", tmp_path / "CLAUDE.md")
    (tmp_path / "src" / "ofmhelpers" / "features" / "old").mkdir(parents=True)
    (tmp_path / "src" / "ofmhelpers" / "features" / "old" / "service.py").write_text(
        "x = 1\n",
    )
    (tmp_path / "deploy.local.env").write_text("OFM_DEPLOY_HOST=ubuntu@203.0.113.7\n")
    for script in ("pull_backup.sh", "prod_to_dev.sh"):
        (tmp_path / "scripts" / script).write_text(
            'source deploy.local.env\nssh "$OFM_DEPLOY_HOST" true\n',
        )
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return Hooks(tmp_path)


@pytest.fixture
def builder(hooks: Hooks) -> Hooks:
    return Hooks(hooks.root, session=hooks.session, agent="builder-1")


@pytest.mark.parametrize(
    ("command", "guard_text"),
    [
        ("git commit -m x", "never commit"),
        ("git -C . push origin dev", "never commit"),
        ("git reset --hard HEAD~1", "never commit"),
        ("gh pr merge 101 --merge", "never commit"),
        ('powershell -Command "git commit -m x"', "never commit"),
        ("PowerShell -c git push origin dev", "never commit"),
        ("cmd /c git reset --hard HEAD~1", "never commit"),
        ('iex "git commit -m x"', "never commit"),
        ("nice gh pr merge 101 --merge", "never commit"),
        ("git stash", "Never git stash"),
        ("git stash pop", "Never git stash"),
        ("mypy src", "runs in Docker"),
        ("uv run --frozen ruff check src", "runs in Docker"),
        ("node --check src/x.js", "runs in Docker"),
        ("pytest tests/unit", "ONLY via scripts/test.sh"),
        (
            f"{DEV_COMPOSE} run --rm tests uv run --frozen pytest tests",
            "ONLY via scripts/test.sh",
        ),
        ("scripts/test.sh", "only the tests of what you touched"),
        ("scripts/test.sh push", "only the tests of what you touched"),
        ("scripts/test.sh e2e", "only the tests of what you touched"),
        ("bash scripts/test.sh live", "only the tests of what you touched"),
        ("scripts/test.sh paid", "Paid tests"),
        ("scripts/test.sh tests/unit/test_x.py | tail -20", "never pipe"),
        ("scripts/test.sh tests/unit/test_x.py 2>&1 | tee out.log", "never pipe"),
        ("ruff check --select RUF100 --fix", "deletes every # noqa"),
        ("find / -name worker_pool.py", "whole disk"),
        ("docker compose up -d", "takes both files"),
        (f"{DEV_COMPOSE} down -v", "deletes the data volumes"),
        ('ssh prod "bash -s" < deploy.sh', "bash -s"),
        ("scp .env ubuntu@host:/home/ubuntu/app/", "Never copy a .env"),
        ("cd src && git commit -am wip", "never commit"),
        (
            (
                "OFM_BACKUP_DIR=/tmp/x timeout 500 bash "
                "scripts/pull_backup.sh 2>&1 | tail -15"
            ),
            "production",
        ),
        ('ssh -i key ubuntu@203.0.113.7 "cat app/.env"', "production"),
        ("rsync -a $OFM_DEPLOY_HOST:app/uploads ./uploads", "production"),
        ('bash -c "git push origin dev"', "never commit"),
        ('eval "git commit -m x"', "never commit"),
        ("echo $(git commit -m x)", "never commit"),
        ("env GIT_TRACE=1 git commit -m x", "never commit"),
        ("uvx mypy src", "runs in Docker"),
        ("env -i PATH=/usr/bin pytest tests", "ONLY via scripts/test.sh"),
        ("uvx --from mypy==1.0 mypy src", "runs in Docker"),
        ("uvx --python 3.13 mypy src", "runs in Docker"),
        ("uv tool run mypy src", "runs in Docker"),
        ("git.exe commit -m x", "never commit"),
        ("C:/tools/Git/bin/git.exe commit -m x", "never commit"),
        ("/usr/bin/git push origin dev", "never commit"),
        ("nice -n 10 git commit -m x", "never commit"),
        ("setsid git commit -m x", "never commit"),
        ("stdbuf -o L git commit -m x", "never commit"),
        ("ionice -c 3 git commit -m x", "never commit"),
        ("xargs -a files.txt -n 1 git commit -m x", "never commit"),
    ],
)
def test_a_command_breaking_a_rule_is_denied_with_its_rule(
    hooks: Hooks,
    command: str,
    guard_text: str,
) -> None:
    answer = hooks.bash(command)

    assert answer.decision == "deny"
    assert guard_text in answer.reason


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "git log --oneline -5",
        "git diff --stat",
        "git merge --ff-only origin/main",
        f"{DEV_COMPOSE} run --rm tests uv run --frozen mypy",
        f"{DEV_COMPOSE} up -d postgres redis",
        "docker ps | grep postgres",
        "pre-commit run --files src/x.py",
        "grep -n 'a|b|git commit' CLAUDE.md",
        "scripts/test.sh e2e tests/e2e/test_threads_page.py",
        "find src -name '*.py'",
        "uv run --frozen --no-sync python .claude/hooks/ruff_on_edit.py",
        (
            f"{DEV_COMPOSE} run --rm --no-deps -T tests uv "
            f"run --frozen shellcheck scripts/test.sh"
        ),
        "git diff scripts/test.sh",
        "bash scripts/prod_to_dev.sh --reuse",
        "OFM_BACKUP_LOCAL=1 OFM_BACKUP_DIR=/tmp/bk bash scripts/pull_backup.sh",
        "grep -rn pytest tests/",
        "rg -n 'import pytest' docs/",
        "python - <<'EOF'\nimport pytest\np = 'scripts/pull_backup.sh'\nEOF",
        "cmd='git commit -m x && bash scripts/pull_backup.sh'; echo \"$cmd\"",
        "git -C /tmp/elsewhere commit -m scratch",
        "git stash list",
        "git stash show -p stash@{0}",
    ],
)
def test_an_ordinary_command_passes(hooks: Hooks, command: str) -> None:
    assert hooks.bash(command).decision == "allow"


def encoded(text: str) -> str:
    return base64.b64encode(text.encode("utf-16-le")).decode()


def nested_in_bash(command: str, depth: int) -> str:
    for _ in range(depth):
        command = "bash -c " + shlex.quote(command)
    return command


@pytest.mark.parametrize(
    "command",
    [
        f"powershell -EncodedCommand {encoded('git commit -m x')}",
        f"pwsh -enc {encoded('git commit -m x')}",
        f"powershell -NoProfile -ec {encoded('git push origin dev')}",
        f"powershell -e {encoded('git reset --hard HEAD~1')}",
        f"powershell -EncodedCommand {encoded('powershell -Command git commit')}",
        "powershell -EncodedCommand not-base64!",
        "powershell -EncodedCommand",
        "bash <<'EOF'\ngit commit -m x\nEOF",
        "cat <<EOF | bash\ngit commit -m x\nEOF",
        "sh - <<EOF\ngit push origin dev\nEOF",
        "$'git' commit -m x",
        'g"it" commit -m x',
        "$'g\\x69t' commit -m x",
        nested_in_bash("git commit -m x", 5),
    ],
)
def test_encoded_heredoc_quoted_and_deeply_nested_commands_are_not_a_way_around(
    hooks: Hooks,
    command: str,
) -> None:
    assert hooks.bash(command).decision == "deny"


@pytest.mark.parametrize(
    "command",
    [
        "git \\\n  push origin dev",
        "git \\\r\n  push origin dev",
        'echo "$(printf \'"\')"; git push --force',
        "echo 'unterminated; git push origin dev",
    ],
)
def test_a_line_continuation_or_an_unparseable_command_is_not_a_way_around(
    hooks: Hooks,
    command: str,
) -> None:
    assert hooks.bash(command).decision == "deny"


@pytest.mark.parametrize(
    "command",
    [
        "git `\n  push origin dev",
        "g`it push origin dev",
        "git `\r\n  commit -m x",
    ],
)
def test_powershell_continuations_and_escapes_still_name_the_program(
    hooks: Hooks,
    command: str,
) -> None:
    answer = hooks.send(
        "PreToolUse",
        tool_name="PowerShell",
        tool_input={"command": command},
    )

    assert answer.decision == "deny"


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        f"{DEV_COMPOSE} ps",
        "cat README.md | head",
        "grep -n x CLAUDE.md",
        "bash scripts/test.sh tests/unit",
        "git log --oneline \\\n  -5",
    ],
)
def test_ordinary_commands_are_not_refused_by_the_shell_parser(
    hooks: Hooks,
    command: str,
) -> None:
    assert hooks.bash(command).decision == "allow"


@pytest.mark.parametrize(
    "command",
    ['g"it" commit -m x', "g'it' push origin dev", "&'git' commit -m x"],
)
def test_quote_tricks_in_powershell_still_name_the_program(
    hooks: Hooks,
    command: str,
) -> None:
    answer = hooks.send(
        "PreToolUse",
        tool_name="PowerShell",
        tool_input={"command": command},
    )

    assert answer.decision == "deny"


@pytest.mark.parametrize(
    "command",
    [
        "cat <<'EOF'\ngit commit -m x\nEOF",
        f"powershell -EncodedCommand {encoded('Get-Date')}",
        nested_in_bash("git status", 2),
        "echo $(echo $(echo hi)) $(echo $(echo hi))",
    ],
)
def test_harmless_encoded_heredoc_and_nested_commands_pass(
    hooks: Hooks,
    command: str,
) -> None:
    assert hooks.bash(command).decision == "allow"


def test_a_scoped_test_run_passes_and_asks_for_the_report(hooks: Hooks) -> None:
    answer = hooks.bash(
        "scripts/test.sh tests/unit/test_x.py tests/integration/test_y.py",
    )

    assert answer.decision == "allow"
    assert "10 slowest" in answer.context


def test_the_owners_ship_word_opens_git_and_the_full_suite_for_that_prompt_only(
    hooks: Hooks,
) -> None:
    hooks.prompt("ok ship it")

    assert "never commit" not in hooks.bash("git commit -m feat").reason
    assert hooks.bash("scripts/test.sh deploy").decision == "allow"
    pushed = hooks.bash("git push origin dev", background=True)
    assert "never commit" not in pushed.reason
    assert "run_in_background" in hooks.bash("git push origin dev").reason
    piped = hooks.bash("git push origin dev 2>&1 | tail -20", background=True)
    assert piped.decision == "deny"
    assert "push log to a file" in piped.reason

    hooks.prompt("<task-notification><status>completed</status></task-notification>")
    assert "never commit" not in hooks.bash("git commit -m fix").reason

    hooks.prompt("now fix the button")
    assert "never commit" in hooks.bash("git commit -m fix").reason


def test_the_push_log_path_is_the_one_the_ship_skill_names(hooks: Hooks) -> None:
    hooks.prompt("push")
    piped = hooks.bash("git push origin dev | tail -5", background=True)

    named = re.search(r"> (\S+push\.log)", piped.reason)

    assert named is not None
    assert named[1] == "reports/loops/push.log"
    ship = (REPO / ".claude" / "skills" / "ship" / "SKILL.md").read_text("utf-8")
    assert named[1] in ship


@pytest.mark.parametrize(
    ("prompt", "opens"),
    [
        ("gate", True),
        ("  Gate!\n", True),
        ("GATE.", True),
        ("rerun the gate", False),
        ("the gate is red, fix the test", False),
        ("gate it", False),
    ],
)
def test_only_the_owners_bare_word_gate_opens_a_gate_rerun(
    hooks: Hooks,
    prompt: str,
    *,
    opens: bool,
) -> None:
    hooks.prompt(prompt)

    marker = hooks.root / "reports" / "hooks" / "state" / "s1-main" / "owner-gate"
    assert marker.is_file() is opens


def test_a_subagent_never_inherits_the_owners_word(hooks: Hooks) -> None:
    hooks.prompt("ship")
    subagent = Hooks(hooks.root, session=hooks.session, agent="agent-7")

    assert subagent.bash("git commit -m x").decision == "deny"


ONE_OPEN = '0 {"open": 1, "more": false}'
THREE_OPEN = '0 {"open": 3, "more": false}'
NONE_OPEN = '0 {"open": 0, "more": false}'
MORE_PAGES = '0 {"open": 0, "more": true}'


def _guard_hook_budget_s(event: str = "PreToolUse") -> float:
    settings = json.loads((REPO / ".claude" / "settings.json").read_text())
    return next(
        hook["timeout"]
        for entry in settings["hooks"][event]
        for hook in entry["hooks"]
        if "guard.py" in hook["command"]
    )


FAKE_GH = (
    "import json, pathlib, sys, time\n"
    "pathlib.Path({asked!r}).write_text(chr(10).join(sys.argv[1:]))\n"
    "text = pathlib.Path({answer!r}).read_text()\n"
    "time.sleep(10 if text == 'hang' else 0)\n"
    "code, out = text.split(' ', 1)\n"
    "if '--jq' in sys.argv and out.startswith('{{\"data\"'):\n"
    "    if sys.argv[sys.argv.index('--jq') + 1] != {count!r}:\n"
    "        sys.stderr.write('the guard changed "
    "its jq expression: update this fake')\n"
    "        sys.exit(3)\n"
    "    pr = json.loads(out)['data']['repository']['pullRequest']\n"
    "    threads, reviews = pr['reviewThreads'], pr['latestReviews']\n"
    "    unresolved = [n for n in threads['nodes'] if not n['isResolved']]\n"
    "    asked = [n for n in reviews['nodes'] if n['state'] == 'CHANGES_REQUESTED']\n"
    "    more = threads['pageInfo']['hasNextPage'] "
    "or reviews['pageInfo']['hasNextPage']\n"
    "    out = json.dumps({{'open': len(unresolved) + len(asked), 'more': more}})\n"
    "print(out)\n"
    "sys.exit(int(code))\n"
)


def guard_count() -> str:
    return COUNT


def graphql_answer(
    threads: list[bool],
    reviews: list[str],
    *,
    more_threads: bool = False,
    more_reviews: bool = False,
) -> str:
    pull_request = {
        "reviewThreads": {
            "nodes": [{"isResolved": resolved} for resolved in threads],
            "pageInfo": {"hasNextPage": more_threads},
        },
        "latestReviews": {
            "nodes": [{"state": state} for state in reviews],
            "pageInfo": {"hasNextPage": more_reviews},
        },
    }
    return "0 " + json.dumps({"data": {"repository": {"pullRequest": pull_request}}})


@pytest.fixture
def github(hooks: Hooks, monkeypatch: pytest.MonkeyPatch) -> Path:
    answer = hooks.root / "gh_answer"
    asked = hooks.root / "gh_asked"
    fake = hooks.root / "fake_gh.py"
    fake.write_text(
        FAKE_GH.format(asked=str(asked), answer=str(answer), count=guard_count()),
    )
    monkeypatch.setenv("CLAUDE_GUARDS_GH", f"{sys.executable} {fake}")
    hooks.prompt("ship")
    return answer


@pytest.mark.parametrize(
    ("answer", "command", "reason"),
    [
        (ONE_OPEN, "gh pr merge 103 --merge", "YOU CANT MERGE IF THERE ARE COMMENTS"),
        (THREE_OPEN, "gh pr merge 7 --merge", "PR #7 has 3"),
        ("1 HTTP 502", "gh pr merge 103 --merge", "Could not read"),
        (MORE_PAGES, "gh pr merge 103 --merge", "more than 100"),
    ],
)
def test_a_pr_with_open_review_comments_is_never_merged_even_on_the_ship_word(
    hooks: Hooks,
    github: Path,
    answer: str,
    command: str,
    reason: str,
) -> None:
    github.write_text(answer)

    verdict = hooks.bash(command)

    assert verdict.decision == "deny"
    assert reason in verdict.reason


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (graphql_answer([True, False, False], ["APPROVED"]), "PR #103 has 2"),
        (graphql_answer([True], ["CHANGES_REQUESTED"]), "PR #103 has 1"),
        (graphql_answer([False], ["CHANGES_REQUESTED"]), "PR #103 has 2"),
        (graphql_answer([True], [], more_threads=True), "more than 100"),
        (graphql_answer([], [], more_reviews=True), "more than 100"),
    ],
)
def test_the_guards_own_graphql_query_and_count_decide_the_merge(
    hooks: Hooks,
    github: Path,
    answer: str,
    reason: str,
) -> None:
    github.write_text(answer)

    verdict = hooks.bash("gh pr merge 103 --merge")

    assert verdict.decision == "deny"
    assert reason in verdict.reason
    asked = (hooks.root / "gh_asked").read_text()
    assert "reviewThreads" in asked
    assert "latestReviews" in asked
    assert "isResolved" in asked


def test_resolved_threads_and_plain_reviews_let_the_graphql_answer_merge(
    hooks: Hooks,
    github: Path,
) -> None:
    github.write_text(graphql_answer([True, True], ["APPROVED", "COMMENTED"]))

    assert hooks.bash("gh pr merge 103 --merge").decision == "allow"


def test_a_pr_without_open_review_comments_merges_on_the_ship_word(
    hooks: Hooks,
    github: Path,
) -> None:
    github.write_text(NONE_OPEN)

    assert hooks.bash("gh pr merge 103 --merge").decision == "allow"
    asked = (hooks.root / "gh_asked").read_text().splitlines()
    assert {"owner={owner}", "repo={repo}", "number=103"} <= set(asked)
    assert hooks.bash("rtk gh pr merge 103 --merge").decision == "allow"
    assert hooks.bash("gh pr view 103 --comments").decision == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "gh pr merge 103",
        "gh pr merge --merge",
        "gh pr merge my-branch --merge",
        "gh pr merge 103 --merge -d",
        "gh pr merge 103 --squash",
        "gh.exe pr merge 103 --merge",
        "/c/tools/gh.exe pr merge 103 --merge",
        "gh pr merge 7 --merge -R other/repo",
        "gh -R other/repo pr merge 7 --merge",
        "gh pr merge https://github.com/other/repo/pull/7 --merge",
        "GH_REPO=other/repo gh pr merge 7 --merge",
        "echo y | gh pr merge 103 --merge",
        "ls & gh pr merge 103 --merge",
        "cd .. && gh pr merge 103 --merge",
        "gh pr merge 1 --merge && gh pr merge 2 --merge",
        "bash -c 'gh pr merge 103 --merge'",
        "gh api -X PUT repos/o/r/pulls/7/merge",
        "gh api --method PUT /repos/o/r/pulls/7/merge/",
        'PR=7; gh api -X PUT "repos/o/r/pulls/$PR/merge"',
        'gh api -X PUT "repos/o/r/pulls/${PR}/merge"',
        'gh api -X PUT "repos/o/r/pulls/$(printf 7)/merge"',
        'gh api -X PUT "repos/o/r/pulls/$(printf %s $((14/2)))/merge"',
        "gh api -X PUT repos/o/r/pulls/`expr 14 / 2`/merge",
        (
            "GH.exe api graphql -f query='mutation { mergePullRequest(input: "
            '{pullRequestId: "x"}) { clientMutationId } }\''
        ),
        "cd ../other && gh pr merge 7 --merge",
        "cd ../other; gh pr merge 7 --merge",
        "pushd ../other && gh pr merge 7 --merge",
        'powershell -Command "gh pr merge 103 --merge"',
        "pwsh -NoProfile -c gh pr merge 103 --merge",
        "powershell.exe -command gh pr merge 103 --merge",
        "cmd /c gh pr merge 103 --merge",
        'cmd.exe /C "gh pr merge 103 --merge"',
        'iex "gh pr merge 103 --merge"',
        "Invoke-Expression 'gh pr merge 103 --merge'",
        "eval gh pr merge 103 --merge",
        "bash -lc 'gh pr merge 103 --merge'",
        "echo y | bash -c 'gh pr merge 103 --merge'",
        "echo $(gh pr merge 103 --merge)",
        "echo 7 | xargs gh pr merge 7 --merge",
        "nice -n 5 gh pr merge 7 --merge",
        "'C:/tools/GitHub CLI/gh.exe' pr merge 7 --merge",
        "gh pr -R other/repo merge 7 --merge",
    ],
)
def test_only_the_canonical_merge_spelling_is_let_through(
    hooks: Hooks,
    github: Path,
    command: str,
) -> None:
    github.write_text(NONE_OPEN)

    verdict = hooks.bash(command)

    assert verdict.decision == "deny"
    assert "canonical form" in verdict.reason


@pytest.mark.parametrize(
    "command",
    [
        "gh pr list --search merge",
        "gh pr view 7 --json mergeable,mergedAt",
        "gh pr list --state merged --search 'merge queue'",
        "gh run list --workflow merge",
        "gh api 'repos/o/r/code-scanning/alerts?ref=refs/pull/7/merge'",
    ],
)
def test_only_the_pr_merge_subcommand_pair_counts_as_a_merge(
    hooks: Hooks,
    github: Path,
    command: str,
) -> None:
    github.write_text(ONE_OPEN)

    assert hooks.bash(command).decision == "allow"


def test_a_merge_run_outside_the_repo_root_is_refused(
    hooks: Hooks,
    github: Path,
) -> None:
    github.write_text(NONE_OPEN)
    (hooks.root / "sub").mkdir()
    merge = {"command": "gh pr merge 103 --merge"}

    verdict = hooks.send(
        "PreToolUse",
        tool_name="Bash",
        tool_input=merge,
        cwd=str(hooks.root / "sub"),
    )

    assert verdict.decision == "deny"
    assert "canonical form" in verdict.reason


def test_a_github_that_does_not_answer_stops_the_merge_within_the_hook_budget(
    hooks: Hooks,
    github: Path,
) -> None:
    github.write_text("hang")
    started = time.monotonic()

    verdict = hooks.bash("gh pr merge 103 --merge")

    assert verdict.decision == "deny"
    assert "Could not read" in verdict.reason
    assert time.monotonic() - started < _guard_hook_budget_s() - 4


def test_an_open_ship_keeps_git_open_into_the_next_session(hooks: Hooks) -> None:
    (hooks.root / "reports" / "hooks").mkdir(parents=True)
    (hooks.root / "reports" / "hooks" / "ship.open").write_text("ed20257")

    assert (
        Hooks(hooks.root, session="next", agent="builder-1")
        .bash("git push origin dev", background=True)
        .decision
        == "allow"
    )


def test_paid_runs_need_the_word_paid_in_the_owners_prompt(hooks: Hooks) -> None:
    hooks.prompt("run the paid test for apify")

    assert (
        hooks.bash(
            "scripts/test.sh paid tests/contract/test_apify_contract.py",
        ).decision
        == "allow"
    )


def test_a_running_test_suite_blocks_a_second_run_and_edits_under_src(
    hooks: Hooks,
) -> None:
    (hooks.root / "reports").mkdir()
    lock = hooks.root / "reports" / ".running"
    lock.write_text("123 run default")

    assert "already going" in hooks.bash("scripts/test.sh tests/unit/test_x.py").reason
    assert "is running" in hooks.edit("src/ofmhelpers/x.py").reason
    assert hooks.edit("README.md").decision == "allow"

    two_hours_ago = time.time() - 7200
    os.utime(lock, (two_hours_ago, two_hours_ago))
    assert hooks.bash("scripts/test.sh tests/unit/test_x.py").decision == "allow"


def test_the_architecture_baseline_only_shrinks(builder: Hooks) -> None:
    baseline = "tests/unit/architecture/baseline.json"
    (builder.root / "tests" / "unit" / "architecture").mkdir(parents=True)
    (builder.root / baseline).write_text('[\n"a",\n"b",\n"c"\n]\n')

    assert builder.edit(baseline, old='"a",', new='"a",\n"z",').decision == "deny"
    assert builder.edit(baseline, old='"a",\n"b",', new='"a",').decision == "allow"
    assert (
        builder.edit(baseline, old='"a",\n"b",\n"c"', new='"a-b-c"').decision == "allow"
    )


def test_a_migration_waits_for_the_code_rules_like_any_python_file(
    builder: Hooks,
) -> None:
    migration = "alembic/versions/a1b2c3d4e5f6_new_column.py"
    (builder.root / migration).parent.mkdir(parents=True)
    (builder.root / migration).write_text("a = 1\n")
    researched(builder)
    write_note(builder)

    denied = builder.edit(migration, new="def upgrade():\n    pass")
    assert denied.decision == "deny"
    assert "code-rules" in denied.reason

    builder.skill("code-rules")
    assert builder.edit(migration, new="def upgrade():\n    pass").decision != "deny"


def test_an_edit_waits_for_the_skills_its_area_needs(builder: Hooks) -> None:
    router = "src/ofmhelpers/web/routers/downloads/media.py"
    (builder.root / router).parent.mkdir(parents=True)
    (builder.root / router).write_text("a = 1\n")
    researched(builder)
    write_note(builder)
    new_route = "def download():\n    pass"

    denied = builder.edit(router, new=new_route)
    assert denied.decision == "deny"
    assert "code-rules, fastapi, rest-api, failure-modes" in denied.reason
    assert "every area this task will touch" in denied.reason

    for name in (
        "anthropic-skills:code-rules",
        "fastapi",
        "rest-api",
        "failure-modes",
    ):
        builder.skill(name)
    assert builder.edit(router, new=new_route).decision == "allow"


def test_architecture_is_needed_for_a_new_feature_file_not_an_existing_one(
    builder: Hooks,
) -> None:
    builder.skill("code-rules")
    builder.skill("failure-modes")

    new_file = builder.edit("src/ofmhelpers/features/new/service.py")
    assert "architecture" in new_file.reason
    assert builder.edit("src/ofmhelpers/features/old/service.py").decision == "allow"


def test_failure_modes_is_needed_for_new_code_in_a_route_page_job_or_integration(
    builder: Hooks,
) -> None:
    script = builder.root / "src" / "ofmhelpers" / "web" / "static" / "js" / "spoof.js"
    script.parent.mkdir(parents=True)
    script.write_text("function load() {}\n")
    builder.skill("code-rules")
    researched(builder)
    write_note(builder)
    service = "src/ofmhelpers/features/old/service.py"
    spoof = "src/ofmhelpers/web/static/js/spoof.js"
    new_code = ((service, "def run():\n    pass"), (spoof, "function save() {}"))

    assert builder.edit(service, old="x = 1", new="x = 2").decision == "allow"
    changed = builder.edit(spoof, old="load() {}", new="load() { return 1; }")
    assert changed.decision == "allow"
    for path, new in new_code:
        denied = builder.edit(path, new=new)
        assert denied.decision == "deny"
        assert "failure-modes" in denied.reason
    assert "failure-modes" in builder.edit("src/ofmhelpers/features/new/job.py").reason

    builder.skill("failure-modes")
    for path, new in new_code:
        assert builder.edit(path, new=new).decision == "allow"
    assert builder.edit("README.md").decision == "allow"


def test_a_changed_signature_is_not_new_code_but_a_new_name_is(builder: Hooks) -> None:
    builder.prompt("fix the bug")
    builder.skill("code-rules")
    service = "src/ofmhelpers/features/old/service.py"
    (builder.root / service).write_text("def run(a):\n    return a\n")

    for new in ("async def run(a: int) -> int:", "def run(a, b=1):"):
        assert builder.edit(service, old="def run(a):", new=new).decision == "allow"
    js = builder.root / "src" / "ofmhelpers" / "web" / "static" / "js" / "load.js"
    js.parent.mkdir(parents=True)
    js.write_text("function load() {}\n")
    assert (
        builder.edit(
            "src/ofmhelpers/web/static/js/load.js",
            old="function load() {}",
            new="export async function load(page) {}",
        ).decision
        == "allow"
    )

    added = builder.edit(
        service,
        old="def run(a):",
        new="def helper():\n    pass\n\n\ndef run(a):",
    )
    assert added.decision == "deny"
    assert "adds new code" in added.reason
    assert "failure-modes" in added.reason


def test_a_pydantic_class_waits_for_the_pydantic_docs(builder: Hooks) -> None:
    builder.skill("code-rules")
    researched(builder)
    write_note(builder)
    path = "tests/unit/test_x.py"
    model = "class Spec(BaseModel):\n    name: str"

    denied = builder.edit(path, new=model)
    assert denied.decision == "deny"
    assert "pydantic" in denied.reason
    validated = builder.edit(path, new="spec = Spec.model_validate_json(text)")
    assert validated.decision == "deny"
    assert builder.edit(path, new="x = 2").decision == "allow"
    existing = "tests/unit/test_model.py"
    (builder.root / existing).parent.mkdir(parents=True, exist_ok=True)
    (builder.root / existing).write_text(f"{model}\n")
    field = builder.edit(existing, old="name: str", new="name: str\n    note: str = ''")
    assert field.decision == "deny"
    assert "pydantic" in field.reason

    builder.skill("pydantic")
    assert builder.edit(path, new=model).decision == "allow"
    assert builder.edit(existing, old="name: str", new="name: int").decision == "allow"


def test_an_edit_that_adds_getattr_is_refused(builder: Hooks) -> None:
    builder.skill("code-rules")
    path = "tests/unit/test_x.py"

    for new in (
        "value = getattr(row, name)",
        "from operator import attrgetter",
        "value = row.__getattribute__('name')",
    ):
        denied = builder.edit(path, old="x = 1", new=new)
        assert denied.decision == "deny"
        assert "vars() and __dict__ are banned" in denied.reason
    renamed = builder.edit(path, old="v = getattr(row, 'a')", new="v = row.a")
    assert renamed.decision == "allow"
    said = builder.edit(path, old="a", new="said = 'no getattr here'")
    assert said.decision == "allow"
    unclosed = "def f(\n    said='getattr is only a word here',"
    assert builder.edit(path, old="a", new=unclosed).decision == "allow"
    indented = "        said = 'getattr is only a word here'\n        done = True"
    assert builder.edit(path, old="a", new=indented).decision == "allow"
    broken_indent = "if x:\n        a = 1\n    b = getattr(o, 'y')"
    assert builder.edit(path, old="a", new=broken_indent).decision == "deny"
    assert builder.edit("README.md", new="getattr(x)").decision == "allow"
    builder.skill("failure-modes")
    production = "src/ofmhelpers/features/old/service.py"
    for target, new in (
        (production, "x = vars(a)"),
        (path, "x = vars(a)"),
        (path, "x = a.__dict__"),
    ):
        refused = builder.edit(target, old="x = 1", new=new)
        assert refused.decision == "deny"
        assert "vars() and __dict__ are banned" in refused.reason


def test_a_subagent_uses_the_main_sessions_skills_but_not_another_agents(
    hooks: Hooks,
) -> None:
    Hooks(hooks.root, session=hooks.session, agent="agent-2").skill(
        "code-rules",
    )
    third = Hooks(hooks.root, session=hooks.session, agent="agent-3")

    assert third.edit("tests/unit/test_x.py").decision == "deny"

    hooks.skill("code-rules")
    assert third.edit("tests/unit/test_x.py").decision == "allow"


def test_a_comment_written_into_source_is_sent_back(hooks: Hooks) -> None:
    source = hooks.root / "src" / "ofmhelpers" / "commented.py"
    source.write_text("x = 1  # explains x\n")

    answer = hooks.edit("src/ofmhelpers/commented.py", when="PostToolUse")

    assert answer.decision == "block"
    assert "src/ofmhelpers/commented.py:1" in answer.reason


def test_the_owners_deploy_word_lets_a_production_step_through(hooks: Hooks) -> None:
    hooks.prompt("deploy it")

    assert hooks.bash("bash scripts/pull_backup.sh").decision == "allow"


def test_a_source_file_written_from_the_shell_gets_the_edit_checks(
    hooks: Hooks,
) -> None:
    (hooks.root / "src" / "ofmhelpers" / "shell_made.py").write_bytes(
        b"x = 2  # why\r\n",
    )
    sed = {"command": "sed -i s/1/2/ src/ofmhelpers/shell_made.py"}

    answer = hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input=sed,
        duration_ms=300,
    )

    assert answer.decision == "block"
    assert "CRLF written into src/ofmhelpers/shell_made.py" in answer.reason
    assert "src/ofmhelpers/shell_made.py:1" in answer.reason
    assert "code-rules" in answer.reason


def shell_wrote(hooks: Hooks, command: str) -> Answer:
    return hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": command},
        duration_ms=300,
    )


def test_an_existing_python_file_rewritten_from_the_shell_is_sent_back(
    hooks: Hooks,
) -> None:
    hooks.skill("code-rules")
    service = "src/ofmhelpers/features/old/service.py"
    subprocess.run(["git", "-C", str(hooks.root), "add", service], check=True)

    (hooks.root / service).write_text("x = 2\n")
    rewrite = (
        f"python - <<'EOF'\nfrom pathlib import "
        f"Path\nPath('{service}').write_text('x = 2')\nEOF"
    )
    answer = shell_wrote(hooks, rewrite)
    assert answer.decision == "block"
    assert f"{service}: an existing .py was rewritten from the shell" in answer.reason
    assert "Change an existing .py with Edit" in answer.reason

    (hooks.root / service).write_text("x = 3\n")
    assert (
        "rewritten from the shell"
        not in shell_wrote(hooks, f"sed -i s/2/3/ {service}").reason
    )
    (hooks.root / "src" / "ofmhelpers" / "fresh.py").write_text("y = 1\n")
    assert (
        "rewritten from the shell"
        not in shell_wrote(
            hooks,
            "cat > src/ofmhelpers/fresh.py <<'EOF'\ny = 1\nEOF",
        ).reason
    )


def committed(hooks: Hooks, path: str) -> None:
    git = ["git", "-C", str(hooks.root), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "add", path], check=True)
    subprocess.run(
        [*git, "-c", "commit.gpgsign=false", "commit", "-qm", "x"],
        check=True,
    )


def test_a_name_added_from_the_shell_to_existing_code_needs_failure_modes(
    hooks: Hooks,
) -> None:
    hooks.skill("code-rules")
    service = "src/ofmhelpers/features/old/service.py"
    committed(hooks, service)
    append = f"python -c \"open('{service}', 'a').write('def run(): pass')\""

    (hooks.root / service).write_text("x = 1\ny = 2\n")
    nothing_new = shell_wrote(hooks, append)
    assert "rewritten from the shell" in nothing_new.reason
    assert "failure-modes" not in nothing_new.reason

    (hooks.root / service).write_text("x = 1\ndef run(): pass\n")
    added = shell_wrote(hooks, append)
    assert added.decision == "block"
    assert "failure-modes" in added.reason

    hooks.skill("failure-modes")
    (hooks.root / service).write_text("x = 1\ndef run(): pass\n")
    loaded = shell_wrote(hooks, append)
    assert "rewritten from the shell" in loaded.reason
    assert "failure-modes" not in loaded.reason


def test_new_code_written_from_the_shell_is_sent_back_at_stop_until_researched(
    hooks: Hooks,
) -> None:
    hooks.prompt("build the guard")
    hooks.skill("code-rules")
    (hooks.root / "scripts" / "made_in_shell.py").write_text(
        "def run():\n    return 1\n",
    )
    shell_wrote(
        hooks,
        "cat > scripts/made_in_shell.py <<'EOF'\ndef run():\n    return 1\nEOF",
    )

    stop = hooks.send("Stop")
    assert stop.decision == "block"
    assert "written from the shell (scripts/made_in_shell.py)" in stop.reason
    assert "codegraph_explore for the pattern" in stop.reason
    assert hooks.send("Stop").decision == "allow"

    (hooks.root / "tests" / "unit").mkdir(parents=True)
    (hooks.root / "tests" / "unit" / "test_made.py").write_text("x = 1\n")
    shell_wrote(hooks, "cat > tests/unit/test_made.py <<'EOF'\nx = 1\nEOF")
    assert hooks.send("Stop").decision == "allow"

    researched(hooks)
    write_note(hooks)
    (hooks.root / "scripts" / "second.py").write_text("def go():\n    return 2\n")
    shell_wrote(hooks, "cat > scripts/second.py <<'EOF'\ndef go():\n    return 2\nEOF")
    assert hooks.send("Stop").decision == "allow"


def test_a_read_only_shell_call_skips_the_write_checks(hooks: Hooks) -> None:
    (hooks.root / "src" / "ofmhelpers" / "shell_made.py").write_bytes(
        b"x = 2  # why\r\n",
    )

    answer = hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": "git status"},
    )

    assert answer.decision == "allow"


def test_the_production_host_never_lands_in_a_tracked_file(hooks: Hooks) -> None:
    write = {
        "file_path": str(hooks.root / "README.md"),
        "content": "ssh ubuntu@203.0.113.7",
    }

    answer = hooks.send("PreToolUse", tool_name="Write", tool_input=write)

    assert answer.decision == "deny"
    assert "public" in answer.reason


def test_stopping_after_source_edits_asks_once_for_an_independent_review(
    hooks: Hooks,
) -> None:
    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")

    assert hooks.send("Stop").decision == "block"
    assert hooks.send("Stop").decision == "allow"

    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="Bash", tool_input=KIMI)
    stop = hooks.send("SubagentStop")
    assert stop.decision == "block"
    assert "caveman:cavecrew-reviewer" in stop.reason

    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert hooks.send("SubagentStop").decision == "allow"


def test_only_the_cavecrew_reviewer_counts_as_the_review(hooks: Hooks) -> None:
    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")
    look_alike = {"description": "Review the diff", "subagent_type": "general-purpose"}
    hooks.send("PostToolUse", tool_name="Agent", tool_input=look_alike)

    stop = hooks.send("Stop")
    assert stop.decision == "block"
    assert "caveman:cavecrew-reviewer" in stop.reason

    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert hooks.send("Stop").decision == "allow"


def test_source_edited_from_the_shell_also_needs_a_review(hooks: Hooks) -> None:
    hooks.skill("code-rules")
    (hooks.root / "src" / "ofmhelpers" / "made_by_python.py").write_text("x = 1\n")
    write = {
        "command": "python - "
        "<<'EOF'\nopen('src/ofmhelpers/made_by_python.py','w')\nEOF",
    }
    hooks.send("PostToolUse", tool_name="Bash", tool_input=write, duration_ms=300)

    stop = hooks.send("SubagentStop")

    assert stop.decision == "block"
    assert "caveman:cavecrew-reviewer" in stop.reason


def test_worker_code_changed_without_a_restart_is_sent_back_once(hooks: Hooks) -> None:
    first = hooks.edit("src/ofmhelpers/features/repurpose/tasks.py", when="PostToolUse")
    assert "restart worker media-worker" in first.context
    again = hooks.edit("src/ofmhelpers/features/repurpose/tasks.py", when="PostToolUse")
    assert again.context == ""
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)

    stop = hooks.send("SubagentStop")
    assert stop.decision == "block"
    assert "restart worker media-worker" in stop.reason

    hooks.edit("src/ofmhelpers/features/repurpose/tasks.py", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    restart = {
        "command": f"{DEV_COMPOSE} restart worker "
        f"media-worker preview-worker edit-worker sweeps",
    }
    hooks.send("PostToolUse", tool_name="Bash", tool_input=restart)
    assert hooks.send("SubagentStop").decision == "allow"


def test_a_doc_beside_worker_code_needs_no_worker_restart(hooks: Hooks) -> None:
    hooks.edit("src/ofmhelpers/media/repurpose/CLAUDE.md", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)

    assert hooks.send("SubagentStop").decision == "allow"


def worker_code_changed(hooks: Hooks) -> Answer:
    return hooks.edit("src/ofmhelpers/features/repurpose/tasks.py", when="PostToolUse")


def restart_command(text: str) -> str:
    return text.partition("restart ")[2].partition(",")[0]


def test_a_queue_with_a_running_job_is_not_asked_to_restart(
    hooks: Hooks,
    docker_mode: Path,
) -> None:
    docker_mode.write_text("busy:media,default")

    note = worker_code_changed(hooks)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    stop = hooks.send("SubagentStop")

    for text in (note.context, stop.reason):
        assert restart_command(text) == "preview-worker edit-worker sweeps"
        assert "Do NOT restart worker media-worker" in text
    assert stop.decision == "block"


@pytest.mark.parametrize("mode", ["fail", "hang", "garbage"])
def test_a_queue_that_cannot_be_read_is_never_asked_to_restart_a_worker(
    hooks: Hooks,
    docker_mode: Path,
    mode: str,
) -> None:
    docker_mode.write_text(mode)

    worker_code_changed(hooks)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    stop = hooks.send("SubagentStop")

    assert restart_command(stop.reason) == "sweeps"
    assert (
        "Do NOT restart worker media-worker preview-worker edit-worker" in stop.reason
    )


def test_a_restart_of_the_idle_services_ends_the_ask_while_a_queue_is_busy(
    hooks: Hooks,
    docker_mode: Path,
) -> None:
    docker_mode.write_text("busy:media")
    worker_code_changed(hooks)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    restart = {
        "command": f"{DEV_COMPOSE} restart worker preview-worker edit-worker sweeps",
    }
    hooks.send("PostToolUse", tool_name="Bash", tool_input=restart)

    assert hooks.send("SubagentStop").decision == "allow"


def restart_of(
    hooks: Hooks,
    command: str,
    event: str = "PostToolUse",
    **fields: JsonValue,
) -> None:
    hooks.send(event, tool_name="Bash", tool_input={"command": command}, **fields)


def test_a_restart_of_one_service_leaves_the_others_asked_for(hooks: Hooks) -> None:
    worker_code_changed(hooks)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    restart_of(hooks, f"{DEV_COMPOSE} restart worker")

    stop = hooks.send("SubagentStop")

    assert stop.decision == "block"
    assert (
        restart_command(stop.reason) == "media-worker preview-worker edit-worker sweeps"
    )


@pytest.mark.parametrize(
    "command",
    [
        'echo "restart worker media-worker preview-worker edit-worker sweeps"',
        "docker ps | grep restart worker",
        f"{DEV_COMPOSE} logs worker",
    ],
)
def test_a_command_that_only_mentions_a_restart_is_no_restart(
    hooks: Hooks,
    command: str,
) -> None:
    worker_code_changed(hooks)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    restart_of(hooks, command)

    assert hooks.send("SubagentStop").decision == "block"


@pytest.mark.parametrize(
    ("event", "fields"),
    [
        ("PostToolUseFailure", {}),
        ("PostToolUse", {"tool_response": {"exit_code": 1}}),
    ],
)
def test_a_failed_restart_does_not_count(
    hooks: Hooks,
    event: str,
    fields: dict[str, object],
) -> None:
    worker_code_changed(hooks)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    restart_of(
        hooks,
        f"{DEV_COMPOSE} restart worker media-worker preview-worker edit-worker sweeps",
        event,
        **fields,
    )

    assert hooks.send("SubagentStop").decision == "block"


def test_an_up_without_service_names_restarts_every_service(hooks: Hooks) -> None:
    worker_code_changed(hooks)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    restart_of(hooks, f"{DEV_COMPOSE} up -d --build")

    assert hooks.send("SubagentStop").decision == "allow"


def test_a_subagent_worker_edit_is_asked_of_the_main_session_not_the_subagent(
    hooks: Hooks,
) -> None:
    subagent = Hooks(hooks.root, agent="agent-7")
    subagent.edit("src/ofmhelpers/features/repurpose/tasks.py", when="PostToolUse")
    subagent.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)

    assert subagent.send("SubagentStop").decision == "allow"

    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    stop = hooks.send("Stop")
    assert stop.decision == "block"
    assert "restart worker media-worker" in stop.reason

    restart_of(
        hooks,
        f"{DEV_COMPOSE} restart worker media-worker preview-worker edit-worker sweeps",
    )
    assert hooks.send("Stop").decision == "allow"


def test_one_call_that_restarts_and_edits_worker_code_still_asks_for_a_restart(
    hooks: Hooks,
) -> None:
    hooks.skill("code-rules")
    (hooks.root / "src" / "ofmhelpers" / "made_by_python.py").write_text("x = 1\n")
    both = (
        f"{DEV_COMPOSE} restart worker media-worker preview-worker edit-worker sweeps"
        " && python -c \"open('src/ofmhelpers/made_by_python.py','w')\""
    )
    hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": both},
        duration_ms=300,
    )
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)

    stop = hooks.send("Stop")

    assert stop.decision == "block"
    assert "restart worker" in stop.reason


def test_a_git_that_fails_after_a_shell_write_is_a_note_not_a_crash(
    hooks: Hooks,
) -> None:
    (hooks.root / ".git" / "HEAD").write_text("garbage")
    write = {"command": "python -c \"open('src/ofmhelpers/made_by_python.py','w')\""}

    answer = hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input=write,
        duration_ms=300,
    )

    assert "could not be checked for worker code" in answer.context
    assert "guard restart_workers" not in answer.stderr


def test_the_restart_advice_says_to_recheck_that_no_job_runs(hooks: Hooks) -> None:
    assert "re-check that no job runs" in worker_code_changed(hooks).context


def test_a_hanging_redis_stays_inside_the_post_call_budget(
    hooks: Hooks,
    docker_mode: Path,
) -> None:
    docker_mode.write_text("hang")
    started = time.monotonic()

    worker_code_changed(hooks)

    assert time.monotonic() - started < _guard_hook_budget_s("PostToolUse") - 3


WINDOWS_HOST = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the fake Docker Desktop is a .sh script; "
    "these tests run in the Linux tests container",
)


def start_desktop(hooks: Hooks, monkeypatch: pytest.MonkeyPatch) -> Path:
    started = hooks.root / "desktop_started"
    launcher = hooks.root / "fake_desktop.sh"
    launcher.write_text(f"#!/bin/sh\ntouch {started}\n")
    launcher.chmod(0o755)
    monkeypatch.setenv("CLAUDE_GUARDS_DOCKER_DESKTOP", str(launcher))
    return started


def wait_for(path: Path) -> bool:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.05)
    return False


@WINDOWS_HOST
def test_docker_desktop_is_started_at_session_start_when_the_engine_is_down(
    hooks: Hooks,
    docker_mode: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = start_desktop(hooks, monkeypatch)
    docker_mode.write_text("down")

    answer = hooks.send("SessionStart")

    assert "Docker Desktop was down at session start" in answer.context
    assert wait_for(started)


@WINDOWS_HOST
def test_docker_desktop_is_left_alone_when_the_engine_answers(
    hooks: Hooks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = start_desktop(hooks, monkeypatch)

    answer = hooks.send("SessionStart")

    assert answer.context == ""
    assert not wait_for(started)


@WINDOWS_HOST
def test_a_missing_docker_cli_counts_as_a_down_engine(
    hooks: Hooks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = start_desktop(hooks, monkeypatch)
    monkeypatch.setenv("CLAUDE_GUARDS_DOCKER", str(hooks.root / "no_such_docker"))

    answer = hooks.send("SessionStart")

    assert "Docker Desktop was down" in answer.context
    assert wait_for(started)


@WINDOWS_HOST
def test_a_docker_desktop_that_cannot_launch_is_reported_not_crashed(
    hooks: Hooks,
    docker_mode: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    broken = hooks.root / "not_executable"
    broken.write_text("x")
    broken.chmod(0o644)
    monkeypatch.setenv("CLAUDE_GUARDS_DOCKER_DESKTOP", str(broken))
    docker_mode.write_text("down")

    answer = hooks.send("SessionStart")

    assert "could not be started" in answer.context


def test_nothing_is_started_when_docker_desktop_is_not_installed(
    hooks: Hooks,
    docker_mode: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAUDE_GUARDS_DOCKER_DESKTOP", str(hooks.root / "absent.exe"))
    docker_mode.write_text("down")

    assert hooks.send("SessionStart").context == ""


@pytest.fixture
def hanging_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "git"
    fake.write_text("#!/bin/sh\nexec sleep 30\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


def test_a_git_that_hangs_does_not_hold_a_secrets_check_past_its_timeout(
    hooks: Hooks,
    hanging_git: None,
) -> None:
    started = time.monotonic()

    answer = hooks.send(
        "PreToolUse",
        tool_name="Write",
        tool_input={
            "file_path": str(hooks.root / "notes.txt"),
            "content": "host 203.0.113.7",
        },
    )

    assert answer.decision == "deny"
    assert "a file git tracks" in answer.reason
    assert time.monotonic() - started < 10


def test_a_hanging_git_costs_all_post_call_guards_one_shared_budget(
    hooks: Hooks,
    hanging_git: None,
) -> None:
    write = {
        "command": "python - "
        "<<'EOF'\nopen('src/ofmhelpers/features/old/service.py','w')\nEOF",
    }
    started = time.monotonic()

    answer = hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input=write,
        duration_ms=300,
    )

    assert answer.decision == "allow"
    assert time.monotonic() - started < _guard_hook_budget_s("PostToolUse") - 3


def test_a_git_that_hangs_leaves_a_visible_note_not_a_silent_pass(
    hooks: Hooks,
    hanging_git: None,
) -> None:
    write = {
        "command": "python - <<'EOF'\nopen('src/ofmhelpers/shell_made.py','w')\nEOF",
    }

    answer = hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input=write,
        duration_ms=300,
    )

    assert answer.decision == "allow"
    assert "could not be checked" in answer.context


@pytest.mark.parametrize(
    "command",
    [
        "cp /tmp/made.py src/ofmhelpers/shell_made.py",
        "mv /tmp/made.py src/ofmhelpers/shell_made.py",
        "git apply made.patch",
        "patch -p1 < made.patch",
        "ruff format src",
        "ruff check --fix src",
        "uv run --frozen ruff format src  # not --check",
        "ruff format --check src && ruff format src",
        "prettier --write src/ofmhelpers/shell_made.py",
    ],
)
def test_copy_move_patch_and_formatters_get_the_shell_write_checks(
    hooks: Hooks,
    command: str,
) -> None:
    (hooks.root / "src" / "ofmhelpers" / "shell_made.py").write_bytes(b"x = 2\r\n")

    answer = shell_wrote(hooks, command)

    assert answer.decision == "block"
    assert "CRLF written into src/ofmhelpers/shell_made.py" in answer.reason


@pytest.mark.parametrize(
    "command",
    [
        "ruff check src",
        "uv run --frozen ruff format --check src",
        "ruff format --diff src",
        "ruff check --output-format=json src",
        "ruff check src/ofmhelpers/format/",
        "grep -rn ruff docs/format.md",
    ],
)
def test_a_lint_or_format_check_is_no_shell_write(hooks: Hooks, command: str) -> None:
    (hooks.root / "src" / "ofmhelpers" / "shell_made.py").write_bytes(b"x = 2\r\n")

    answer = shell_wrote(hooks, command)

    assert answer.decision == "allow"
    assert "CRLF written" not in answer.reason


def test_a_name_appended_from_the_shell_to_an_existing_script_needs_research(
    hooks: Hooks,
) -> None:
    hooks.prompt("build the guard")
    hooks.skill("code-rules")
    tool = hooks.root / "scripts" / "old_tool.py"
    tool.write_text("x = 1\n")
    committed(hooks, "scripts/old_tool.py")
    append = "python -c \"open('scripts/old_tool.py', 'a').write('y')\""

    tool.write_text("x = 1\ny = 2\n")
    shell_wrote(hooks, append)
    assert "written from the shell" not in hooks.send("Stop").reason

    tool.write_text("x = 1\ndef run():\n    return 1\n")
    shell_wrote(hooks, append)
    stop = hooks.send("Stop")
    assert stop.decision == "block"
    assert "written from the shell (scripts/old_tool.py)" in stop.reason


def ui_check_ran(hooks: Hooks, last_line: str, command: str = UI_RUN) -> None:
    response = {
        "stdout": f"ui_check: page load\nui_check: [pass] page load: ok\n{last_line}\n",
        "stderr": "",
        "interrupted": False,
        "isImage": False,
    }
    hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": command},
        tool_response=response,
        duration_ms=60_000,
    )


def ui_report(hooks: Hooks, folder: str, result: str = "PASS", age_s: int = 0) -> str:
    report = hooks.root / "reports" / "ui-check" / folder / "report.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(
        f"# UI check /spoof\n\n- Result: {result} (0 of 7 steps failed)\n",
    )
    if age_s:
        written = time.time() - age_s
        os.utime(report, (written, written))
    return f"ui_check: {result} reports/ui-check/{folder}/report.md"


def test_a_web_only_change_needs_no_worker_restart(hooks: Hooks) -> None:
    hooks.edit("src/ofmhelpers/web/templates/x.html", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    ui_check_ran(hooks, ui_report(hooks, "spoof-new"))

    assert hooks.send("SubagentStop").decision == "allow"


def test_a_ui_change_is_looked_at_before_it_is_done(hooks: Hooks) -> None:
    hooks.edit("src/ofmhelpers/web/static/css/pages.css", when="PostToolUse")

    stop = hooks.send("Stop")
    assert stop.decision == "block"
    assert "ui_screens" in stop.reason

    hooks.edit("src/ofmhelpers/web/static/css/pages.css", when="PostToolUse")
    shot = {
        "command": f"{DEV_COMPOSE} --profile test run --rm tests "
        f"uv run --frozen python scripts/ui_screens.py r60",
    }
    hooks.send("PostToolUse", tool_name="Bash", tool_input=shot)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert hooks.send("Stop").decision == "allow"


def test_a_js_change_counts_as_looked_at_only_after_the_ui_check(hooks: Hooks) -> None:
    script = "src/ofmhelpers/web/static/js/spoof.js"
    first = hooks.edit(script, when="PostToolUse")
    assert "ui-check skill" in first.context
    assert hooks.edit(script, when="PostToolUse").context == ""
    shot = {"command": "uv run python scripts/ui_screens.py r60"}
    hooks.send("PostToolUse", tool_name="Bash", tool_input=shot)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)

    stop = hooks.send("Stop")
    assert stop.decision == "block"
    assert "scripts/ui_check.py" in stop.reason

    hooks.edit(script, when="PostToolUse")
    hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": "cat scripts/ui_check.py"},
    )
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert hooks.send("Stop").decision == "block"

    hooks.edit(script, when="PostToolUse")
    ui_check_ran(hooks, ui_report(hooks, "spoof-new"))
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert hooks.send("Stop").decision == "allow"


@pytest.mark.parametrize(
    ("last_lines", "command"),
    [
        (FAILED, UI_RUN),
        (
            "ui_check: DOWN the dev app at http://ofmhelpers:8000 does not answer",
            UI_RUN,
        ),
        ("", UI_RUN),
        ("ui_check: PASS", UI_RUN),
        (f"{FRESH_PASS}\n{FAILED}", UI_RUN),
        (FRESH_PASS, "cat scripts/ui_check.py"),
        (FRESH_PASS, "echo python ui_check passed"),
        (FRESH_PASS, f"python -c \"print('{FRESH_PASS}')\""),
        (FRESH_PASS, f"uv run python -c \"print('{FRESH_PASS}')\""),
        (f"{FAILED}\n{OLD_PASS}", f'{UI_RUN}; echo "{OLD_PASS}"'),
        (f"{FAILED}\n{FAILED_AS_PASS}", f'{UI_RUN}; echo "{FAILED_AS_PASS}"'),
        ("ui_check: PASS reports/ui-check/../../outside/report.md", UI_RUN),
    ],
)
def test_a_ui_check_counts_only_with_a_fresh_passing_report_of_a_real_run(
    hooks: Hooks,
    last_lines: str,
    command: str,
) -> None:
    ui_report(hooks, "spoof-new")
    ui_report(hooks, "spoof-old", age_s=3600)
    ui_report(hooks, "spoof-failed", result="FAIL")
    (hooks.root / "outside").mkdir()
    (hooks.root / "outside" / "report.md").write_text("- Result: PASS (0 of 7)\n")
    script = "src/ofmhelpers/web/static/js/spoof.js"
    hooks.edit(script, when="PostToolUse")
    ui_check_ran(hooks, last_lines, command)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)

    stop = hooks.send("Stop")

    assert stop.decision == "block"
    assert "scripts/ui_check.py" in stop.reason


@pytest.mark.parametrize(
    "reported",
    [
        "reports/ui-check/spoof-new/report.md",
        "/app/reports/ui-check/spoof-new/report.md",
    ],
)
def test_a_real_ui_check_pass_counts_with_its_report(
    hooks: Hooks,
    reported: str,
) -> None:
    ui_report(hooks, "spoof-new")
    script = "src/ofmhelpers/web/static/js/spoof.js"
    hooks.edit(script, when="PostToolUse")
    ui_check_ran(hooks, f"ui_check: PASS {reported}")
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)

    assert hooks.send("Stop").decision == "allow"


def test_a_screenshot_counts_only_when_ui_screens_runs(hooks: Hooks) -> None:
    css = "src/ofmhelpers/web/static/css/pages.css"
    hooks.edit(css, when="PostToolUse")
    mention = {"command": "grep -n shoot scripts/ui_screens.py"}
    hooks.send("PostToolUse", tool_name="Bash", tool_input=mention)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert "ui_screens" in hooks.send("Stop").reason

    hooks.edit(css, when="PostToolUse")
    one_page = {
        "command": 'uv run python -c "from scripts.ui_screens import shoot, sign_in"',
    }
    hooks.send("PostToolUse", tool_name="Bash", tool_input=one_page)
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert hooks.send("Stop").decision == "allow"


def test_saying_kimi_is_not_a_review(hooks: Hooks) -> None:
    hooks.edit("src/ofmhelpers/x.py", when="PostToolUse")
    hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": "echo kimi done"},
    )

    assert hooks.send("SubagentStop").decision == "block"


def test_a_shell_write_is_not_blamed_for_a_file_it_does_not_name(hooks: Hooks) -> None:
    (hooks.root / "src" / "ofmhelpers" / "other_session.py").write_bytes(
        b"x = 1  # c\r\n",
    )
    sed = {"command": "sed -i s/a/b/ src/ofmhelpers/mine.py"}

    answer = hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input=sed,
        duration_ms=300,
    )

    assert answer.decision == "allow"


def test_kimi_counts_once_the_cavecrew_reviewer_was_tried(hooks: Hooks) -> None:
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="Bash", tool_input=KIMI)

    assert hooks.send("SubagentStop").decision == "allow"


@pytest.mark.parametrize(
    "last_message",
    [
        (
            "I held off on building the guard. Tell me which "
            "route you want: pre-check only, or full hooks."
        ),
        "Both options work. Do you want the scheduled job or a manual script?",
        "The shared guard is drafted. Want me to wire it into clone-links too?",
    ],
)
def test_stopping_to_hand_a_rule_decided_choice_back_is_sent_back_once(
    hooks: Hooks,
    last_message: str,
) -> None:
    answer = hooks.send("SubagentStop", last_assistant_message=last_message)

    assert answer.decision == "block"
    assert "THE RULES DECIDE" in answer.reason
    assert (
        hooks.send(
            "SubagentStop",
            last_assistant_message=last_message,
            stop_hook_active=True,
        ).decision
        == "allow"
    )


def test_a_finished_report_stops_without_a_push_back(hooks: Hooks) -> None:
    report = (
        "Done: the egress guard refuses private hosts; "
        "14 tests passed, 0 failed. Nothing committed."
    )
    assert hooks.send("Stop", last_assistant_message=report).decision == "allow"


def test_each_owner_prompt_carries_the_claude_md_lead_rules(hooks: Hooks) -> None:
    assert (
        "SHORTEST CODE THAT GETS THE FEATURE WORKING" in hooks.prompt("fix it").context
    )
    assert hooks.prompt("<task-notification>done</task-notification>").context == ""


def test_a_broken_guard_lets_the_call_through_and_says_why(hooks: Hooks) -> None:
    (hooks.root / "scripts" / "check_no_comments.py").unlink()
    (hooks.root / "src" / "ofmhelpers" / "y.py").write_text("y = 2\n")

    answer = hooks.edit("src/ofmhelpers/y.py", when="PostToolUse")

    assert answer.decision == "allow"
    assert "guard no_comments failed, call allowed" in answer.stderr
    assert (hooks.root / "reports" / "hooks" / "errors.log").is_file()


def python_file_edited(hooks: Hooks) -> Answer:
    (hooks.root / "src" / "ofmhelpers" / "y.py").write_text("y = 2\n")
    return hooks.edit("src/ofmhelpers/y.py", when="PostToolUse")


def test_a_python_file_breaking_the_semgrep_rules_is_sent_back(
    hooks: Hooks,
    semgrep_mode: Path,
) -> None:
    semgrep_mode.write_text("found")

    answer = python_file_edited(hooks)

    assert answer.decision == "block"
    assert "semgrep rules (.semgrep.yml) broken in src/ofmhelpers/y.py" in answer.reason
    assert "model_copy(update=) banned" in answer.reason


def test_a_clean_python_file_passes_the_semgrep_rules(hooks: Hooks) -> None:
    answer = python_file_edited(hooks)

    assert answer.decision == "allow"
    assert "semgrep" not in answer.reason


def test_a_failing_semgrep_blocks_with_its_error(
    hooks: Hooks,
    semgrep_mode: Path,
) -> None:
    semgrep_mode.write_text("fail")

    answer = python_file_edited(hooks)

    assert answer.decision == "block"
    assert "semgrep could not check src/ofmhelpers/y.py (exit 7)" in answer.reason
    assert "invalid config" in answer.reason


def test_a_missing_semgrep_blocks_instead_of_passing(
    hooks: Hooks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLAUDE_GUARDS_SEMGREP", str(hooks.root / "no-such-semgrep"))

    answer = python_file_edited(hooks)

    assert answer.decision == "block"
    assert "semgrep could not check src/ofmhelpers/y.py" in answer.reason


def test_a_semgrep_that_hangs_blocks_within_its_deadline_instead_of_passing(
    hooks: Hooks,
    semgrep_mode: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    semgrep_mode.write_text("hang")
    monkeypatch.setenv("CLAUDE_GUARDS_SEMGREP_TIMEOUT_S", "1")
    started = time.monotonic()

    answer = python_file_edited(hooks)

    assert answer.decision == "block"
    assert "semgrep could not check src/ofmhelpers/y.py" in answer.reason
    assert time.monotonic() - started < 10


def test_each_parallel_semgrep_scan_writes_its_own_settings_file(
    hooks: Hooks,
    semgrep_mode: Path,
) -> None:
    semgrep_mode.write_text("settings")

    answer = python_file_edited(hooks)

    settings_files = re.findall(r"error\(settings\):([^\n]+):", answer.reason)
    assert len(settings_files) == len(set(settings_files)) == 2
    assert "shared" not in settings_files
    assert all(Path(found).name == "settings.yml" for found in settings_files)


def test_the_semgrep_deadline_fits_a_cold_start_inside_the_hook_budget() -> None:
    budget = _guard_hook_budget_s("PostToolUse")

    assert semgrep_rules.TIMEOUT_S >= 45
    assert budget - 5 >= semgrep_rules.TIMEOUT_S


def test_new_slop_an_edit_adds_is_sent_back_with_the_rule_and_its_fix(
    hooks: Hooks,
    semgrep_mode: Path,
) -> None:
    semgrep_mode.write_text("new")

    answer = python_file_edited(hooks)

    assert answer.decision == "block"
    assert (
        "New slop (.semgrep/new-code.yml, only what this change adds" in answer.reason
    )
    assert "src/ofmhelpers/y.py:3:5:error(comprehension)" in answer.reason
    assert "Typed-language standard: Go has no comprehensions" in answer.reason


def test_old_slop_elsewhere_in_an_edited_file_passes(
    hooks: Hooks,
    semgrep_mode: Path,
) -> None:
    semgrep_mode.write_text("old")

    answer = python_file_edited(hooks)

    assert answer.decision == "allow"
    assert "semgrep" not in answer.reason


def test_a_subagent_edit_is_checked_for_new_slop_the_same(
    hooks: Hooks,
    semgrep_mode: Path,
) -> None:
    semgrep_mode.write_text("new")
    subagent = Hooks(hooks.root, agent="agent-7")

    answer = python_file_edited(subagent)

    assert answer.decision == "block"
    assert "error(comprehension)" in answer.reason


def test_the_semgrep_rule_tests_are_not_scanned_by_the_rules_they_test(
    hooks: Hooks,
    semgrep_mode: Path,
) -> None:
    semgrep_mode.write_text("found")
    (hooks.root / ".semgrep").mkdir()
    (hooks.root / ".semgrep" / "new-code.py").write_text("x = [a for a in b]\n")

    answer = hooks.edit(".semgrep/new-code.py", when="PostToolUse")

    assert answer.decision == "allow"


def test_unreadable_input_is_allowed_and_logged(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(DISPATCHER)],
        input="not json",
        capture_output=True,
        text=True,
        env={**os.environ, "CLAUDE_GUARDS_ROOT": str(tmp_path)},
        check=True,
    )

    assert done.stdout == ""
    assert "guard input failed" in done.stderr


def test_an_unwritable_audit_log_still_denies_a_denied_command(hooks: Hooks) -> None:
    (hooks.root / "reports" / "hooks" / "audit.jsonl").mkdir(parents=True)

    answer = hooks.bash("git commit -m x")

    assert answer.decision == "deny"
    assert "never commit" in answer.reason
    assert "guard audit failed, call judged unaudited" in answer.stderr
    errors = (hooks.root / "reports" / "hooks" / "errors.log").read_text()
    assert " audit\nTraceback" in errors


def test_a_refusal_that_cannot_be_printed_still_refuses_by_exit_2(
    hooks: Hooks,
) -> None:
    read_only = hooks.root / "stdout"
    read_only.touch()
    payload = {
        "session_id": "s1",
        "hook_event_name": "PreToolUse",
        "cwd": str(hooks.root),
        "tool_name": "Bash",
        "tool_input": {"command": "git commit -m x"},
    }

    with read_only.open("rb") as stdout:
        done = subprocess.run(
            [sys.executable, str(DISPATCHER)],
            input=json.dumps(payload).encode(),
            stdout=stdout,
            stderr=subprocess.PIPE,
            env={
                **os.environ,
                "CLAUDE_GUARDS_ROOT": str(hooks.root),
                "PYDANTIC_DISABLE_PLUGINS": "__all__",
            },
            check=False,
        )

    stderr = done.stderr.decode()
    assert done.returncode == 2
    assert "guard response failed, call refused by exit 2" in stderr
    assert "never commit" in stderr


def test_every_call_leaves_an_audit_line(builder: Hooks) -> None:
    builder.bash("git commit -m x")

    lines = (
        (builder.root / "reports" / "hooks" / "audit.jsonl").read_text().splitlines()
    )
    last = json.loads(lines[-1])
    assert last["verdicts"] == ["git:deny"]
    assert last["target"] == "git commit -m x"


def test_a_deploy_is_followed_by_one_self_learn_pass(hooks: Hooks) -> None:
    merge = {"command": "gh pr merge 120 --merge"}
    hooks.send("PostToolUse", tool_name="Bash", tool_input=merge)

    stop = hooks.send("Stop")
    assert stop.decision == "block"
    assert "self-learn skill" in stop.reason
    assert hooks.send("Stop").decision == "allow"


def test_a_deploy_already_learned_from_ends_quietly(hooks: Hooks) -> None:
    hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": "gh workflow run deploy.yml --ref main"},
    )
    done = hooks.root / "reports" / "self-learn" / "last.txt"
    done.parent.mkdir(parents=True)
    time.sleep(0.05)
    done.write_text(
        time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() + 1)),
        encoding="utf-8",
    )

    assert hooks.send("Stop").decision == "allow"


def test_an_approved_commit_is_followed_by_one_self_learn_pass(hooks: Hooks) -> None:
    commit = {"command": "git commit -q -F msg.txt"}
    hooks.send("PostToolUse", tool_name="Bash", tool_input=commit)

    stop = hooks.send("Stop")
    assert stop.decision == "block"
    assert "self-learn skill" in stop.reason
    assert hooks.send("Stop").decision == "allow"


@pytest.mark.parametrize(
    "command",
    ["git -C . commit -qm x", "git -c user.name=t commit -qm x"],
)
def test_a_commit_with_git_options_is_followed_by_a_self_learn_pass(
    hooks: Hooks,
    command: str,
) -> None:
    hooks.send("PostToolUse", tool_name="Bash", tool_input={"command": command})

    assert hooks.send("Stop").decision == "block"


def test_no_deploy_no_self_learn_pass(hooks: Hooks) -> None:
    hooks.send("PostToolUse", tool_name="Bash", tool_input={"command": "gh pr list"})

    assert hooks.send("Stop").decision == "allow"


def test_a_deploy_run_by_a_subagent_still_holds_the_main_session(
    tmp_path: Path,
) -> None:
    hooks_root = Hooks(tmp_path, agent="sub1")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    shutil.copy(REPO / "CLAUDE.md", tmp_path / "CLAUDE.md")
    hooks_root.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": "gh pr merge 120 --merge"},
    )

    stop = Hooks(tmp_path).send("Stop")

    assert stop.decision == "block"
    assert "self-learn skill" in stop.reason


def test_a_command_that_only_mentions_a_merge_is_no_deploy(hooks: Hooks) -> None:
    text = "cat >> notes.md <<'EOF'\ngh pr merge 120 --merge\nEOF\necho 'gh pr merge 7'"
    hooks.send("PostToolUse", tool_name="Bash", tool_input={"command": text})

    assert hooks.send("Stop").decision == "allow"


def test_a_doc_edit_under_src_needs_no_review(hooks: Hooks) -> None:
    hooks.edit("src/ofmhelpers/integrations/gdrive/CLAUDE.md", when="PostToolUse")

    assert hooks.send("Stop").decision == "allow"


NEW_CSS = "src/ofmhelpers/web/static/css/new.css"
RESEARCH = "Research before new code"
NOTE = (
    "# hooks\n"
    "Pattern in repo: .claude/hooks/guards/review.py Markers\n"
    "Web: https://code.claude.com/docs/en/hooks\n"
    "Skills: code-rules\n"
    "Breaks when: service down or slow: timeout "
    "| backend 5xx/HTML/non-JSON: refused |\n"
    "crash after a side effect: replayed | 50 clicks, two tabs: one key |\n"
    "junk input: Pydantic | scale: read from the end | JS crash: no JS here\n"
)


def write_new(hooks: Hooks, relative: str = NEW_CSS) -> Answer:
    write = {"file_path": str(hooks.root / relative), "content": "a {}\n"}
    return hooks.send("PreToolUse", tool_name="Write", tool_input=write)


def looked_in_the_repo(hooks: Hooks) -> None:
    for tool, tool_input in (
        ("mcp__codegraph__codegraph_explore", {"query": "Markers review.py"}),
        ("Grep", {"pattern": "idempotency", "path": ".claude/skills"}),
    ):
        hooks.send("PostToolUse", tool_name=tool, tool_input=tool_input)


def searched_the_web(
    hooks: Hooks,
    url: str = "https://code.claude.com/docs/en/hooks",
) -> None:
    hooks.send(
        "PostToolUse",
        tool_name="WebSearch",
        tool_input={"query": "hooks"},
        tool_response={"results": [{"title": "Hooks", "url": url}]},
    )


def researched(hooks: Hooks) -> None:
    looked_in_the_repo(hooks)
    searched_the_web(hooks)


def write_note(hooks: Hooks, text: str = NOTE, age_s: float = -1.0) -> None:
    note = hooks.root / "reports" / "research" / "hooks.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(text)
    at = time.time() - age_s
    os.utime(note, (at, at))


def test_new_code_waits_for_codegraph_the_skills_search_and_a_note(
    hooks: Hooks,
) -> None:
    assert "Pattern in repo:" in hooks.prompt("build the guard").context

    denied = write_new(hooks)
    assert denied.decision == "deny"
    for missing in ("codegraph_explore", "the skills search", "a note", "Breaks when:"):
        assert missing in denied.reason

    researched(hooks)
    write_note(hooks)
    assert RESEARCH not in write_new(hooks).reason


def test_a_note_must_name_every_failure_mode(hooks: Hooks) -> None:
    hooks.prompt("build the guard")
    researched(hooks)
    write_note(
        hooks,
        NOTE.replace("scale: read from the end | JS crash: no JS here", "ok"),
    )

    denied = write_new(hooks)

    assert denied.decision == "deny"
    assert "naming scale" in denied.reason
    assert "naming JS crash" in denied.reason


def test_new_code_needs_a_web_search_even_when_the_repo_has_a_pattern(
    hooks: Hooks,
) -> None:
    hooks.prompt("build the guard")
    looked_in_the_repo(hooks)
    write_note(hooks)

    denied = write_new(hooks)
    assert denied.decision == "deny"
    assert "a web search" in denied.reason

    searched_the_web(hooks)
    assert RESEARCH not in write_new(hooks).reason


def test_a_note_needs_a_url_in_web(hooks: Hooks) -> None:
    hooks.prompt("build the guard")
    researched(hooks)
    write_note(hooks, NOTE.replace("https://code.claude.com/docs/en/hooks", "-"))

    assert "a URL in `Web:`" in write_new(hooks).reason


def test_a_url_the_search_never_returned_is_refused(hooks: Hooks) -> None:
    hooks.prompt("build the guard")
    researched(hooks)
    write_note(
        hooks,
        NOTE.replace("https://code.claude.com/docs/en/hooks", "https://example.com/a"),
    )

    denied = write_new(hooks)
    assert denied.decision == "deny"
    assert "https://example.com/a" in denied.reason
    assert "this task's web search" in denied.reason


def test_a_page_written_by_ai_does_not_count(hooks: Hooks) -> None:
    ai_page = "https://deepwiki.com/owner/repo/5-repository-pattern"
    hooks.prompt("build the guard")
    researched(hooks)
    searched_the_web(hooks, ai_page)
    write_note(hooks, NOTE.replace("https://code.claude.com/docs/en/hooks", ai_page))

    denied = write_new(hooks)
    assert denied.decision == "deny"
    assert "written by people" in denied.reason


def test_a_fetched_page_counts_as_searched(hooks: Hooks) -> None:
    page = "https://docs.sqlalchemy.org/en/20/dialects/postgresql.html"
    hooks.prompt("build the guard")
    looked_in_the_repo(hooks)
    hooks.send(
        "PostToolUse",
        tool_name="WebFetch",
        tool_input={"url": page, "prompt": "upsert"},
        tool_response="ON CONFLICT DO UPDATE",
    )
    write_note(hooks, NOTE.replace("https://code.claude.com/docs/en/hooks", page))

    assert RESEARCH not in write_new(hooks).reason


def test_a_note_from_before_the_task_does_not_count(hooks: Hooks) -> None:
    write_note(hooks, age_s=60)
    hooks.prompt("next task")
    researched(hooks)

    assert "a note" in write_new(hooks).reason


def test_a_notification_does_not_restart_the_research(hooks: Hooks) -> None:
    hooks.prompt("build the guard")
    researched(hooks)
    write_note(hooks)

    hooks.prompt("<task-notification><status>completed</status></task-notification>")

    assert RESEARCH not in write_new(hooks).reason


def missing(answer: Answer) -> str:
    return answer.reason.split("Missing since this task started: ")[1].split(".\n")[0]


def test_a_subagent_counts_only_its_own_lookups(
    hooks: Hooks,
) -> None:
    hooks.prompt("build the guard")
    subagent = Hooks(hooks.root, session=hooks.session, agent="agent-3")
    started = subagent.send("SubagentStart", agent_type="general-purpose")
    assert "Pattern in repo:" in started.context

    assert missing(write_new(subagent)).startswith(
        "codegraph_explore for the pattern; the skills search; a note",
    )

    researched(hooks)
    assert missing(write_new(subagent)).startswith(
        "codegraph_explore for the pattern; the skills search; a note",
    )

    researched(subagent)
    write_note(subagent)
    assert write_new(subagent).decision == "allow"

    other = Hooks(hooks.root, session="s2")
    other.prompt("build another guard")
    helper = Hooks(hooks.root, session="s2", agent="agent-9")
    helper.send("SubagentStart", agent_type="general-purpose")
    researched(helper)
    write_note(other)
    assert write_new(helper).decision == "allow"


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Grep", {"pattern": "idempotency", "path": ".claude/skills"}),
        (
            "Bash",
            {"command": "git grep -n -i idempotency -- .claude/skills .claude/rules"},
        ),
        ("Skill", {"skill": "failure-modes"}),
    ],
)
def test_the_skills_search_is_a_grep_a_git_grep_or_a_skill_load(
    hooks: Hooks,
    tool: str,
    tool_input: dict[str, str],
) -> None:
    hooks.prompt("build the guard")
    codegraph = {"query": "Markers review.py"}
    hooks.send(
        "PostToolUse",
        tool_name="mcp__codegraph__codegraph_explore",
        tool_input=codegraph,
    )
    searched_the_web(hooks)
    write_note(hooks)
    assert "the skills search" in missing(write_new(hooks))

    hooks.send("PostToolUse", tool_name=tool, tool_input=tool_input)

    assert RESEARCH not in write_new(hooks).reason


def test_reads_and_globs_wake_no_post_tool_guard_but_grep_skill_and_shell_do() -> None:
    settings = json.loads((REPO / ".claude" / "settings.json").read_text())
    matchers = [
        set(entry["matcher"].split("|"))
        for entry in settings["hooks"]["PostToolUse"]
        if any("guard.py" in hook["command"] for hook in entry["hooks"])
    ]

    assert len(matchers) == 1
    assert not {"Read", "Glob"} & matchers[0]
    assert {
        "Grep",
        "Skill",
        "Bash",
        "PowerShell",
        "TaskStop",
        "WebSearch",
        "WebFetch",
        "mcp__codegraph__codegraph_explore",
    } <= matchers[0]


def test_tests_docs_reports_and_edits_inside_a_function_are_never_blocked(
    hooks: Hooks,
) -> None:
    hooks.prompt("fix the bug")
    hooks.skill("code-rules")
    hooks.skill("failure-modes")
    service = "src/ofmhelpers/features/old/service.py"

    assert RESEARCH not in hooks.edit(service, old="x = 1", new="x = 2").reason
    assert RESEARCH not in write_new(hooks, "tests/unit/test_new.py").reason
    assert write_new(hooks, "docs/new.md").decision == "allow"
    assert write_new(hooks, "reports/research/x.md").decision == "allow"
    added = hooks.edit(service, old="x = 1", new="x = 1\n\n\ndef run():\n    pass")
    assert added.decision == "deny"
    assert "adds new code" in added.reason


def test_a_subagent_gets_the_owners_contract_but_a_reader_does_not(
    hooks: Hooks,
) -> None:
    subagent = Hooks(hooks.root, session=hooks.session, agent="agent-4")

    brief = subagent.send("SubagentStart", agent_type="general-purpose").context
    assert "return it in your report" in brief
    assert "main session runs the review and the worker restart" in brief
    assert subagent.send("SubagentStart", agent_type="Explore").context == ""


def transcript(hooks: Hooks, tokens: int) -> Path:
    usage = {
        "input_tokens": 2,
        "cache_creation_input_tokens": 1000,
        "cache_read_input_tokens": tokens - 1002,
    }
    lines = [
        {"type": "assistant", "message": {"usage": {"input_tokens": 9}}},
        {"type": "assistant", "message": {"usage": usage}},
        {"type": "user", "message": {"content": "x" * 200_000}},
    ]
    path = hooks.root / "transcript.jsonl"
    text = "\n".join(json.dumps(line, separators=(",", ":")) for line in lines)
    path.write_text(text + '\n{"type":"assistant","message":{"usa\n')
    return path


def test_a_big_context_is_told_once_per_200k_of_growth(hooks: Hooks) -> None:
    def prompt(path: Path) -> str:
        return hooks.send(
            "UserPromptSubmit",
            prompt="next task",
            transcript_path=str(path),
        ).context

    assert "context is" not in prompt(transcript(hooks, 390_000))
    assert "context is 450k tokens" in prompt(transcript(hooks, 450_000))
    assert "context is" not in prompt(transcript(hooks, 600_000))
    assert "context is 700k tokens" in prompt(transcript(hooks, 700_000))
    assert "context is" not in prompt(hooks.root / "missing.jsonl")

    (hooks.root / "reports" / "hooks" / "ship.open").write_text("x")
    assert "context is" not in prompt(transcript(hooks, 950_000))


def test_a_stopped_run_that_stranded_the_pre_commit_patch_says_apply_it(
    hooks: Hooks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = hooks.root / "pre-commit-home"
    home.mkdir()
    monkeypatch.setenv("PRE_COMMIT_HOME", str(home))
    tracked = hooks.root / "notes.txt"
    tracked.write_text("one\n")
    subprocess.run(["git", "-C", str(hooks.root), "add", "notes.txt"], check=True)
    tracked.write_text("two\n")
    patch = home / "patch1763700000-42"
    patch.write_bytes(
        subprocess.run(
            ["git", "-C", str(hooks.root), "diff", "--binary"],
            capture_output=True,
            check=True,
        ).stdout,
    )
    tracked.write_text("one\n")
    stop = {"task_id": "b7"}

    stranded = hooks.send("PostToolUse", tool_name="TaskStop", tool_input=stop)
    assert stranded.decision == "block"
    assert f'git apply "{patch.as_posix()}"' in stranded.reason

    tracked.write_text("two\n")
    assert (
        hooks.send("PostToolUse", tool_name="TaskStop", tool_input=stop).decision
        == "allow"
    )

    tracked.write_text("one\n")
    three_hours_ago = time.time() - 3 * 3600
    os.utime(patch, (three_hours_ago, three_hours_ago))
    assert (
        hooks.send("PostToolUse", tool_name="TaskStop", tool_input=stop).decision
        == "allow"
    )


def test_only_the_newest_pre_commit_patch_is_checked(
    hooks: Hooks,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = hooks.root / "pre-commit-home"
    home.mkdir()
    monkeypatch.setenv("PRE_COMMIT_HOME", str(home))
    tracked = hooks.root / "notes.txt"
    tracked.write_text("one\n")
    subprocess.run(["git", "-C", str(hooks.root), "add", "notes.txt"], check=True)
    tracked.write_text("two\n")
    applies = home / "patch1763700000-1"
    applies.write_bytes(
        subprocess.run(
            ["git", "-C", str(hooks.root), "diff", "--binary"],
            capture_output=True,
            check=True,
        ).stdout,
    )
    tracked.write_text("one\n")
    broken = home / "patch1763700100-2"
    broken.write_text("not a patch\n")
    now = time.time()
    os.utime(applies, (now - 120, now - 120))
    os.utime(broken, (now - 60, now - 60))
    stop = {"task_id": "b7"}

    assert (
        hooks.send("PostToolUse", tool_name="TaskStop", tool_input=stop).decision
        == "allow"
    )

    os.utime(broken, (now - 300, now - 300))
    stranded = hooks.send("PostToolUse", tool_name="TaskStop", tool_input=stop)
    assert stranded.decision == "block"
    assert applies.as_posix() in stranded.reason


def test_a_crashing_git_guard_denies_the_command_instead_of_allowing_it(
    hooks: Hooks,
) -> None:
    status = {"command": "git status"}

    answer = hooks.send(
        "PreToolUse",
        tool_name="Bash",
        tool_input=status,
        cwd="bad\x00dir",
    )

    assert answer.decision == "deny"
    assert "guard git crashed: ValueError" in answer.reason
    assert "fix it before this command" in answer.reason
    assert "guard git failed, call denied" in answer.stderr


def test_the_audit_log_rotates_past_20_mb_keeping_one_generation(
    hooks: Hooks,
) -> None:
    state = hooks.root / "reports" / "hooks"
    state.mkdir(parents=True)
    audit = state / "audit.jsonl"
    over = 20 * 1024 * 1024 + 1
    with audit.open("wb") as log:
        log.truncate(over)
    (state / "audit.jsonl.1").write_text("the generation before\n")

    hooks.bash("git status")

    assert (state / "audit.jsonl.1").stat().st_size == over
    lines = audit.read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["target"] == "git status"


def test_the_audit_log_keeps_the_shape_of_background_tasks_not_their_values(
    hooks: Hooks,
) -> None:
    tasks = [{"id": "b1", "command": "echo private-words-7", "pid": 7}]

    hooks.send(
        "PreToolUse",
        tool_name="Bash",
        tool_input={"command": "git status"},
        background_tasks=tasks,
    )

    audit = (hooks.root / "reports" / "hooks" / "audit.jsonl").read_text()
    stored = json.loads(audit.splitlines()[-1])["background"]
    assert "private-words-7" not in audit
    assert json.loads(stored) == [{"command": "str", "id": "str", "pid": "int"}]


def test_a_running_push_suite_blocks_edits_of_tracked_files_only(
    hooks: Hooks,
) -> None:
    (hooks.root / ".gitignore").write_text("/reports/\n")
    (hooks.root / "README.md").write_text("x\n")
    (hooks.root / ".claude").mkdir()
    (hooks.root / ".claude" / "settings.json").write_text("{}\n")
    tracked = ["README.md", ".claude/settings.json"]
    subprocess.run(["git", "-C", str(hooks.root), "add", *tracked], check=True)
    (hooks.root / "reports").mkdir()
    lock = hooks.root / "reports" / ".running"
    lock.write_text("push\n123\n")

    for path in tracked:
        denied = hooks.edit(path)
        assert denied.decision == "deny"
        assert "pre-push suite is running" in denied.reason
    assert hooks.edit("docs/new.md").decision == "allow"
    assert hooks.edit("reports/research/x.md").decision == "allow"

    lock.write_text("files\n123\n")
    assert hooks.edit("README.md").decision == "allow"
    assert "is running" in hooks.edit("src/ofmhelpers/x.py").reason


def committed_tree(root: Path) -> str:
    who = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com"}
    env = {
        **os.environ,
        **who,
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(root), *args],
            input="",
            capture_output=True,
            text=True,
            env=env,
            check=True,
        )
        return done.stdout.strip()

    tree = git("mktree")
    git("update-ref", "HEAD", git("commit-tree", tree, "-m", "x"))
    return tree


def test_a_green_gate_reruns_only_on_a_new_tree_or_the_owners_bare_word(
    hooks: Hooks,
) -> None:
    state = hooks.root / "reports" / "hooks"
    state.mkdir(parents=True)
    ship_open = state / "ship.open"
    ship_open.write_text("ed20257")
    os.utime(ship_open, (time.time() - 60, time.time() - 60))
    green = state / "gate.green"
    other_tree = "0" * 40
    green.write_text(f"{other_tree} {int(time.time())}")
    os.utime(green, (time.time() - 120, time.time() - 120))
    assert hooks.bash("scripts/test.sh deploy").decision == "allow"

    os.utime(green, None)
    unknown = hooks.bash("scripts/test.sh deploy")
    assert unknown.decision == "deny"
    assert "whether HEAD is still that tree is unknown" in unknown.reason

    tree = committed_tree(hooks.root)
    green.write_text(f"{tree} {int(time.time())}")
    for preset in ("deploy", "all", "push"):
        denied = hooks.bash(f"scripts/test.sh {preset}")
        assert denied.decision == "deny"
        assert "the gate is green at" in denied.reason
        assert "on this exact tree" in denied.reason
    assert hooks.bash("scripts/test.sh tests/unit/test_x.py").decision == "allow"

    green.write_text(f"{other_tree} {int(time.time())}")
    assert hooks.bash("scripts/test.sh deploy").decision == "allow"

    green.write_text(f"{tree} {int(time.time())}")
    hooks.prompt("rerun the gate")
    assert hooks.bash("scripts/test.sh deploy").decision == "deny"
    hooks.prompt("gate")
    assert hooks.bash("scripts/test.sh deploy").decision == "allow"


def test_an_existing_python_file_is_changed_with_edit_not_rewritten(
    hooks: Hooks,
) -> None:
    def write(relative: str) -> Answer:
        content = {"file_path": str(hooks.root / relative), "content": "x = 2\n"}
        return hooks.send("PreToolUse", tool_name="Write", tool_input=content)

    denied = write("src/ofmhelpers/features/old/service.py")
    assert denied.decision == "deny"
    assert "change it with Edit" in denied.reason
    assert (
        "change it with Edit" not in write("src/ofmhelpers/features/old/new.py").reason
    )
    assert write("notes.txt").decision == "allow"


def _break_a_layer(hooks: Hooks) -> None:
    (hooks.root / "src" / "ofmhelpers" / "db").mkdir()
    (hooks.root / "src" / "ofmhelpers" / "db" / "rows.py").write_text(
        "from ofmhelpers.features.old import service\n",
    )


def test_a_clean_import_graph_lets_the_review_start_and_says_so(hooks: Hooks) -> None:
    hooks.skill("manager")
    started = hooks.send("PreToolUse", tool_name="Agent", tool_input=REVIEWER)

    assert started.decision == "allow"
    assert "0 layer breaks, 0 packages importing each other" in started.context


def test_a_layer_break_stops_the_review_until_it_is_fixed(hooks: Hooks) -> None:
    hooks.skill("manager")
    _break_a_layer(hooks)

    agent = hooks.send("PreToolUse", tool_name="Agent", tool_input=REVIEWER)
    kimi = hooks.send("PreToolUse", tool_name="Bash", tool_input=KIMI)
    windows = {"command": r"python .claude\skills\kimi\ask.py review task.md x"}
    kimi_on_windows = hooks.send(
        "PreToolUse",
        tool_name="PowerShell",
        tool_input=windows,
    )

    assert agent.decision == "deny"
    assert "layer break: db.rows -> features.old.service" in agent.reason
    assert "layer break: db.rows -> features.old.service" in kimi.reason
    assert "layer break: db.rows -> features.old.service" in kimi_on_windows.reason
    (hooks.root / "src" / "ofmhelpers" / "db" / "rows.py").write_text("x = 1\n")
    assert (
        hooks.send("PreToolUse", tool_name="Agent", tool_input=REVIEWER).decision
        == "allow"
    )


def test_a_kimi_research_call_is_not_a_review(hooks: Hooks) -> None:
    _break_a_layer(hooks)
    research = {"command": 'kimi -p "what changed in rq 2.1"'}

    asked = hooks.send("PreToolUse", tool_name="Bash", tool_input=research)

    assert "layer break" not in asked.reason
    assert "Import graph" not in asked.context


def test_a_kimi_review_with_a_windows_path_counts_as_the_review(hooks: Hooks) -> None:
    windows = {"command": r"python .claude\skills\kimi\ask.py review task.md x"}
    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="Agent", tool_input=REVIEWER)
    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")
    hooks.send("PostToolUse", tool_name="PowerShell", tool_input=windows)

    assert hooks.send("Stop").decision == "allow"


def test_a_graph_that_cannot_be_read_stops_the_review(hooks: Hooks) -> None:
    (hooks.root / "src" / "ofmhelpers" / "features" / "old" / "half.py").write_text(
        "def run(:\n",
    )

    agent = hooks.send("PreToolUse", tool_name="Agent", tool_input=REVIEWER)

    assert agent.decision == "deny"
    assert "import_graph_before_review crashed" in agent.reason


def test_the_reviewer_gets_the_graph_and_other_agents_do_not(hooks: Hooks) -> None:
    hooks.skill("manager")
    _break_a_layer(hooks)
    helper = {"description": "Find code", "subagent_type": "general-purpose"}

    reviewer = hooks.send("SubagentStart", agent_type=REVIEWER["subagent_type"])
    other = hooks.send("SubagentStart", agent_type="general-purpose")
    launched = hooks.send("PreToolUse", tool_name="Agent", tool_input=helper)

    assert "layer break: db.rows -> features.old.service" in reviewer.context
    assert "Import graph" not in other.context
    assert "Import graph" not in launched.context + launched.reason
    assert launched.decision == "allow"


def test_a_shell_write_that_grows_the_baseline_is_blocked(hooks: Hooks) -> None:
    baseline = "tests/unit/architecture/baseline.json"
    (hooks.root / "tests" / "unit" / "architecture").mkdir(parents=True)
    (hooks.root / baseline).write_text('[\n"a",\n"b"\n]\n')
    committed(hooks, baseline)

    (hooks.root / baseline).write_text('[\n"a",\n"b",\n"z"\n]\n')
    grown = shell_wrote(hooks, f"python - <<'EOF'\nopen('{baseline}','w')\nEOF")
    assert grown.decision == "block"
    assert "only shrinks" in grown.reason
    assert f"git checkout -- {baseline}" in grown.reason

    (hooks.root / baseline).write_text('[\n"a"\n]\n')
    assert shell_wrote(hooks, "echo done").decision == "allow"


def test_a_shell_swap_of_one_baseline_break_for_a_new_one_is_blocked(
    hooks: Hooks,
) -> None:
    baseline = "tests/unit/architecture/baseline.json"
    (hooks.root / "tests" / "unit" / "architecture").mkdir(parents=True)
    (hooks.root / baseline).write_text('[\n"a",\n"b"\n]\n')
    committed(hooks, baseline)

    (hooks.root / baseline).write_text('[\n"a",\n"z"\n]\n')
    swapped = shell_wrote(hooks, f"python - <<'EOF'\nopen('{baseline}','w')\nEOF")

    assert swapped.decision == "block"
    assert "only shrinks" in swapped.reason


def test_a_shell_shrink_that_empties_a_baseline_list_is_allowed(hooks: Hooks) -> None:
    baseline = "tests/unit/architecture/baseline.json"
    (hooks.root / "tests" / "unit" / "architecture").mkdir(parents=True)
    (hooks.root / baseline).write_text('{\n"layers": [],\n"jobs": [\n"a"\n]\n}\n')
    committed(hooks, baseline)

    (hooks.root / baseline).write_text('{\n"layers": [],\n"jobs": []\n}\n')
    emptied = shell_wrote(hooks, f"python - <<'EOF'\nopen('{baseline}','w')\nEOF")

    assert emptied.decision == "allow", emptied.reason
    assert "only shrinks" not in emptied.context


def test_a_baseline_that_cannot_be_compared_with_head_is_reported(
    hooks: Hooks,
) -> None:
    baseline = "tests/unit/architecture/baseline.json"
    (hooks.root / "tests" / "unit" / "architecture").mkdir(parents=True)
    (hooks.root / baseline).write_text('[\n"a"\n]\n')

    answer = shell_wrote(hooks, f"python - <<'EOF'\nopen('{baseline}','w')\nEOF")

    assert answer.decision == "allow"
    assert "could not be compared with HEAD" in answer.context


def test_a_prod_host_denial_points_to_the_read_only_sources(hooks: Hooks) -> None:
    denied = hooks.bash('ssh -i key ubuntu@203.0.113.7 "uptime"')

    assert denied.decision == "deny"
    assert "Logfire" in denied.reason


def write_to(hooks: Hooks, relative: str, content: str) -> Answer:
    write = {"file_path": str(hooks.root / relative), "content": content}
    return hooks.send("PreToolUse", tool_name="Write", tool_input=write)


def test_a_plain_text_doc_under_scripts_needs_no_research(builder: Hooks) -> None:
    builder.prompt("write the guide")

    assert write_to(builder, "scripts/guide.txt", "step one\n").decision == "allow"
    assert write_to(builder, "scripts/tool.py", "x = 1\n").decision == "deny"


def test_moving_a_class_to_a_new_module_needs_no_research(
    hooks: Hooks,
    builder: Hooks,
) -> None:
    old = "src/ofmhelpers/features/old/service.py"
    (hooks.root / old).write_text("class Moved:\n    pass\n")
    committed(hooks, old)
    builder.prompt("move the class")
    builder.skill("code-rules")
    builder.skill("architecture")
    builder.skill("failure-modes")
    new = "src/ofmhelpers/features/old/moved.py"

    copied = write_to(builder, new, "class Moved:\n    pass\n")
    assert copied.decision == "deny"

    (hooks.root / old).write_text("x = 1\n")
    moved = write_to(builder, new, "class Moved:\n    pass\n")
    assert moved.decision == "allow", moved.reason
    assert write_to(builder, new, "class Brand:\n    pass\n").decision == "deny"


def test_a_safe_statement_does_not_exempt_a_shell_write_next_to_it(
    hooks: Hooks,
) -> None:
    service = "src/ofmhelpers/features/old/service.py"

    for command in (
        f"git status; echo x > {service}",
        f"scripts/test.sh tests/unit/test_x.py && cat > {service} <<'EOF'\nx = 2\nEOF",
    ):
        assert hooks.bash(command).decision == "deny"


def test_reading_an_existing_python_file_from_the_shell_is_allowed(
    hooks: Hooks,
) -> None:
    service = "src/ofmhelpers/features/old/service.py"
    heredoc = f"python - <<'EOF'\nprint(open('{service}').read())\nEOF"

    for command in (
        f'grep -n "write_text" {service}',
        f'rg "open\\(" {service}',
        heredoc,
    ):
        answer = hooks.bash(command)
        assert answer.decision == "allow", (command, answer.reason)


def test_commands_that_only_name_a_python_file_are_not_shell_writes(
    builder: Hooks,
) -> None:
    service = "src/ofmhelpers/features/old/service.py"
    body = f"Path('{service}').write_text is gone"

    for command in (
        f"echo x > {service}.bak",
        f"ls -l {service} write_text_notes.txt",
        f"tee /tmp/body.md <<'EOF'\n{body}\nEOF",
    ):
        answer = builder.bash(command)
        assert answer.decision == "allow", (command, answer.reason)


def test_a_long_path_run_in_a_command_is_judged_without_stalling(hooks: Hooks) -> None:
    long_token = "a/" * 5000

    assert hooks.bash(f"echo {long_token}x > /tmp/out.txt").decision == "allow"


def test_a_research_gate_reads_code_suffixes_in_any_case(hooks: Hooks) -> None:
    hooks.prompt("write it")

    assert write_to(hooks, "scripts/tool.MJS", "x = 1\n").decision == "deny"
    assert write_to(hooks, "scripts/tool.tsx", "x = 1\n").decision == "deny"


def test_an_import_only_router_edit_needs_no_skill(builder: Hooks) -> None:
    router = "src/ofmhelpers/web/routers/pages.py"
    (builder.root / router).parent.mkdir(parents=True)
    (builder.root / router).write_text("from a import b\nx = 1\n")

    imports = builder.edit(
        router,
        old="from a import b",
        new="from a import b, c\nlazy from d import e",
    )
    assert imports.decision == "allow"
    assert builder.edit(router, old="x = 1", new="x = 2").decision == "deny"


def test_a_statement_after_a_semicolon_on_an_import_line_is_not_import_only(
    hooks: Hooks,
) -> None:
    router = "src/ofmhelpers/web/routers/pages.py"
    (hooks.root / router).parent.mkdir(parents=True)
    (hooks.root / router).write_text("import os; x = 1\n")

    swapped = hooks.edit(router, old="import os; x = 1", new="import os; x = 2")

    assert swapped.decision == "deny"


def test_a_shell_write_to_an_existing_python_file_is_refused_before_it_runs(
    builder: Hooks,
) -> None:
    service = "src/ofmhelpers/features/old/service.py"
    heredoc = (
        f"python - <<'EOF'\nfrom pathlib import "
        f"Path\nPath('{service}').write_text('x = 2')\nEOF"
    )
    for command in (heredoc, f"sed -i s/1/2/ {service}", f"echo x > {service}"):
        refused = builder.bash(command)
        assert refused.decision == "deny"
        assert "Edit tool" in refused.reason

    staged = builder.bash(f"git add {service} && git diff --stat -- {service}")
    assert staged.decision == "allow"
    scoped = builder.bash(f"scripts/test.sh tests/unit/test_x.py # {service}")
    assert scoped.decision == "allow", scoped.reason
    fresh = builder.bash("cat > src/ofmhelpers/fresh_new.py <<'EOF'\nEOF")
    assert fresh.decision == "allow"


WORKER_FILE = "src/ofmhelpers/features/repurpose/tasks.py"
OLD_SERVICE = "src/ofmhelpers/features/old/service.py"


def a_live_builder(hooks: Hooks, agent: str = "agent-4") -> Hooks:
    builder = Hooks(hooks.root, session=hooks.session, agent=agent)
    builder.send("SubagentStart", agent_type="general-purpose")
    return builder


def test_the_main_stop_guards_wait_while_a_writing_subagent_runs(hooks: Hooks) -> None:
    builder = a_live_builder(hooks)
    hooks.edit(WORKER_FILE, when="PostToolUse")
    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")
    hooks.send(
        "PostToolUse",
        tool_name="Bash",
        tool_input={"command": "gh pr merge 120 --merge"},
    )

    assert hooks.send("Stop").decision == "allow"

    builder.send("SubagentStop")
    assert hooks.send("Stop").decision == "block"


def test_a_read_only_subagent_never_holds_the_main_stop_guards(hooks: Hooks) -> None:
    reader = Hooks(hooks.root, session=hooks.session, agent="agent-5")
    reader.send("SubagentStart", agent_type="Explore")
    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")

    assert hooks.send("Stop").decision == "block"


def test_a_live_marker_older_than_three_hours_is_ignored(hooks: Hooks) -> None:
    a_live_builder(hooks)
    marker = (
        hooks.root
        / "reports"
        / "hooks"
        / "state"
        / f"{hooks.session}-main"
        / "live-agent-4"
    )
    old = time.time() - 4 * 3600
    os.utime(marker, (old, old))
    hooks.edit("src/ofmhelpers/web/x.py", when="PostToolUse")

    assert hooks.send("Stop").decision == "block"


def test_a_subagent_stop_is_not_asked_for_the_review_but_main_still_is(
    hooks: Hooks,
) -> None:
    builder = a_live_builder(hooks)
    builder.edit("src/ofmhelpers/web/x.py", when="PostToolUse")

    assert builder.send("SubagentStop").decision == "allow"

    assert hooks.send("Stop").decision == "block"


def test_a_subagent_may_not_run_the_tests_while_another_builder_edits(
    hooks: Hooks,
) -> None:
    first = a_live_builder(hooks, "agent-4")
    a_live_builder(hooks, "agent-6")

    denied = first.bash("scripts/test.sh affected")
    assert denied.decision == "deny"
    assert "1 other builders edit this checkout" in denied.reason
    assert "the main session runs the tests once all are done" in denied.reason
    assert first.bash("ls").decision == "allow"
    assert hooks.bash("scripts/test.sh affected").decision == "allow"


def test_a_lone_subagent_may_run_the_tests(hooks: Hooks) -> None:
    builder = a_live_builder(hooks)

    assert builder.bash("scripts/test.sh affected").decision == "allow"


def test_a_heredoc_that_writes_text_and_names_an_existing_py_is_refused(
    hooks: Hooks,
) -> None:
    command = (
        "python - <<'E'\n"
        "from pathlib import Path\n"
        f'source = Path("{OLD_SERVICE}")\n'
        'Path("notes.txt").write_text(source.read_text())\n'
        "E"
    )

    denied = hooks.bash(command)

    assert denied.decision == "deny"
    assert OLD_SERVICE in denied.reason


def test_a_heredoc_after_a_cd_resolves_the_py_against_that_directory(
    hooks: Hooks,
) -> None:
    command = (
        "cd src/ofmhelpers/features/old && python - <<'E'\n"
        "from pathlib import Path\n"
        'Path("service.py").write_text("y = 2")\n'
        "E"
    )

    assert hooks.bash(command).decision == "deny"


def test_a_heredoc_that_only_reads_an_existing_py_is_allowed(hooks: Hooks) -> None:
    command = f"python - <<'E'\nprint(open(\"{OLD_SERVICE}\").read())\nE"

    assert hooks.bash(command).decision == "allow"


def test_a_script_outside_the_repo_that_rewrites_a_repo_py_is_refused(
    hooks: Hooks,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    script = tmp_path_factory.mktemp("outside") / "rewrite.py"
    script.write_text(
        f'from pathlib import Path\nPath("{OLD_SERVICE}").write_text("y = 2")\n',
        encoding="utf-8",
    )

    denied = hooks.bash(f"python {script.as_posix()}")

    assert denied.decision == "deny"
    assert OLD_SERVICE in denied.reason


def test_a_script_outside_the_repo_that_only_reads_is_allowed(
    hooks: Hooks,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    script = tmp_path_factory.mktemp("outside") / "show.py"
    script.write_text(f'print(open("{OLD_SERVICE}").read())\n', encoding="utf-8")

    assert hooks.bash(f"python {script.as_posix()}").decision == "allow"


def test_the_container_ruff_advice_names_the_windows_mount_flag(hooks: Hooks) -> None:
    denied = hooks.bash("ruff check src")

    assert denied.decision == "deny"
    assert "--ignore EXE002" in denied.reason


def test_a_semgrep_finding_names_the_whole_repo_scan(
    hooks: Hooks,
    semgrep_mode: Path,
) -> None:
    semgrep_mode.write_text("found")

    found = hooks.edit("src/ofmhelpers/x.py", when="PostToolUse")

    assert "bash scripts/semgrep.sh -> reports/semgrep/latest.txt" in found.reason


def test_a_subagent_may_not_write_claude_md_or_rules_or_skills(hooks: Hooks) -> None:
    builder = Hooks(hooks.root, session=hooks.session, agent="agent-4")

    for path in (
        "CLAUDE.md",
        "src/ofmhelpers/features/x/CLAUDE.md",
        ".claude/rules/code.md",
        ".claude/skills/ship/SKILL.md",
    ):
        denied = builder.edit(path)
        assert denied.decision == "deny"
        assert "the main session writes docs after review" in denied.reason
    code = builder.edit("src/ofmhelpers/x.py")
    assert "the main session writes docs after review" not in code.reason
    assert hooks.edit("CLAUDE.md").decision == "allow"


def test_reading_the_test_script_is_not_a_test_run(hooks: Hooks) -> None:
    first = a_live_builder(hooks, "agent-4")
    a_live_builder(hooks, "agent-6")

    assert first.bash("cat scripts/test.sh").decision == "allow"
    assert first.bash("bash scripts/test.sh affected").decision == "deny"


def test_the_subagent_brief_asks_for_the_skills_before_the_first_edit(
    hooks: Hooks,
) -> None:
    builder = Hooks(hooks.root, session=hooks.session, agent="agent-4")

    brief = builder.send("SubagentStart", agent_type="general-purpose").context

    assert "load the skills of every path you will touch" in brief


def test_a_research_note_copied_from_an_older_note_is_refused(hooks: Hooks) -> None:
    hooks.prompt("build the guard")
    researched(hooks)
    older = hooks.root / "reports" / "research" / "older.md"
    older.parent.mkdir(parents=True, exist_ok=True)
    older.write_text(NOTE.replace("# hooks", "# older"))
    at = time.time() - 3600
    os.utime(older, (at, at))
    write_note(hooks)

    denied = write_new(hooks)

    assert denied.decision == "deny"
    assert "copied from an older note" in denied.reason


MANAGER = "The main session is the manager (CLAUDE.md ROLES, manager skill)"


def test_a_subagents_research_survives_notifications_and_owner_prompts(
    hooks: Hooks,
) -> None:
    hooks.prompt("build the guard")
    builder = Hooks(hooks.root, session=hooks.session, agent="agent-3")
    builder.send("SubagentStart", agent_type="general-purpose")
    researched(builder)
    write_note(builder)

    hooks.prompt("<task-notification><status>completed</status></task-notification>")
    hooks.prompt("one more thing for the manager")

    assert write_new(builder).decision == "allow"


@pytest.mark.parametrize(
    "path",
    [
        "src/ofmhelpers/x.py",
        "tests/unit/test_x.py",
        "scripts/x.sh",
        "alembic/versions/x.py",
        ".claude/hooks/guards/x.py",
        ".semgrep.yml",
        "pyproject.toml",
        "uv.lock",
        "Dockerfile",
        "docker-compose.dev.yml",
        ".github/workflows/ci.yml",
        "src/ofmhelpers/web/static/js/x.js",
        "src/ofmhelpers/web/templates/x.html",
        "anywhere/x.sql",
    ],
)
def test_the_main_session_may_not_edit_code_but_an_agent_may(
    hooks: Hooks,
    path: str,
) -> None:
    builder = Hooks(hooks.root, session=hooks.session, agent="agent-4")

    denied = hooks.edit(path)

    assert denied.decision == "deny"
    assert MANAGER in denied.reason
    assert MANAGER not in builder.edit(path).reason


@pytest.mark.parametrize(
    "path",
    [
        "reports/research/x.md",
        "backlog/IMPROVEMENTS.md",
        "BRAIN.md",
        "CLAUDE.md",
        "src/ofmhelpers/features/x/CLAUDE.md",
        ".claude/rules/code.md",
        ".claude/skills/manager/SKILL.md",
    ],
)
def test_the_main_session_writes_docs_reports_and_briefs(
    hooks: Hooks,
    path: str,
) -> None:
    assert MANAGER not in hooks.edit(path).reason


def test_the_main_session_may_edit_files_outside_the_repo(
    hooks: Hooks,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    scratch = tmp_path_factory.mktemp("scratchpad") / "brief.md"
    tool_input = {"file_path": str(scratch), "old_string": "a", "new_string": "b"}

    answer = hooks.send("PreToolUse", tool_name="Edit", tool_input=tool_input)

    assert answer.decision == "allow"


@pytest.mark.parametrize(
    "command",
    ["git add src/ofmhelpers/x.py", "git commit -m x", "git push origin dev"],
)
def test_the_main_session_never_stages_commits_or_pushes(
    hooks: Hooks,
    command: str,
) -> None:
    builder = Hooks(hooks.root, session=hooks.session, agent="agent-4")
    hooks.prompt("ship")

    denied = hooks.bash(command, background=True)

    assert denied.decision == "deny"
    assert MANAGER in denied.reason
    assert MANAGER not in builder.bash(command, background=True).reason


@pytest.mark.parametrize(
    "command",
    [
        "echo x > src/ofmhelpers/x.py",
        "echo x >> tests/unit/test_x.py",
        "sed -i 's/a/b/' src/ofmhelpers/x.py",
        "cat notes.txt | tee scripts/x.sh",
        "cp /tmp/x.py src/ofmhelpers/x.py",
        "Set-Content -Path src\\ofmhelpers\\x.py -Value 1",
        "python -c \"open('scripts/x.py', 'w').write('x')\"",
        "uv run python -c \"import pathlib; pathlib.Path('src/x.py').write_text('')\"",
        "ruff format src",
        "git apply fix.patch",
    ],
)
def test_the_main_session_may_not_write_code_from_the_shell(
    hooks: Hooks,
    command: str,
) -> None:
    builder = Hooks(hooks.root, session=hooks.session, agent="agent-4")

    denied = hooks.bash(command)

    assert denied.decision == "deny"
    assert MANAGER in denied.reason
    assert MANAGER not in builder.bash(command).reason


@pytest.mark.parametrize(
    "command",
    [
        "git log --oneline -5",
        "git status --short",
        "git diff src/ofmhelpers/x.py",
        "git diff src/ofmhelpers/x.py > reports/x.diff 2>&1",
        "docker ps",
        "docker logs ofmhelpers-worker --tail 50",
        "curl -s http://localhost:8000/health",
        "python scripts/logfire_query.py errors",
        "echo brief > reports/research/x.md",
    ],
)
def test_the_main_session_reads_freely(hooks: Hooks, command: str) -> None:
    assert MANAGER not in hooks.bash(command).reason


def test_a_main_session_script_is_judged_by_the_paths_it_writes(
    hooks: Hooks,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    brief = tmp_path_factory.mktemp("scratchpad") / "briefs" / "next.md"
    edits_brief = (
        "python - <<'EOF'\nfrom pathlib import Path\n"
        f"brief = Path(r'{brief}')\n"
        "text = brief.read_text()\n"
        "brief.write_text(text.replace('src/x.py', 'echo > src/ofmhelpers/y.py'))\n"
        "EOF"
    )
    edits_code = (
        "python - <<'EOF'\nfrom pathlib import Path\n"
        "Path('src/ofmhelpers/x.py').write_text('x = 1')\nEOF"
    )
    quotes_code = "tee /tmp/body.md <<'EOF'\nPath('src/x.py').write_text(x)\nEOF"

    assert MANAGER not in hooks.bash(edits_brief).reason
    assert MANAGER not in hooks.bash(quotes_code).reason
    assert MANAGER in hooks.bash(edits_code).reason


def test_the_owners_override_lets_one_edit_through_once(hooks: Hooks) -> None:
    hooks.prompt("manager may edit the one typo in x.py")

    assert MANAGER not in hooks.edit("src/ofmhelpers/x.py").reason
    assert MANAGER in hooks.edit("src/ofmhelpers/x.py").reason

    hooks.prompt("Manager may edit it again")
    hooks.prompt("<task-notification><status>completed</status></task-notification>")
    assert MANAGER not in hooks.bash("git commit -m x").reason

    hooks.prompt("manager may edit")
    hooks.prompt("never mind")
    assert MANAGER in hooks.edit("src/ofmhelpers/x.py").reason


def test_the_main_session_loads_the_manager_skill_before_spawning_an_agent(
    hooks: Hooks,
) -> None:
    builder = Hooks(hooks.root, session=hooks.session, agent="agent-4")

    denied = hooks.send("PreToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert denied.decision == "deny"
    assert "load the manager skill first" in denied.reason
    spawned = builder.send("PreToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert "load the manager skill first" not in spawned.reason

    hooks.skill("manager")
    spawned = hooks.send("PreToolUse", tool_name="Agent", tool_input=REVIEWER)
    assert "load the manager skill first" not in spawned.reason


def test_every_owner_prompt_carries_the_manager_role(hooks: Hooks) -> None:
    reminder = hooks.prompt("fix the button").context

    assert "Main session = manager / code owner / distinguished engineer" in reminder
    assert "The main session never edits code, never commits" in reminder
