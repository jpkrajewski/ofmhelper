# Copyright (C) 2026 jpkrajewski

lazy from collections.abc import Sequence

from ofmhelpers.config import settings
from ofmhelpers.db.jobs.store import ParamHistory

CLONE_TASKS = frozenset({"clone", "clone_links", "clone_long"})


def default_provider(offered: Sequence[str]) -> str:
    wanted = settings.aigen.default_provider
    return wanted if wanted in offered else offered[0]


def start_provider(actor: str, tasks: frozenset[str], offered: list[str]) -> str:
    if used := ParamHistory(tasks=tasks, actor=actor, field="provider").last(offered):
        return used
    return default_provider(offered)
