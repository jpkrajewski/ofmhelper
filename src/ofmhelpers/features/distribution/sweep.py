# Copyright (C) 2026 jpkrajewski

import logging
import secrets
import time

from pydantic import BaseModel, ConfigDict

from ofmhelpers.cache.queue import active_job_ids
from ofmhelpers.config import settings
from ofmhelpers.db.distribution import store
from ofmhelpers.features.distribution.constants import distribution_constants
from ofmhelpers.features.distribution.links import model_link
from ofmhelpers.features.distribution.presets import preset_of, presets_of
from ofmhelpers.features.distribution.publish import TASK, publish_post
from ofmhelpers.features.distribution.sources import Sources
from ofmhelpers.features.jobs.runner import start_job
from ofmhelpers.features.refusals import RefusedError
from ofmhelpers.features.storage.client import storage_of
lazy from ofmhelpers.db.distribution.schema import Channel
lazy from ofmhelpers.db.documents.distribution import ModelPreset
lazy from ofmhelpers.features.storage.service import StorageService

logger = logging.getLogger(__name__)


def slot_s() -> float:
    return distribution_constants().day_s / settings.distribution.pins_per_day


def run_round() -> None:
    distribution = settings.distribution
    alive = active_job_ids()
    if alive is not None:
        cut = store.repository().cut_off(
            distribution.job_timeout_s + 60,
            distribution_constants().cut_off,
            alive,
        )
        if cut:
            logger.warning("distribution: %s pin(s) cut off by a restart, retried", cut)
    channels = sorted(store.repository().running(), key=lambda c: c.user_id)
    if settings.gdrive.sweeping(production=settings.infra.production):
        by_user: dict[int, list[Channel]] = {}
        for channel in channels:
            by_user.setdefault(channel.user_id, []).append(channel)
        for user_id, mine in by_user.items():
            storage = storage_of(user_id, interactive=False)
            _fill(_sources(user_id, storage), mine)
    if not distribution.scheduled(production=settings.infra.production):
        return
    started = limited = 0
    for channel in channels:
        try:
            state = _schedule(channel)
        except Exception:
            logger.exception("distribution: scheduling @%s", channel.account_name)
            continue
        started += state == "started"
        limited += state == "limited"
    logger.info(
        "distribution round: %s account(s), %s pin(s) started, %s rate limited",
        len(channels),
        started,
        limited,
    )


def _schedule(channel: Channel) -> str:
    now = time.time()
    fresh = store.repository().channel(channel.id)
    if fresh is None or fresh.error or fresh.paused:
        return ""
    if fresh.resume_at is not None and fresh.resume_at > now:
        return "limited"
    if not _due(fresh, now):
        return ""
    store.repository().set_next(fresh.id, _after(now))
    return "started" if start_next(fresh) is not None else ""


def _sources(user_id: int, storage: StorageService) -> Sources:
    uploads = storage.uploads
    return Sources(user_id=user_id, folders=uploads.folders, review=uploads.review)


def fill_many(storage: StorageService, channels: list[Channel]) -> int:
    return _fill(_sources(storage.uploads.review.owner_id, storage), channels)


def _fill(sources: Sources, channels: list[Channel]) -> int:
    try:
        cards = sources.cards()
        files = []
        for preset in presets_of(sources.user_id):
            files.extend(sources.of_model(preset, cards))
    except Exception:
        logger.exception("distribution: content of user %s", sources.user_id)
        return 0
    added = 0
    for channel in channels:
        try:
            new = store.repository().add_posts(channel.id, files)
        except Exception:
            logger.exception("distribution: queueing for @%s", channel.account_name)
            continue
        if new:
            logger.info(
                "distribution: @%s queued %s new file(s)",
                channel.account_name,
                new,
            )
        added += new
    return added


def _due(channel: Channel, now: float) -> bool:
    repo = store.repository()
    if channel.next_at is None:
        first = now + secrets.SystemRandom().uniform(0, slot_s())
        repo.set_next(channel.id, first)
        logger.info(
            "distribution: @%s first pin in %.0f min",
            channel.account_name,
            (first - now) / 60,
        )
        return False
    return now >= channel.next_at and not repo.publishing(channel.id)


def _after(now: float) -> float:
    jitter = settings.distribution.jitter
    return now + slot_s() * secrets.SystemRandom().uniform(1 - jitter, 1 + jitter)


class _Pin(BaseModel):
    model_config = ConfigDict(frozen=True)
    title: str
    caption: str
    link: str


def _what(model: ModelPreset, link: str) -> _Pin:
    draw = secrets.SystemRandom()
    if model.instagram and draw.random() < settings.distribution.handle_share:
        prefix = draw.choice(distribution_constants().handle_prefixes)
        title = f"{prefix} {draw.choice(model.instagram)}"
        return _Pin(title=title, caption="", link="")
    return _Pin(
        title=model.title,
        caption=draw.choice(model.descriptions),
        link=link,
    )


def start_next(channel: Channel) -> str | None:
    repo = store.repository()
    post = repo.next_post(channel, settings.distribution.max_attempts)
    if post is None:
        logger.info("distribution: @%s has nothing left to pin", channel.account_name)
        return None
    model = preset_of(channel.user_id, post.preset)
    if model is None:
        logger.error(
            "distribution: %s's model %r has no preset: not pinned",
            post.name,
            post.preset,
        )
        return None
    try:
        link = model_link(channel.user_id, model)
    except RefusedError:
        logger.exception("distribution: %s has no link; pinning it without", model.key)
        link = ""
    pin = _what(model, link)
    if not repo.claim(post.id, pin.title, pin.caption, pin.link):
        return None
    try:
        job_id = start_job(
            TASK,
            {"batch": str(channel.id), "post_id": post.id, "file": post.name},
            publish_post,
            {"post_id": post.id},
            actor=str(channel.user_id),
            job_timeout=settings.distribution.job_timeout_s,
        )
    except Exception as exc:
        repo.failed(post.id, f"Could not be queued: {exc}")
        raise
    repo.set_job(post.id, job_id)
    logger.info(
        "distribution: @%s pinning %s %s of %s as %r (job %s)",
        channel.account_name,
        post.kind,
        post.name,
        model.key,
        pin.title,
        job_id,
    )
    return job_id
