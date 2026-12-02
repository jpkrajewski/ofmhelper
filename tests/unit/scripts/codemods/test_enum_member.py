# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

import libcst as cst
from codemods.enum_member import EnumMemberCodemod

DEFINITION = (
    "from enum import StrEnum\n\n\n"
    "class JobStatus(StrEnum):\n"
    '    running = "running"\n'
    '    needsReview = "needs_review"\n'
    "    DONE = 'done'\n"
)


def prepared(
    tmp_path: Path,
    files: dict[str, str],
    excluded: tuple[str, ...] = (),
) -> EnumMemberCodemod:
    for name, text in files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    codemod = EnumMemberCodemod()
    codemod.prepare([tmp_path], excluded)
    return codemod


def rewritten(codemod: EnumMemberCodemod, source: str) -> str:
    return codemod.transform(cst.parse_module(source)).code


def test_members_are_uppercased_and_the_values_stay(tmp_path):
    codemod = prepared(tmp_path, {"a.py": DEFINITION})
    result = rewritten(codemod, DEFINITION)
    assert 'RUNNING = "running"' in result
    assert 'NEEDS_REVIEW = "needs_review"' in result
    assert "DONE = 'done'" in result


def test_references_by_attribute_are_renamed(tmp_path):
    codemod = prepared(tmp_path, {"a.py": DEFINITION})
    source = "def f(job):\n    return job.status is JobStatus.running\n"
    assert (
        rewritten(codemod, source)
        == "def f(job):\n    return job.status is JobStatus.RUNNING\n"
    )


def test_a_qualified_reference_is_renamed(tmp_path):
    codemod = prepared(tmp_path, {"a.py": DEFINITION})
    assert "schema.JobStatus.RUNNING" in rewritten(
        codemod,
        "x = schema.JobStatus.running\n",
    )


def test_a_name_lookup_by_string_is_renamed(tmp_path):
    codemod = prepared(tmp_path, {"a.py": DEFINITION})
    assert (
        rewritten(codemod, 'x = JobStatus["running"]\n') == 'x = JobStatus["RUNNING"]\n'
    )


def test_an_attribute_of_another_object_with_the_same_name_stays(tmp_path):
    codemod = prepared(tmp_path, {"a.py": DEFINITION})
    assert rewritten(codemod, "x = job.running\n") == "x = job.running\n"


def test_a_local_variable_inside_an_enum_method_stays(tmp_path):
    source = (
        DEFINITION
        + "\n    def flag(self):\n        running = 1\n        return running\n"
    )
    codemod = prepared(tmp_path, {"a.py": source})
    assert "running = 1" in rewritten(codemod, source)


def test_jinja_templates_are_renamed(tmp_path):
    codemod = prepared(tmp_path, {"a.py": DEFINITION})
    assert (
        codemod.transform_text("{% if s == JobStatus.running %}")
        == "{% if s == JobStatus.RUNNING %}"
    )


def test_an_enum_that_an_excluded_folder_mentions_is_left_for_the_second_run(tmp_path):
    codemod = prepared(
        tmp_path,
        {"a.py": DEFINITION, "features/use.py": "x = JobStatus.running\n"},
        excluded=("features",),
    )
    assert rewritten(codemod, DEFINITION) == DEFINITION
    assert codemod.skipped() == ["deferred to the excluded folders: JobStatus"]
