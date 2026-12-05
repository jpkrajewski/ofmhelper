# Copyright (C) 2026 jpkrajewski

from functools import lru_cache

from pydantic import BaseModel, ConfigDict


class FanvueConstants(BaseModel):
    model_config = ConfigDict(frozen=True)

    api_host: str = "api.fanvue.com"
    auth_host: str = "auth.fanvue.com"
    other_creator: str = "creator-other-uuid"
    prefix: str = "/v1/"
    chat_path_length: int = 3
    messages_path_length: int = 5
    expires_in_s: int = 3600
    start_s: int = 1_790_000_000
    mass_types: frozenset[str] = frozenset({"BROADCAST", "GHOST_PROMOTION"})
    not_a_chat_message: frozenset[str] = frozenset({"MARKETING_KYC"})
    probe: str = "fanvue.webhook.verification"
    signature: str = "x-fanvue-signature"
    message_received: str = "creator.message.received"
    message_sent: str = "creator.message.sent"
    message_deleted: str = "creator.message.deleted"
    mass_sent: str = "creator.message.mass_sent"
    reaction: str = "creator.message.reaction"
    subscribed: str = "creator.subscription.activated"
    payment: str = "creator.payment.succeeded"
    renewal: str = "subscription_renewal"
    from_creator: str = "creator"


@lru_cache(maxsize=1)
def fanvue_constants() -> FanvueConstants:
    return FanvueConstants()
