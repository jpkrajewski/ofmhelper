# Copyright (C) 2026 jpkrajewski

lazy from collections.abc import Iterator

lazy from pydantic import JsonValue


def strings_in(value: JsonValue) -> Iterator[str]:
    match value:
        case str():
            yield value
        case list():
            for item in value:
                yield from strings_in(item)
        case dict():
            for item in value.values():
                yield from strings_in(item)
        case _:
            return
