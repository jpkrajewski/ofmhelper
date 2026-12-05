# Copyright (C) 2026 jpkrajewski

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from repo_paths import REPO

FAKE_UVX = """#!/usr/bin/env bash
printf '%s\\n' "${SEMGREP_SETTINGS_FILE:-shared}" >> "$FAKE_SETTINGS_SEEN"
exit 0
"""


class SemgrepScript:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.seen = root.parent / "settings_seen"
        bin_dir = root.parent / "bin"
        bin_dir.mkdir()
        uvx = bin_dir / "uvx"
        uvx.write_text(FAKE_UVX, encoding="utf-8")
        uvx.chmod(0o755)
        self.env = os.environ.copy()
        self.env.update(
            {
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "FAKE_SETTINGS_SEEN": str(self.seen),
            },
        )
        (root / "scripts").mkdir(parents=True)
        shutil.copy(REPO / "scripts/semgrep.sh", root / "scripts/semgrep.sh")

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "scripts/semgrep.sh", *arguments],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def settings_seen(self) -> list[str]:
        return self.seen.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def script(tmp_path: Path) -> SemgrepScript:
    root = tmp_path / "project"
    root.mkdir()
    return SemgrepScript(root)


def test_every_semgrep_run_gets_its_own_settings_file_removed_afterwards(
    script: SemgrepScript,
) -> None:
    for arguments in (("src/a.py",), ("new", "HEAD", "src/a.py"), ("test",), ()):
        result = script.run(*arguments)
        assert result.returncode == 0, result.stderr

    seen = script.settings_seen()
    assert "shared" not in seen
    assert len(seen) == 6
    assert len(set(seen)) == 4
    for settings in seen:
        assert Path(settings).name == "settings.yml"
        assert not Path(settings).parent.exists()
