# Copyright (C) 2026 jpkrajewski

from enum import StrEnum
from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class CloneLongTask(StrEnum):
    RUN = "clone_long"


class CloneLongConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str = "Clone long"
    prefix: str = "/clone-long"
    files_prefix: str = "/clone-long/files"
    default_resolution: str = "720P"
    target_label: str = "Wan 3.0"

    duration_tolerance_s: float = 0.01
    sideways_degrees: int = 90
    encode: tuple[str, ...] = (
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
    )
    colour_gain: tuple[float, float] = (0.75, 1.33)
    chain_prompt: str = " Start video from @Image2"
    flagged_reason: str = "Flagged content"
    attempt_slots: int = 100
    chain_images: int = 2
    adaptive_ratio: str = "adaptive"
    last_frame_from_end_s: str = "-0.2"
    work_folder: str = ".clone-long"
    output_name: str = "clone_long_{job_id}.mp4"

    generating: str = "Generating piece {number} of {count}…"
    generating_next: str = "Generating the next piece… this takes a few minutes."
    paused: str = "{done} of {count} pieces · {seconds:.0f} s · ${paid:.2f} paid"
    stopped: str = "Piece {number} of {count} {how} · {done} kept · ${paid:.2f} paid"
    retrying_piece: str = "Piece {number} of {count}: {reason} · retrying automatically"
    retrying_join: str = "Joining the pieces: {reason} · retrying automatically"
    refused_word: str = "refused"
    failed_word: str = "failed"
    continue_label: str = "Continue · ${usd:.2f}"
    regenerate_label: str = "Regenerate · ${usd:.2f}"
    retry_label: str = "Retry · ${usd:.2f}"
    retry_free_label: str = "Retry · free"
    retry_now_label: str = "Retry now · ${usd:.2f}"
    retry_now_free_label: str = "Retry now · free"
    retry_maybe_billed_label: str = "Retry · may bill again · ${usd:.2f}"
    maybe_made_code: str = "maybe_made"
    too_many_pieces: str = (
        "The video needs {count} pieces; at most {most} can be made: pick a shorter one"
    )
    provider_gone: str = (
        "This provider is not offered for long clones any more: "
        "Recreate with another one"
    )
    missing: str = "This long clone does not exist"
    pieces_cleared: str = "The pieces were cleared: start again"
    not_next_piece: str = "That piece is not the next one: reload the page"
    made_again: str = "That piece was already made again: reload the page"
    not_waiting: str = "This long clone is not waiting for you"
    still_finishing: str = "Still saving the last piece: try again in a moment"
    key_needed: str = "API key needed: open the card and Retry"
    maybe_made: str = (
        "{provider} did not answer: the piece may have been made; not sent again"
    )
    piece_stopped: str = "Piece {number} stopped: press Retry on its card"
    no_chain_frame: str = "Piece {number} has no video to start the next piece from"
    not_started: str = "Could not start: try again"
    notice_ready: str = "Clone long: piece {number} of {count} ready"
    notice_stopped: str = "Clone long: piece {number} of {count} {how}"
    notice_not_joined: str = "Clone long: {count} pieces made, the video {how}"
    notice_done: str = "Clone long ready"


@lru_cache(maxsize=1)
def clone_long_constants() -> CloneLongConstants:
    return CloneLongConstants()
