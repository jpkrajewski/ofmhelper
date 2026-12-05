# Copyright (C) 2026 jpkrajewski

from guards.event import LIVE_WRITER_PREFIX, Guard, HookEvent, Markers, Verdict, context

NAME = "subagent_brief"
READ_ONLY_AGENTS = frozenset({"web-fetch", "Explore"})
BRIEF = (
    "Owner's contract for every subagent: (1) a question "
    "only the owner can answer (a destructive, "
    "paid or production choice, or one the brief leaves "
    "open): stop and return it in your report, "
    "never guess. (2) The main session runs the review "
    "and the worker restart after all agents "
    "finish: when a Stop hook asks you for either, say "
    "so in your report and stop. (3) A result is "
    "proven through the app's own page and queue on "
    "dev, not a scratch script. (4) Do only what the "
    "brief asks: no extra variants, files or features. "
    "(5) Before your first edit, load the skills of every path you "
    "will touch (CLAUDE.md STANDARDS table) in one go."
)


def check(event: HookEvent) -> Verdict | None:
    live_marker = f"{LIVE_WRITER_PREFIX}{event.agent_id}"
    if event.hook_event_name == "SubagentStop":
        Markers.main(event).clear(live_marker)
        return None
    if event.agent_type in READ_ONLY_AGENTS:
        return None
    if event.agent_id:
        Markers.main(event).set(live_marker)
    return context(NAME, BRIEF)


GUARD = Guard(
    name=NAME,
    events=frozenset({"SubagentStart", "SubagentStop"}),
    check=check,
)
