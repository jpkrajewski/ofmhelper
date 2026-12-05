# Copyright (C) 2026 jpkrajewski

from pydantic import BaseModel, ConfigDict

from ofmhelpers.db.jobs.schema import Created, GalleryFilter, PageFilter
from ofmhelpers.db.jobs.store import count_hidden_jobs, gallery_page
lazy from ofmhelpers.db.jobs.schema import GalleryJobs


class GalleryAsk(BaseModel):
    model_config = ConfigDict(frozen=True)
    tasks: frozenset[str]
    offset: int
    limit: int
    readers: frozenset[str]
    hidden: bool | None
    reader: int
    by_use: bool = False
    created: Created | None = None
    not_uploaded: bool = False


def gallery_jobs(ask: GalleryAsk) -> GalleryJobs:
    return gallery_page(
        set(ask.tasks),
        ask.offset,
        ask.limit,
        ask.readers,
        GalleryFilter(
            filters=PageFilter(
                hidden=ask.hidden,
                by_use=ask.by_use,
                created=ask.created or Created(),
                not_uploaded=ask.not_uploaded,
            ),
            reader=ask.reader,
        ),
    )


def hidden_jobs(tasks: frozenset[str], readers: frozenset[str]) -> int:
    return count_hidden_jobs(set(tasks), readers)
