# Copyright (C) 2026 jpkrajewski

import logging

from ofmhelpers.db.short_links import store
from ofmhelpers.features.links import keys
from ofmhelpers.features.refusals import NotFoundError, RefusedError
from ofmhelpers.integrations.short_links.errors import LinkError
lazy from ofmhelpers.db.short_links.models import LinkDestination, ShortLink

logger = logging.getLogger(__name__)


class LinkDestinations:
    def change(self, ask: LinkDestination, owner: int) -> None:
        link = self._own(ask.id, owner)
        if link.remote_id is None or link.busy:
            msg = f"{link.address} is still being made or deleted: try again soon"
            raise RefusedError(msg)
        provider = keys.client(owner, link.provider)
        if provider is None:
            msg = f"Add your {link.provider_label} API key on /account first"
            raise RefusedError(msg)
        destination = str(ask.destination)
        try:
            provider.set_destination(link.remote_id, destination)
        except LinkError as exc:
            logger.warning(
                "changing the target of %s failed: %s",
                link.address,
                exc,
                exc_info=True,
            )
            raise RefusedError(str(exc)) from exc
        try:
            store.set_destination(link.id, owner, destination)
        except Exception:
            logger.exception(
                "%s points at %s on its provider but the row was not saved",
                link.address,
                destination,
            )
            raise
        logger.info("target of %s changed to %s", link.address, destination)

    @staticmethod
    def _own(link_id: int, owner: int) -> ShortLink:
        found = store.get_links([link_id], owner)
        if not found:
            msg = "No such link"
            raise NotFoundError(msg)
        return found[0]
