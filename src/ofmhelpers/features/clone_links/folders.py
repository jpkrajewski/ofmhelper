# Copyright (C) 2026 jpkrajewski

from ofmhelpers.config import settings
from ofmhelpers.features.clone_links.ai_check.models import Verdict
lazy from ofmhelpers.features.clone_links.ai_check import CloneAiCheck


def folder_for(check: CloneAiCheck) -> str:
    clone_links = settings.clone_links
    return (
        clone_links.good_folder
        if check.verdict is Verdict.GOOD
        else clone_links.trial_folder
    )
