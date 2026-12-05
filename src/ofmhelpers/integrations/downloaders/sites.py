# Copyright (C) 2026 jpkrajewski


from ofmhelpers.integrations.downloaders.constants import downloaders_constants


def images_first(url: str) -> bool:
    return downloaders_constants().images_first.search(url) is not None


def saver_supported(url: str) -> bool:
    return downloaders_constants().saver_post.search(url) is not None
