# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

from codemods.runner import Run
from codemods.uppercase_constant import UppercaseConstantCodemod


def project(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "src" / "pkg"
    for name, text in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return root


def run(root: Path, excluded: tuple[str, ...] = ()) -> UppercaseConstantCodemod:
    codemod = UppercaseConstantCodemod()
    codemod.prepare([root], excluded)
    Run([root], excluded).apply(codemod)
    codemod.finish()
    return codemod


def test_a_constant_moves_into_a_new_constants_model(tmp_path):
    root = project(
        tmp_path,
        {"a.py": "THUMB_SIZE = 270\n\n\ndef size():\n    return THUMB_SIZE\n"},
    )
    run(root)
    constants = (root / "constants.py").read_text(encoding="utf-8")
    assert "class PkgConstants(BaseModel):" in constants
    assert "thumb_size: int = 270" in constants
    assert "def pkg_constants() -> PkgConstants:" in constants
    moved = (root / "a.py").read_text(encoding="utf-8")
    assert "THUMB_SIZE" not in moved
    assert "return pkg_constants().thumb_size" in moved
    assert "from pkg.constants import pkg_constants" in moved


def test_an_importing_module_uses_the_accessor(tmp_path):
    root = project(
        tmp_path,
        {
            "a.py": "LIMIT = 5\n",
            "b.py": "from pkg.a import LIMIT\n\n\ndef over(count):\n    return count "
            "> LIMIT\n",
        },
    )
    run(root)
    importer = (root / "b.py").read_text(encoding="utf-8")
    assert "from pkg.a import" not in importer
    assert "count > pkg_constants().limit" in importer


def test_a_regex_constant_keeps_its_pattern_type(tmp_path):
    root = project(
        tmp_path,
        {
            "a.py": 'import re\n\n_CITE = re.compile(r"@(Image)")\n\n\ndef '
            "find(text"
            "):\n    return _CITE.findall(text)\n",
        },
    )
    run(root)
    constants = (root / "constants.py").read_text(encoding="utf-8")
    assert 'cite: re.Pattern[str] = re.compile(r"@(Image)")' in constants
    assert "import re" in constants


def test_a_constant_built_from_another_constant_follows_it(tmp_path):
    root = project(tmp_path, {"a.py": "DAY = 86400\nWEEK = 7 * DAY\n"})
    run(root)
    constants = (root / "constants.py").read_text(encoding="utf-8")
    assert "week: int = 7 * day" in constants


def test_a_constant_named_in_a_string_stays_and_is_listed(tmp_path):
    root = project(
        tmp_path,
        {
            "a.py": "LIMIT = 5\n",
            "t.py": 'def t(monkeypatch, a):\n    monkeypatch.setattr(a, "LIMIT", 9)\n',
        },
    )
    codemod = run(root)
    assert (root / "a.py").read_text(encoding="utf-8") == "LIMIT = 5\n"
    assert any("LIMIT" in line for line in codemod.skipped())


def test_a_constant_imported_from_an_excluded_folder_stays(tmp_path):
    root = project(
        tmp_path,
        {
            "a.py": "LIMIT = 5\n",
            "features/use.py": "from pkg.a import LIMIT\n\nprint(LIMIT)\n",
        },
    )
    run(root, excluded=("features",))
    assert (root / "a.py").read_text(encoding="utf-8") == "LIMIT = 5\n"


def test_a_value_that_is_not_a_plain_literal_stays(tmp_path):
    root = project(tmp_path, {"a.py": "ROOT = Path('x')\n"})
    run(root)
    assert (root / "a.py").read_text(encoding="utf-8") == "ROOT = Path('x')\n"


def test_new_fields_join_the_existing_constants_model(tmp_path):
    constants = (
        "from functools import lru_cache\n\n"
        "from pydantic import BaseModel, ConfigDict\n\n\n"
        "class PkgSettings(BaseModel):\n"
        "    model_config = ConfigDict(frozen=True)\n"
        "    old: int = 1\n\n\n"
        "@lru_cache(maxsize=1)\n"
        "def pkg_settings() -> PkgSettings:\n"
        "    return PkgSettings()\n"
    )
    root = project(tmp_path, {"a.py": "LIMIT = 5\n", "constants.py": constants})
    run(root)
    text = (root / "constants.py").read_text(encoding="utf-8")
    assert "limit: int = 5" in text
    assert text.count("class PkgSettings") == 1
