# Copyright (C) 2026 jpkrajewski

import re

from guards.event import Guard, HookEvent, Verdict, deny

NAME = "docs_by_main"
DOC_PATH = re.compile(r"(^|/)CLAUDE\.md$|^\.claude/(rules|skills)/")
REFUSED = "the main session writes docs after review; report the doc change instead"


def check(event: HookEvent) -> Verdict | None:
    if not event.agent_id or not DOC_PATH.search(event.relative):
        return None
    return deny(NAME, REFUSED)


GUARD = Guard(
    name=NAME,
    events=frozenset({"PreToolUse"}),
    tools=frozenset({"Edit", "Write", "MultiEdit"}),
    check=check,
)
