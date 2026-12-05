# Copyright (C) 2026 jpkrajewski

from ofmhelpers.db.clone_ai_checks import store as clone_ai_checks
from ofmhelpers.db.documents.clone_ai_checks import GlitchSeverity
from ofmhelpers.features.clone_links.ai_check import (
    CloneAiCheck,
    Glitch,
    Verdict,
    unanswered,
)


def test_a_glitchy_check_keeps_every_field_it_was_saved_with(tmp_path):
    check = CloneAiCheck(
        video=str(tmp_path / "reel.mp4"),
        video_seconds=12.5,
        stills_at=[0.5, 6.0, 11.5],
        frame_px=480,
        verdict=Verdict.GLITCHY,
        glitch_percent=40,
        glitches=[
            Glitch(at_s=6.0, what="no belly button", severity=GlitchSeverity.BLOCKING),
        ],
        reasoning="the belly is smooth",
        provider="Gemini",
        model="gemini-3.8-flash",
        prompt_system="rules",
        prompt_text="text",
        raw_answer="{}",
        attempts=2,
        sheet_s=1.5,
        llm_s=4.25,
    )

    saved = clone_ai_checks.save(check, file_index=3)
    found = clone_ai_checks.get(saved.id)

    assert found is not None
    stored_only = {"id", "user_id", "job_id", "file_index", "created_at"}
    assert found.model_dump(exclude=stored_only) == check.model_dump()
    assert (found.user_id, found.job_id, found.file_index) == (None, None, 3)


def test_a_failed_check_keeps_its_kind_and_raw_detail(tmp_path):
    check = unanswered(
        tmp_path / "reel.mp4",
        "No AI model answered",
        "quota",
        detail="gemini: LLMUnavailableError: 429 RESOURCE_EXHAUSTED",
    ).model_copy()
    check.provider = "Gemini"
    check.model = "gemini-3.8-flash"

    saved = clone_ai_checks.save(check)
    found = clone_ai_checks.get(saved.id)

    assert found is not None
    assert found.verdict is None
    assert found.error == "No AI model answered"
    assert found.error_kind == "quota"
    assert found.error_detail == "gemini: LLMUnavailableError: 429 RESOURCE_EXHAUSTED"
    assert (found.provider, found.model) == ("Gemini", "gemini-3.8-flash")


def test_an_answered_check_keeps_the_tokens_it_used(tmp_path):
    check = CloneAiCheck(
        video=str(tmp_path / "reel.mp4"),
        frame_px=360,
        prompt_system="rules",
        prompt_text="text",
        verdict=Verdict.GOOD,
        glitch_percent=3,
        input_tokens=1200,
        thinking_tokens=300,
        output_tokens=80,
    )

    found = clone_ai_checks.get(clone_ai_checks.save(check).id)

    assert found is not None
    assert found.verdict is Verdict.GOOD
    assert found.error_kind is None
    assert found.error_detail is None
    assert (found.input_tokens, found.thinking_tokens, found.output_tokens) == (
        1200,
        300,
        80,
    )
