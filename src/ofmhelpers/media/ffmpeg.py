# Copyright (C) 2026 jpkrajewski

import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
lazy from collections.abc import Generator


def binary(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        msg = f"{name} not available"
        raise FileNotFoundError(msg)
    return path


def run(args: list[str], timeout_s: int) -> str:
    return _completed(args, timeout_s).stdout.decode(errors="replace")


def run_bytes(args: list[str], timeout_s: int) -> bytes:
    return _completed(args, timeout_s).stdout


def run_log(args: list[str], timeout_s: int) -> str:
    return _completed(args, timeout_s).stderr.decode(errors="replace")


def _completed(args: list[str], timeout_s: int) -> subprocess.CompletedProcess[bytes]:
    with _failures(args, timeout_s):
        return subprocess.run(args, check=True, capture_output=True, timeout=timeout_s)


@contextmanager
def _failures(args: list[str], timeout_s: int) -> Generator[None]:
    name = Path(args[0]).name
    try:
        yield
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr or ""
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
        tail = " / ".join(stderr.strip().splitlines()[-3:])
        msg = f"{name} failed: {tail or exc.returncode}"
        raise RuntimeError(msg) from exc
    except subprocess.TimeoutExpired as exc:
        msg = f"{name} timed out after {timeout_s} s"
        raise RuntimeError(msg) from exc
