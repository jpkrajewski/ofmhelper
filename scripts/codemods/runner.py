# Copyright (C) 2026 jpkrajewski

import sys
from abc import ABC, abstractmethod
from pathlib import Path

import libcst as cst


class Codemod(ABC):
    path = ""
    text_suffixes: tuple[str, ...] = ()

    @abstractmethod
    def prepare(self, roots: list[Path], excluded: tuple[str, ...]) -> None: ...

    @abstractmethod
    def transform(self, module: cst.Module) -> cst.Module: ...

    def transform_text(self, text: str) -> str:
        return text

    def finish(self) -> None:
        return None

    def skipped(self) -> list[str]:
        return []


class Run:
    def __init__(self, roots: list[Path], excluded: tuple[str, ...]) -> None:
        self._roots = roots
        self._excluded = excluded

    def files(self, suffix: str = ".py") -> list[Path]:
        found: list[Path] = []
        for root in self._roots:
            for path in sorted(root.rglob(f"*{suffix}")):
                if not any(part in self._excluded for part in path.parts):
                    found.append(path)
        return found

    def apply(self, codemod: Codemod) -> tuple[int, list[str]]:
        changed = 0
        unreadable: list[str] = []
        for path in self.files():
            source = path.read_bytes().decode("utf-8")
            try:
                module = cst.parse_module(source)
            except cst.ParserSyntaxError:
                unreadable.append(str(path))
                continue
            codemod.path = str(path)
            rewritten = codemod.transform(module).code
            if rewritten != source:
                path.write_bytes(rewritten.encode("utf-8"))
                sys.stdout.write(f"changed {path}\n")
                changed += 1
        for suffix in codemod.text_suffixes:
            for path in self.files(suffix):
                text = path.read_bytes().decode("utf-8")
                rewritten = codemod.transform_text(text)
                if rewritten != text:
                    path.write_bytes(rewritten.encode("utf-8"))
                    changed += 1
        return changed, unreadable


def main(codemod: Codemod, arguments: list[str]) -> None:
    excluded = tuple(
        argument[2:] for argument in arguments if argument.startswith("-x")
    )
    roots: list[Path] = []
    for argument in arguments:
        if not argument.startswith("-x"):
            roots.append(Path(argument))
    codemod.prepare(roots, excluded)
    changed, unreadable = Run(roots, excluded).apply(codemod)
    codemod.finish()
    sys.stdout.write(f"changed files: {changed}\n")
    sys.stdout.write(f"unparseable files: {len(unreadable)}\n")
    for path in unreadable:
        sys.stdout.write(f"  unparseable {path}\n")
    for line in codemod.skipped():
        sys.stdout.write(f"  left {line}\n")
