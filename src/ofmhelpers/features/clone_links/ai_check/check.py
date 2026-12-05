# Copyright (C) 2026 jpkrajewski

import logging
import math
import tempfile
import time
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.features.clone_links.ai_check.models import (
    CloneAiCheck,
    CloneAiVerdict,
    ErrorKind,
)
from ofmhelpers.features.clone_links.constants import clone_links_constants
from ofmhelpers.integrations.llm import (
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMInputError,
    LLMOutputError,
    LLMProvider,
    LLMQuotaError,
    LLMRefusedError,
    LLMUnavailableError,
    LLMUse,
    MediaKind,
    Prompt,
)
from ofmhelpers.integrations.llm.frames import contact_sheet, still_times, video_seconds
from ofmhelpers.integrations.llm.registry import LLMFactory
lazy from ofmhelpers.integrations.llm.base import Answered

logger = logging.getLogger(__name__)


class _NoAnswer(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    error: LLMError
    reason: str
    said: list[str]
    provider: str = ""
    model: str = ""


def still_count(seconds: float) -> int:
    clone_ai_check = settings.clone_ai_check
    return max(
        2,
        min(
            clone_ai_check.max_frames,
            math.floor(seconds / clone_ai_check.every_s) + 1,
        ),
    )


def prompt_text(
    video: Path,
    seconds: float,
    stills: int,
    *,
    mirrored: bool = False,
) -> str:
    return (
        f"Contact sheet of {video.name} ({seconds:.1f} s, {stills} stills)."
        + (clone_links_constants().mirrored if mirrored else "")
        + " Is it too glitchy to post?"
    )


def unanswered(
    video: Path,
    error: str,
    kind: ErrorKind = ErrorKind.FAILED,
    *,
    detail: str | None = None,
) -> CloneAiCheck:
    clone_ai_check = settings.clone_ai_check
    return CloneAiCheck(
        video=str(video),
        frame_px=clone_ai_check.frame_px,
        prompt_system=clone_links_constants().rules,
        prompt_text="",
        error=error,
        error_kind=kind,
        error_detail=detail,
    )


def check_clone(video: Path, *, mirrored: bool = False) -> CloneAiCheck:
    clone_ai_check = settings.clone_ai_check
    constants = clone_links_constants()
    started = time.monotonic()
    deadline = started + clone_ai_check.deadline_s
    found = CloneAiCheck(
        video=str(video),
        frame_px=clone_ai_check.frame_px,
        prompt_system=constants.rules,
        prompt_text="",
    )
    try:
        seconds = video_seconds(video, clone_ai_check.ffmpeg_timeout_s)
    except constants.read_errors as exc:
        logger.warning("AI check: cannot read %s", video, exc_info=True)
        return _failed(found, constants.unreadable, ErrorKind.FAILED, str(exc))
    count = still_count(seconds)
    text = prompt_text(video, seconds, count, mirrored=mirrored)
    found.video_seconds = seconds
    found.prompt_text = text
    sheet_errors: tuple[type[BaseException], ...] = (
        *constants.read_errors,
        LLMInputError,
    )
    with tempfile.TemporaryDirectory(prefix="clone_ai_check-") as work:
        try:
            sheet = sheet_at(video, Path(work) / "sheet.jpg", count)
            prompt = Prompt.of([text, sheet], system=constants.rules)
        except sheet_errors as exc:
            logger.warning("AI check: no contact sheet of %s", video, exc_info=True)
            return _failed(found, constants.no_sheet, ErrorKind.FAILED, str(exc))
        found.stills_at = still_times(seconds, count)
        found.sheet_s = round(time.monotonic() - started, 3)
        asked_at = time.monotonic()
        asked = _ask(prompt, deadline)
    llm_s = round(time.monotonic() - asked_at, 3)
    if isinstance(asked, _NoAnswer):
        return _unanswered_check(found, asked, llm_s)
    verdict = asked.answer
    found.verdict = verdict.verdict(clone_ai_check.glitchy_percent)
    found.glitch_percent = verdict.glitch_percent
    found.glitches = verdict.glitches
    found.reasoning = verdict.reasoning
    found.provider = asked.provider
    found.model = asked.model
    found.raw_answer = asked.text
    found.attempts = asked.attempts
    found.llm_s = asked.seconds
    found.input_tokens = asked.input_tokens
    found.thinking_tokens = asked.thinking_tokens
    found.output_tokens = asked.output_tokens
    return found


class _Hop(StrEnum):
    NEXT_KEY = "next_key"
    NEXT_MODEL = "next_model"


type _Asked = Answered[CloneAiVerdict] | _NoAnswer


class _VideoChain:
    def __init__(self, prompt: Prompt, deadline: float) -> None:
        self.prompt = prompt
        self.deadline = deadline
        self.constants = clone_links_constants()
        self.said: list[str] = []
        self.provider = ""
        self.model = ""
        self.unavailable = False

    def _none_answered(self, error: LLMError, reason: str) -> _NoAnswer:
        return _NoAnswer(
            error=error,
            reason=reason,
            said=self.said,
            provider=self.provider,
            model=self.model,
        )

    def _late(self) -> _NoAnswer | None:
        if time.monotonic() < self.deadline:
            return None
        too_long = self.constants.too_long
        return self._none_answered(LLMUnavailableError(too_long), too_long)

    def ask(self) -> _Asked:
        for name in settings.llm.video_chain:
            late = self._late()
            if late is not None:
                return late
            asked = self._model(name)
            if asked is not None:
                return asked
        return self._nobody_answered()

    def _nobody_answered(self) -> _NoAnswer:
        late = self._late()
        if late is not None:
            return late
        constants = self.constants
        if not self.provider:
            return self._none_answered(
                LLMConfigError(constants.no_model),
                constants.no_model,
            )
        if self.unavailable:
            return self._none_answered(
                LLMUnavailableError(constants.no_answer),
                constants.no_answer,
            )
        return self._none_answered(
            LLMConfigError(constants.no_answer),
            constants.no_answer,
        )

    def _reader(self, name: str, kind: str) -> type[LLMProvider] | None:
        try:
            reader = LLMFactory().llm_class(kind.strip().lower())
        except LLMConfigError as exc:
            self.said.append(_said(name, exc))
            logger.exception("AI check: %s not set up", name)
            return None
        if MediaKind.VIDEO not in reader.media:
            self.said.append(f"{name}: reads no video, skipped")
            logger.warning("AI check: %s reads no video, skipped", name)
            return None
        return reader

    def _model(self, name: str) -> _Asked | None:
        kind, _, named = name.partition(":")
        reader = self._reader(name, kind)
        if reader is None:
            return None
        self.provider = reader.label
        self.model = named.strip() or reader.default_model()
        keys: list[str | None] = [*reader.default_keys()] or [None]
        for number, key in enumerate(keys, start=1):
            late = self._late()
            if late is not None:
                return late
            entry = f"{name} (key {number} of {len(keys)})" if len(keys) > 1 else name
            asked = self._with_key(name, entry, key, last=number == len(keys))
            if asked is _Hop.NEXT_MODEL:
                return None
            if asked is _Hop.NEXT_KEY:
                continue
            return asked
        return None

    def _with_key(
        self,
        name: str,
        entry: str,
        key: str | None,
        *,
        last: bool,
    ) -> _Asked | _Hop:
        try:
            return (
                LLMFactory()
                .create(LLMUse.VIDEO, provider=name, api_key=key)
                .answered(self.prompt, CloneAiVerdict, deadline=self.deadline)
            )
        except LLMError as exc:  # silent: _after logs it per kind of failure
            self.said.append(_said(entry, exc))
            return self._after(entry, exc, last=last)

    def _after(self, entry: str, exc: LLMError, *, last: bool) -> _NoAnswer | _Hop:
        match exc:
            case LLMQuotaError():
                self.unavailable = True
                logger.warning(
                    "AI check: %s out of quota (%s)",
                    entry,
                    exc,
                    exc_info=exc,
                )
                return _Hop.NEXT_KEY
            case LLMUnavailableError():
                self.unavailable = True
                logger.warning(
                    "AI check: %s unavailable (%s)",
                    entry,
                    exc,
                    exc_info=exc,
                )
                return _Hop.NEXT_MODEL
            case LLMAuthError() if last:
                logger.warning("AI check: %s rejected", entry, exc_info=exc)
                return self._none_answered(exc, _reason(exc))
            case LLMAuthError():
                logger.warning("AI check: %s rejected", entry, exc_info=exc)
                return _Hop.NEXT_KEY
            case LLMConfigError():
                logger.error("AI check: %s not set up", entry, exc_info=exc)
                return _Hop.NEXT_MODEL
            case _:
                logger.warning("AI check: %s failed", entry, exc_info=exc)
                return self._none_answered(exc, _reason(exc))


def _ask(prompt: Prompt, deadline: float) -> _Asked:
    return _VideoChain(prompt, deadline).ask()


def _said(name: str, exc: LLMError) -> str:
    return f"{name}: {_reason(exc)}: {exc}" + (f"\n{exc.detail}" if exc.detail else "")


def _kind(exc: LLMError) -> ErrorKind:
    if isinstance(exc, LLMUnavailableError):
        return ErrorKind.QUOTA
    if isinstance(exc, LLMConfigError | LLMAuthError):
        return ErrorKind.SETUP
    return ErrorKind.FAILED


def _reason(exc: LLMError) -> str:
    constants = clone_links_constants()
    match exc:
        case LLMOutputError():
            return constants.broken_answer
        case LLMRefusedError():
            return constants.refused
        case LLMAuthError():
            return constants.key_rejected
        case LLMInputError():
            return constants.cannot_take_video
        case _:
            return constants.check_failed


def _unanswered_check(
    found: CloneAiCheck,
    asked: _NoAnswer,
    llm_s: float,
) -> CloneAiCheck:
    kind = _kind(asked.error)
    detail = "\n".join(asked.said) or str(asked.error)
    log = logger.error if kind in (ErrorKind.QUOTA, ErrorKind.SETUP) else logger.warning
    log(
        "AI check of %s: no verdict (%s, %s): %s",
        found.video,
        kind,
        asked.error,
        detail,
    )
    found.provider = asked.provider
    found.model = asked.model
    found.llm_s = llm_s
    return _failed(
        found,
        asked.reason,
        kind,
        detail,
    )


def _failed(
    found: CloneAiCheck,
    error: str,
    kind: ErrorKind,
    detail: str,
) -> CloneAiCheck:
    found.error = error
    found.error_kind = kind
    found.error_detail = detail
    return found


def sheet_at(video: Path, dest: Path, stills: int) -> Path:
    clone_ai_check = settings.clone_ai_check
    return contact_sheet(
        video,
        dest,
        stills,
        clone_ai_check.frame_px,
        clone_ai_check.ffmpeg_timeout_s,
    )
