# Copyright (C) 2026 jpkrajewski

import hashlib
import hmac
import json
import logging
import time
lazy from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict

from ofmhelpers.config import settings
from ofmhelpers.db.chats.schema import ChatDelivery, ChatEvent, ChatRead, DeliveryKind
from ofmhelpers.integrations.fanvue.constants import fanvue_constants
from ofmhelpers.integrations.fanvue.models import (
    MassMessageEvent,
    MessageEvent,
    PaymentEvent,
    ReactionEvent,
    SubscriptionEvent,
    WebhookEnvelope,
)

logger = logging.getLogger(__name__)
EVENTS = [
    fanvue_constants().message_received,
    fanvue_constants().message_sent,
    fanvue_constants().message_deleted,
    fanvue_constants().mass_sent,
    fanvue_constants().reaction,
    fanvue_constants().subscribed,
    fanvue_constants().payment,
]


def channel_of(creator_uuid: str, fan_uuid: str) -> str:
    return f"{creator_uuid}:{fan_uuid}"


def is_probe(raw: bytes, headers: Mapping[str, str]) -> bool:
    if fanvue_constants().signature in headers:
        return False
    try:
        body = json.loads(raw)
    except ValueError:  # silent: not JSON: not a probe
        return False
    return isinstance(body, Mapping) and body.get("type") == fanvue_constants().probe


class _Signature(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: str
    macs: list[str]


def _signature_parts(header: str) -> _Signature:
    timestamp = ""
    macs: list[str] = []
    key = ""
    for field in header.split(","):
        name, separator, value = field.partition("=")
        if separator:
            key = name.strip()
        else:
            value = name
        if key == "t":
            timestamp = value.strip()
        elif key == "v0":
            macs.append(value.strip())
    return _Signature(timestamp=timestamp, macs=macs)


def _fresh(timestamp: str) -> bool:
    try:
        age_s = abs(time.time() - int(timestamp))
    except ValueError, OverflowError:  # silent: not a timestamp: not fresh
        return False
    return age_s <= settings.chatting.webhook_tolerance_s


def verified(secret: str, raw: bytes, headers: Mapping[str, str]) -> bool:
    signature = _signature_parts(headers.get(fanvue_constants().signature, ""))
    if not signature.macs or not _fresh(signature.timestamp):
        return False
    signed = f"{signature.timestamp}.".encode() + raw
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest().encode()
    return any(hmac.compare_digest(mac.encode(), expected) for mac in signature.macs)


def _message_read(event: MessageEvent, *, from_fan: bool) -> ChatRead:
    text = (event.text or "[attachment]").replace("\x00", "")
    at = event.created_at.timestamp() if event.created_at else time.time()
    return ChatRead(
        channel_id=channel_of(event.creator.uuid, event.fan.uuid),
        model_username="",
        fan_name=event.fan.display_name or event.fan.handle or event.fan.uuid,
        last_message_id=event.uuid,
        events=[ChatEvent(message_id=event.uuid, from_fan=from_fan, at=at, text=text)],
    )


def _reaction_replies(event: ReactionEvent) -> list[ChatDelivery]:
    if event.sender != fanvue_constants().from_creator:
        return []
    at = event.created_at.timestamp() if event.created_at else time.time()
    reply_id = f"{event.message_uuid}:reaction"
    read = ChatRead(
        channel_id=channel_of(event.creator.uuid, event.fan.uuid),
        model_username="",
        fan_name=event.fan.display_name or event.fan.handle or event.fan.uuid,
        last_message_id=reply_id,
        events=[ChatEvent(message_id=reply_id, from_fan=False, at=at, text="")],
    )
    return [
        ChatDelivery(kind=DeliveryKind.MESSAGE, model_id=event.creator.uuid, read=read),
    ]


def deliveries(raw: bytes) -> list[ChatDelivery]:  # noqa: PLR0911
    envelope = WebhookEnvelope.model_validate_json(raw)
    if envelope.type == fanvue_constants().reaction:
        return _reaction_replies(ReactionEvent.model_validate(envelope.data))
    if envelope.type in (
        fanvue_constants().message_received,
        fanvue_constants().message_sent,
    ):
        event = MessageEvent.model_validate(envelope.data)
        read = _message_read(
            event,
            from_fan=envelope.type == fanvue_constants().message_received,
        )
        return [
            ChatDelivery(
                kind=DeliveryKind.MESSAGE,
                model_id=event.creator.uuid,
                read=read,
            ),
        ]
    if envelope.type == fanvue_constants().message_deleted:
        event = MessageEvent.model_validate(envelope.data)
        return [
            ChatDelivery(
                kind=DeliveryKind.DELETED,
                model_id=event.creator.uuid,
                message_id=event.uuid,
            ),
        ]
    if envelope.type == fanvue_constants().mass_sent:
        mass = MassMessageEvent.model_validate(envelope.data)
        return [
            ChatDelivery(
                kind=DeliveryKind.MASS,
                model_id=mass.creator.uuid,
                event_id=mass.uuid,
            ),
        ]
    if envelope.type == fanvue_constants().subscribed:
        subscription = SubscriptionEvent.model_validate(envelope.data)
        return [
            ChatDelivery(
                kind=DeliveryKind.SUBSCRIBED,
                model_id=subscription.creator.uuid,
                event_id=envelope.id,
            ),
        ]
    if envelope.type == fanvue_constants().payment:
        payment = PaymentEvent.model_validate(envelope.data)
        renewal = payment.billing_reason == fanvue_constants().renewal
        return [
            ChatDelivery(
                kind=DeliveryKind.SALE,
                model_id=payment.creator.uuid,
                event_id=payment.id,
                amount_cents=payment.gross,
                currency=payment.currency,
                detail="renewal" if renewal else payment.source,
                at=payment.paid_at.timestamp() if payment.paid_at else None,
            ),
        ]
    logger.info("fanvue %s delivery: nothing to do", envelope.type)
    return []
