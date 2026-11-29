# Copyright (C) 2026 jpkrajewski

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from repo_paths import REPO

FAKE_DOCKER = """#!/usr/bin/env bash
case "$*" in
  *affected_tests.py*)
    [ -f "$FAKE_SELECTOR_FAILS" ] && { echo "Traceback: selector" >&2; exit 3; }
    printf '%s\n' "$@" > "$FAKE_SELECTOR_ARGS"
    [ -n "$FAKE_SELECTOR_E2E" ] && echo tests/e2e/test_page.py
    [ "$FAKE_SELECTOR_E2E" = only ] && exit 0
    echo tests/unit/x/test_a.py
    echo "tests/unit/with space/test_b.py"
    ;;
  *test_summary.py*)
    printf '%s\n' "$@" > "$FAKE_SUMMARY_ARGS"
    echo "RESULT $FAKE_RESULT"
    exit "$FAKE_SUMMARY_EXIT"
    ;;
  *pytest*"-m e2e and "*) echo "ran browser pytest $*"; exit "$FAKE_BROWSER_EXIT" ;;
  *pytest*) echo "ran pytest $*"; exit "$FAKE_PYTEST_EXIT" ;;
  *) ;;
esac
"""


class Project:
    def __init__(self, root: Path):
        self.root = root
        bin_dir = root.parent / "bin"
        bin_dir.mkdir()
        docker = bin_dir / "docker"
        docker.write_text(FAKE_DOCKER, encoding="utf-8")
        docker.chmod(0o755)
        self.selector_fails = root.parent / "selector-fails"
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "FAKE_SELECTOR_FAILS": str(self.selector_fails),
            "FAKE_SELECTOR_ARGS": str(root.parent / "selector-args"),
            "FAKE_SELECTOR_E2E": "",
            "FAKE_SUMMARY_ARGS": str(root.parent / "summary-args"),
            "FAKE_RESULT": "GREEN",
            "FAKE_SUMMARY_EXIT": "0",
            "FAKE_PYTEST_EXIT": "0",
            "FAKE_BROWSER_EXIT": "0",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        (root / "scripts").mkdir(parents=True)
        shutil.copy(REPO / "scripts/test.sh", root / "scripts/test.sh")
        (root / ".gitignore").write_text("reports/\n", encoding="utf-8")
        (root / "app.py").write_text("v1", encoding="utf-8")
        self.git("init", "-q", "-b", "dev")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "first")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "scripts/test.sh", *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    @property
    def gate_green(self) -> Path:
        return self.root / "reports/hooks/gate.green"

    @property
    def summarized(self) -> list[str]:
        summary_args = Path(self.env["FAKE_SUMMARY_ARGS"])
        lines = summary_args.read_text(encoding="utf-8").splitlines()
        return lines[lines.index("scripts/test_summary.py") + 1 :]


@pytest.fixture
def project(tmp_path) -> Project:
    root = tmp_path / "project"
    root.mkdir()
    return Project(root)


def test_a_bare_green_deploy_on_a_clean_tree_writes_the_gate(project):
    result = project.run("deploy")
    assert result.returncode == 0, result.stderr
    assert project.gate_green.read_text(encoding="utf-8").split()[0] == project.git(
        "rev-parse",
        "HEAD^{tree}",
    )


@pytest.mark.parametrize("extra", [["tests/x.py"], ["-k", "name"]])
def test_a_deploy_with_extra_arguments_never_writes_the_gate(project, extra):
    result = project.run("deploy", *extra)
    assert result.returncode == 0, result.stderr
    assert not project.gate_green.exists()


def test_a_red_deploy_never_writes_the_gate(project):
    project.env["FAKE_PYTEST_EXIT"] = "1"
    assert project.run("deploy").returncode == 1
    assert not project.gate_green.exists()


def test_a_deploy_started_on_a_dirty_tree_never_writes_the_gate(project):
    (project.root / "app.py").write_text("v2", encoding="utf-8")
    assert project.run("deploy").returncode == 0
    assert not project.gate_green.exists()


def test_push_is_skipped_only_on_the_tree_the_gate_passed_and_clean(project):
    assert project.run("deploy").returncode == 0
    skipped = project.run("push")
    assert skipped.returncode == 0
    assert "push skipped" in skipped.stdout
    assert "ran pytest" not in skipped.stdout

    with_arguments = project.run("push", "tests/x.py")
    assert "push skipped" not in with_arguments.stdout
    assert "ran pytest" in with_arguments.stdout

    (project.root / "app.py").write_text("v2", encoding="utf-8")
    dirty = project.run("push")
    assert "push skipped" not in dirty.stdout
    assert "ran pytest" in dirty.stdout

    project.git("commit", "-q", "-am", "second")
    other_tree = project.run("push")
    assert "push skipped" not in other_tree.stdout
    assert "ran pytest" in other_tree.stdout


def test_affected_runs_what_the_selector_names_paths_with_spaces_included(project):
    (project.root / "my file.py").write_text("x", encoding="utf-8")
    result = project.run("affected")
    assert result.returncode == 0, result.stderr
    assert "affected: 2 test files" in result.stdout
    assert "ran pytest" in result.stdout
    arguments = Path(project.env["FAKE_SELECTOR_ARGS"]).read_text(encoding="utf-8")
    assert "my file.py" in arguments.splitlines()
    assert "tests/unit/x/test_a.py" in result.stdout
    assert "tests/unit/with space/test_b.py" in result.stdout


def test_affected_runs_the_heavy_tests_of_the_files_it_picks(project):
    (project.root / "app.py").write_text("v2", encoding="utf-8")
    result = project.run("affected")
    assert result.returncode == 0, result.stderr
    assert "-m not e2e and not live and not snapshot and not paid" in result.stdout
    assert "not heavy" not in result.stdout


def test_affected_runs_the_e2e_files_it_picks_in_a_browser_run(project):
    project.env["FAKE_SELECTOR_E2E"] = "mixed"
    (project.root / "app.py").write_text("v2", encoding="utf-8")
    result = project.run("affected")
    assert result.returncode == 0, result.stderr
    plain = re.search(r"^ran pytest .*$", result.stdout, re.MULTILINE)
    browser = re.search(r"^ran browser pytest .*$", result.stdout, re.MULTILINE)
    assert plain is not None
    assert browser is not None
    assert "tests/e2e/test_page.py" not in plain[0]
    assert "tests/unit/x/test_a.py" in plain[0]
    assert "tests/e2e/test_page.py" in browser[0]
    assert "tests/unit/x/test_a.py" not in browser[0]
    assert " -n " not in browser[0]


def test_affected_is_red_when_its_browser_run_fails(project):
    project.env["FAKE_SELECTOR_E2E"] = "mixed"
    project.env["FAKE_BROWSER_EXIT"] = "1"
    (project.root / "app.py").write_text("v2", encoding="utf-8")
    result = project.run("affected")
    assert result.returncode == 1
    assert "ran browser pytest" in result.stdout


def test_affected_with_only_e2e_files_runs_one_browser_run(project):
    project.env["FAKE_SELECTOR_E2E"] = "only"
    (project.root / "app.py").write_text("v2", encoding="utf-8")
    result = project.run("affected")
    assert result.returncode == 0, result.stderr
    assert re.search(r"^ran pytest ", result.stdout, re.MULTILINE) is None
    assert "ran browser pytest" in result.stdout
    assert "tests/e2e/test_page.py" in result.stdout


def test_affected_fails_when_the_selector_crashes(project):
    project.selector_fails.touch()
    result = project.run("affected")
    assert result.returncode == 1
    assert "selector crashed" in result.stderr
    assert "Traceback: selector" in result.stderr
    assert "no test belongs" not in result.stdout
    assert "ran pytest" not in result.stdout


@pytest.mark.parametrize(
    ("preset", "selected"),
    [
        ("deploy", "not snapshot and not paid"),
        ("all", "not live and not snapshot and not heavy and not paid"),
    ],
)
def test_the_browser_tests_of_a_full_preset_run_in_a_pytest_run_of_their_own(
    project,
    preset,
    selected,
):
    result = project.run(preset)
    assert result.returncode == 0, result.stderr
    ordinary, browser = result.stdout.split("ran browser pytest", 1)
    assert f"-m not e2e and {selected} -n auto" in ordinary
    assert f"-m e2e and {selected}" in browser
    assert "-n auto" not in browser
    assert result.stdout.count("test.sh: pytest exit") == 1
    assert project.summarized == [
        "--every-run-collects",
        "reports/latest/report.json",
        "reports/latest/report-e2e.json",
    ]


@pytest.mark.parametrize(
    ("preset", "selected"),
    [
        ("deploy", "not snapshot and not paid"),
        ("all", "not live and not snapshot and not heavy and not paid"),
    ],
)
def test_a_callers_marker_narrows_each_half_of_a_full_preset(project, preset, selected):
    result = project.run(preset, "-m", "not e2e")
    assert result.returncode == 0, result.stderr
    ordinary, browser = re.findall(r"^ran .*$", result.stdout, re.MULTILINE)
    assert f"-m not e2e and {selected} and (not e2e) -n auto" in ordinary
    assert f"-m e2e and {selected} and (not e2e)" in browser
    assert ordinary.count("-m ") == 1
    assert browser.count("-m ") == 1


def test_a_red_browser_run_makes_the_deploy_red_and_writes_no_gate(project):
    project.env["FAKE_BROWSER_EXIT"] = "1"
    result = project.run("deploy")
    assert result.returncode == 1
    assert "test.sh: pytest exit 1 in" in result.stdout
    assert not project.gate_green.exists()


@pytest.mark.parametrize(
    ("ordinary", "browser", "verdict", "final"),
    [
        ("5", "0", 0, 0),
        ("0", "5", 0, 0),
        ("5", "1", 1, 1),
        ("1", "0", 1, 1),
        ("5", "5", 5, 1),
    ],
)
def test_a_half_that_collected_nothing_leaves_the_verdict_to_the_other(
    project,
    ordinary,
    browser,
    verdict,
    final,
):
    project.env["FAKE_PYTEST_EXIT"] = ordinary
    project.env["FAKE_BROWSER_EXIT"] = browser
    project.env["FAKE_SUMMARY_EXIT"] = str(final)
    result = project.run("deploy", "tests/unit/x.py")
    assert result.returncode == final
    assert f"test.sh: pytest exit {verdict} in" in result.stdout


@pytest.mark.parametrize("preset", ["deploy", "all"])
@pytest.mark.parametrize(("ordinary", "browser"), [("5", "0"), ("0", "5")])
def test_a_bare_full_run_whose_half_collected_nothing_is_red_and_writes_no_gate(
    project,
    preset,
    ordinary,
    browser,
):
    project.env["FAKE_PYTEST_EXIT"] = ordinary
    project.env["FAKE_BROWSER_EXIT"] = browser
    project.env["FAKE_RESULT"] = "NOT GREEN"
    project.env["FAKE_SUMMARY_EXIT"] = "1"
    result = project.run(preset)
    assert result.returncode == 1
    assert "test.sh: pytest exit 5 in" in result.stdout
    assert project.summarized[0] == "--every-run-collects"
    assert not project.gate_green.exists()


def test_a_narrowed_full_run_lets_an_empty_half_pass(project):
    project.env["FAKE_BROWSER_EXIT"] = "5"
    result = project.run("deploy", "tests/unit/x.py")
    assert result.returncode == 0, result.stderr
    assert "--every-run-collects" not in project.summarized


@pytest.mark.parametrize("arguments", [["push"], ["e2e"], ["tests/x.py"]])
def test_every_other_run_stays_one_pytest_run(project, arguments):
    result = project.run(*arguments)
    assert result.returncode == 0, result.stderr
    assert "ran pytest" in result.stdout
    assert "ran browser pytest" not in result.stdout
    assert project.summarized == ["reports/latest/report.json"]
