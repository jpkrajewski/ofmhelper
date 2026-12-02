# Copyright (C) 2026 jpkrajewski

import logging
lazy from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

from ofmhelpers.config import settings
from ofmhelpers.features.trials import media
from ofmhelpers.features.trials.constants import blocked_words, trials_constants
from ofmhelpers.integrations.llm import LLMError, LLMUse, MediaKind, Prompt
from ofmhelpers.integrations.llm.registry import LLMFactory

logger = logging.getLogger(__name__)


def is_safe(caption: str) -> bool:
    return blocked_words().isdisjoint(
        trials_constants().word.findall(caption.casefold()),
    )


class ReelNotes(BaseModel):
    transcript: str = ""
    description: str = ""


class Captions(BaseModel):
    captions: list[str]

    @field_validator("captions")
    @classmethod
    def _clean(cls, found: list[str]) -> list[str]:
        cleaned = (" ".join(text.split()).strip('"').strip() for text in found)
        unique = {}
        for cleaned_item in cleaned:
            if cleaned_item and is_safe(cleaned_item):
                unique[cleaned_item.casefold()] = cleaned_item[
                    : trials_constants().caption_max
                ]
        if not unique:
            msg = "no caption"
            raise ValueError(msg)
        return list(unique.values())[: trials_constants().choices]


class _Step(BaseModel):
    model_config = ConfigDict(frozen=True)
    use: LLMUse
    entry: str


def _ask[A: BaseModel](prompt: Prompt, answer: type[A], chain: list[_Step]) -> A:
    errors: list[str] = []
    for step in chain:
        use, entry = step.use, step.entry
        try:
            llm = LLMFactory().create(use, provider=entry)
            if prompt.media and MediaKind.VIDEO not in llm.media:
                continue
            return llm.ask(prompt, answer)
        except LLMError as exc:
            errors.append(f"{entry}: {exc}")
            logger.warning("trials captions: %s failed: %s", entry, exc, exc_info=True)
    msg = "no model answered: " + "; ".join(errors)
    raise RuntimeError(msg)


def _video_chain() -> list[_Step]:
    __steps: list[_Step] = []
    for video_chain_item in settings.llm.video_chain:
        __steps.append(_Step(use=LLMUse.VIDEO, entry=video_chain_item))
    return __steps


def understand(video: Path) -> ReelNotes:
    prompt = Prompt.of(
        [trials_constants().notes, media.ai_proxy(video)],
        system=trials_constants().rules,
    )
    return _ask(prompt, ReelNotes, _video_chain())


def captions_for(notes: ReelNotes) -> list[str]:
    prompt = trials_constants().captions.format(
        description=notes.description or "(no description)",
        transcript=notes.transcript or "(nothing said)",
        choices=trials_constants().choices,
    )
    chain = [_Step(use=LLMUse.CHAT, entry=settings.llm.default_chat), *_video_chain()]
    return _ask(
        Prompt.of([prompt], system=trials_constants().rules),
        Captions,
        chain,
    ).captions
