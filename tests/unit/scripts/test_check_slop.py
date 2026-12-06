# Copyright (C) 2026 jpkrajewski

lazy from pathlib import Path

import check_slop

MAPPER = """\
def device(row):
    return Device(
        id=row.id,
        name=row.name,
        model=row.model,
        serial=row.serial,
    )
"""
THREE_FIELDS = (
    "def size(row):\n"
    "    return Size(width=row.width, height=row.height, depth=row.depth)\n"
)
TWO_SOURCES = (
    "def device(row, other):\n"
    "    return Device(id=row.id, name=row.name, model=other.model, "
    "serial=other.serial)\n"
)


def diff_adding(path: str, first: int, count: int) -> str:
    return f"+++ b/{path}\n@@ -0,0 +{first},{count} @@\n"


def written(root: Path, relative: str, text: str) -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return relative


def test_a_new_hand_mapper_is_named_with_its_line_and_the_fix(tmp_path: Path):
    relative = written(tmp_path, "src/ofmhelpers/x.py", MAPPER)

    [found] = check_slop.new_slop(tmp_path, diff_adding(relative, 2, 6))

    assert found.startswith("src/ofmhelpers/x.py:2: hand-mapped-object:")
    assert "(id=..., name=..., model=..., serial=...)" in found
    assert "model_validate(row, from_attributes=True)" in found


def test_an_old_mapper_outside_the_added_lines_passes(tmp_path: Path):
    relative = written(tmp_path, "src/ofmhelpers/x.py", "x = 1\n\n" + MAPPER)

    assert check_slop.new_slop(tmp_path, diff_adding(relative, 1, 1)) == []


def test_three_fields_or_two_sources_are_no_mapper(tmp_path: Path):
    three = written(tmp_path, "src/ofmhelpers/three.py", THREE_FIELDS)
    mixed = written(tmp_path, "src/ofmhelpers/mixed.py", TWO_SOURCES)
    diff = diff_adding(three, 1, 2) + diff_adding(mixed, 1, 2)

    assert check_slop.new_slop(tmp_path, diff) == []


def test_files_outside_src_and_deleted_files_are_not_read(tmp_path: Path):
    test_file = written(tmp_path, "tests/test_x.py", MAPPER)
    diff = diff_adding(test_file, 1, 7) + diff_adding("src/ofmhelpers/gone.py", 1, 3)

    assert check_slop.new_slop(tmp_path, diff) == []


def test_a_file_that_does_not_parse_is_reported_not_skipped(tmp_path: Path):
    relative = written(tmp_path, "src/ofmhelpers/broken.py", "def broken(:\n")

    [found] = check_slop.new_slop(tmp_path, diff_adding(relative, 1, 1))

    assert found == "src/ofmhelpers/broken.py:1: does not parse, so it was not checked"


SPAN_THEN_MAPPER = """\
def perform(taken, span):
    span.set_attributes(dict(rq_job_id=taken.rq_job_id, func=taken.func))
    with logfire.span(
        "rq {func}",
        func=taken.func,
        rq_job_id=taken.rq_job_id,
        waited_s=taken.waited_s,
        waiting=taken.waiting,
    ):
        return Device(
            id=taken.id, name=taken.name, model=taken.model, serial=taken.serial
        )
"""


def test_span_attributes_are_a_chosen_telemetry_schema_not_an_object_copy(
    tmp_path: Path,
):
    relative = written(tmp_path, "src/ofmhelpers/x.py", SPAN_THEN_MAPPER)

    [found] = check_slop.new_slop(tmp_path, diff_adding(relative, 1, 11))

    assert found.startswith("src/ofmhelpers/x.py:10: hand-mapped-object:")
