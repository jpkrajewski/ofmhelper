# Copyright (C) 2026 jpkrajewski

import re
import sys
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class Found(BaseModel):
    model_config = ConfigDict(frozen=True)

    path: str
    line: int
    name: str

    def message(self) -> str:
        return (
            f"{self.path}:{self.line}: {self.name} is a new uppercase module constant:"
            " put it in the module's constants.py as a frozen model field or an Enum"
            " member, and use http.HTTPStatus for status codes (code-rules)"
        )


@lru_cache(maxsize=1)
def _constant() -> re.Pattern[str]:
    return re.compile(r"^(_?[A-Z][A-Z0-9_]+)\s*(?::[^=]*)?=(?!=)")


@lru_cache(maxsize=1)
def _hunk() -> re.Pattern[str]:
    return re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")


def new_constants(diff: str) -> list[Found]:
    found: list[Found] = []
    path = ""
    line = 0
    for text in diff.splitlines():
        if text.startswith("+++ "):
            path = text.removeprefix("+++ ").removeprefix("b/")
            continue
        hunk = _hunk().match(text)
        if hunk:
            line = int(hunk[1])
            continue
        if not text.startswith("+"):
            continue
        constant = _constant().match(text[1:])
        if path.startswith("src/") and path.endswith(".py") and constant:
            found.append(Found(path=path, line=line, name=constant[1]))
        line += 1
    return found


def main() -> int:
    found = new_constants(sys.stdin.read())
    for item in found:
        print(item.message())
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
