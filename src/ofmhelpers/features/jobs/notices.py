# Copyright (C) 2026 jpkrajewski

import logging
import time

from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import get_job
from ofmhelpers.db.users import store as users
from ofmhelpers.features.events import Event, emit
from ofmhelpers.features.jobs.constants import jobs_constants
from ofmhelpers.features.jobs.schema import error_line
from ofmhelpers.integrations.ai_providers.errors import ProviderNoCreditsError
from ofmhelpers.integrations.apify import ApifyCreditError

logger = logging.getLogger(__name__)


def money_provider(exc: BaseException) -> str | None:
    seen: set[BaseException] = set()
    current: BaseException | None = exc
    while current is not None and current not in seen:
        if isinstance(current, (ProviderNoCreditsError, ApifyCreditError)):
            return current.provider
        seen.add(current)
        current = current.__cause__
    return None


def _who(job_id: str) -> str:
    job = get_job(job_id)
    if job is None:
        return f"job {job_id[:8]}"
    user = users.get_user(job.user_id) if job.user_id else None
    who = user.label if user is not None else "someone"
    return f"{who} · {job.task}"


def _key_owner(job_id: str) -> int | None:
    job = get_job(job_id)
    user = users.get_user(job.user_id) if job and job.user_id else None
    if user is None:
        return None
    return user.owner_id if user.role.has_employer else user.id


def out_of_money(job_id: str, provider: str, error: str) -> None:
    try:
        every = settings.web.no_credits_notice_every_s
        owner = _key_owner(job_id)
        window = int(time.time() // every)
        emit(
            Event(
                name="provider.no_credits",
                title=f"{provider}: no credits",
                text=f"{_who(job_id)}: {error_line(error)}",
                url=jobs_constants().page,
                key=f"provider.no_credits:{provider}:{owner}:{window}",
                owner_id=owner,
            ),
        )
    except Exception:
        logger.warning("no-credits notice of job %s not made", job_id, exc_info=True)
