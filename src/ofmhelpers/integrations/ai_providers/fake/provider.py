# Copyright (C) 2026 jpkrajewski

import hashlib
import secrets
import subprocess
import time
import uuid
from pathlib import Path
from typing import override

from PIL import Image, ImageDraw

from ofmhelpers.config import settings
from ofmhelpers.db.documents.jobs import TaskStatus
from ofmhelpers.integrations.ai_providers.base import Provider, TaskState
from ofmhelpers.integrations.ai_providers.constants import ProviderType
from ofmhelpers.integrations.ai_providers.errors import (
    ProviderGenerationError,
    ProviderInputError,
    ProviderUnavailableError,
)
from ofmhelpers.integrations.ai_providers.fake.constants import (
    ChaosFailure,
    fake_constants,
)
from ofmhelpers.integrations.ai_providers.schema import OutputKind
lazy from ofmhelpers.integrations.ai_providers.spec import ModelSpec, Payload


def _workdir() -> Path:
    path = Path(settings.aigen.out_dir) / "fake"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _frame(prompt: str) -> Image.Image:
    img = Image.new("RGB", (768, 768), color=(35, 25, 65))
    draw = ImageDraw.Draw(img)
    draw.text((24, 24), "FAKE AI MODEL", fill=(255, 255, 255))
    draw.text(
        (24, 60),
        "(this is a placeholder, not a real generation)",
        fill=(190, 190, 220),
    )
    draw.multiline_text((24, 110), prompt[:500], fill=(255, 255, 255))
    return img


def _video(frame: Path, out: Path) -> None:
    _ffmpeg([
        "ffmpeg", "-y", "-loop", "1", "-i", str(frame), "-t", "1",
        "-vf", "scale=640:480", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out),
    ])  # fmt: skip


def _tinted(source: Path, seconds: float, mix: str, out: Path) -> None:
    _ffmpeg([
        "ffmpeg", "-y", "-i", str(source), "-t", f"{seconds:.3f}",
        "-map", "0:v:0", "-map", "0:a?", "-vf", f"colorchannelmixer={mix}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out),
    ])  # fmt: skip


def _reference_video(payload: Payload) -> Path | None:
    for url in payload.get("reference_video_urls") or []:  # type: ignore[union-attr]
        found = Path(str(url).removeprefix(fake_constants().scheme))
        if str(url).startswith(fake_constants().scheme) and found.is_file():
            return found
    return None


def _tries(kind: str, name: str) -> int:
    digest = hashlib.sha256(name.encode()).hexdigest()[:16]
    counter = _workdir() / f"{kind}_{digest}.tries"
    tries = int(counter.read_text()) + 1 if counter.is_file() else 1
    counter.write_text(str(tries))
    return tries


def _ffmpeg(command: list[str]) -> None:
    try:
        subprocess.run(command, capture_output=True, check=True)  # noqa: S603
    except FileNotFoundError as exc:
        msg = "Fake AI: ffmpeg isn't installed/on PATH, can't fake a video"
        raise ProviderInputError(msg) from exc
    except subprocess.CalledProcessError as exc:
        tail = exc.stderr.decode(errors="replace")[-500:]
        msg = f"Fake AI: ffmpeg failed building the fake video: {tail}"
        raise ProviderGenerationError(msg) from exc


class FakeProvider(Provider):
    name = ProviderType.FAKE
    label = "Fake AI (testing)"
    needs_key = True
    testing = True

    @classmethod
    @override
    def default_key(cls) -> str | None:
        return None

    @override
    def upload(self, path: Path, max_bytes: int | None = None) -> str:
        return f"{fake_constants().scheme}{path}"

    @override
    def submit(self, spec: ModelSpec, payload: Payload, idempotency_key: str) -> str:
        del idempotency_key
        time.sleep(float(payload.get("delay") or 0))  # type: ignore[arg-type]
        if payload.get("outcome") == "error":
            raise ProviderGenerationError(
                str(payload.get("error_message") or "Fake AI: simulated failure"),
            )
        task_id = uuid.uuid4().hex[:12]
        frame = _frame(str(payload.get("prompt", "")))
        out = _workdir() / f"{task_id}.png"
        frame.save(out)
        if spec.kind == OutputKind.VIDEO:
            video = out.with_suffix(".mp4")
            reference = _reference_video(payload)
            try:
                if reference is None:
                    _video(out, video)
                else:
                    seconds = float(payload.get("duration") or 1)  # type: ignore[arg-type]
                    _tinted(reference, seconds, self.tint(reference), video)
            finally:
                out.unlink(missing_ok=True)
        return task_id

    def tint(self, reference: Path) -> str:
        del reference
        return "gg=1.5"

    @override
    def status(self, task_id: str) -> TaskState:
        for suffix in (".mp4", ".png"):
            made = _workdir() / f"{task_id}{suffix}"
            if made.is_file():
                return TaskState(
                    state=TaskStatus.DONE,
                    urls=[f"{fake_constants().scheme}{made.name}"],
                )
        return TaskState(state=TaskStatus.FAILED, error="Fake AI: result went missing")

    @override
    def download(self, url: str, dest: Path) -> Path:
        (_workdir() / url.removeprefix(fake_constants().scheme)).move(dest)
        return dest


class FakeRedFirstProvider(FakeProvider):
    name = ProviderType.FAKE_RED_FIRST
    label = "Fake AI: red first, then green"

    @classmethod
    @override
    def default_key(cls) -> str | None:
        return "fake-red-first"

    @override
    def tint(self, reference: Path) -> str:
        if _tries("red", str(reference)) == 1:
            return "rr=1.5:gg=0.6:bb=0.6"
        return "gg=1.5"


class FakeChaosProvider(FakeProvider):
    name = ProviderType.FAKE_CHAOS
    label = "Fake AI: every piece fails once"

    @classmethod
    @override
    def default_key(cls) -> str | None:
        return "fake-chaos"

    @override
    def tint(self, reference: Path) -> str:
        del reference
        return "rr=1:gg=1:bb=1"

    @override
    def submit(self, spec: ModelSpec, payload: Payload, idempotency_key: str) -> str:
        reference = _reference_video(payload)
        if reference is None or _tries("chaos", str(reference)) > 1:
            return super().submit(spec, payload, idempotency_key)
        failure = secrets.choice(list(ChaosFailure))
        if failure == ChaosFailure.TIMEOUT:
            msg = "Fake AI: the request timed out"
            raise ProviderUnavailableError(msg, maybe_made=False)
        task_id = super().submit(spec, payload, idempotency_key)
        (_workdir() / f"{task_id}.{failure.value}").touch()
        return task_id

    @override
    def status(self, task_id: str) -> TaskState:
        if (_workdir() / f"{task_id}.{ChaosFailure.MODERATION.value}").is_file():
            return TaskState(
                state=TaskStatus.FAILED,
                error="Fake AI: blocked by content moderation (DataInspectionFailed)",
            )
        return super().status(task_id)

    @override
    def download(self, url: str, dest: Path) -> Path:
        task_id = Path(url.removeprefix(fake_constants().scheme)).stem
        flaky = (_workdir() / f"{task_id}.{ChaosFailure.DOWNLOAD.value}").is_file()
        if flaky and _tries(ChaosFailure.DOWNLOAD.value, task_id) == 1:
            msg = "Fake AI: the download broke off"
            raise ProviderUnavailableError(msg)
        return super().download(url, dest)
