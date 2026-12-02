# Copyright (C) 2026 jpkrajewski

import hashlib
import logging
from abc import ABC, abstractmethod
from types import MappingProxyType
from typing import override

from ofmhelpers.config import settings
from ofmhelpers.db.storage_accounts import store as storage_accounts
from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.schema import StorageProvider
from ofmhelpers.features.storage.constants import StorageConstants
from ofmhelpers.features.storage.models import BotRoot, StorageAccess
from ofmhelpers.features.storage.service import (
    StorageService,
    StorageServiceBin,
    StorageServiceFolders,
    StorageServicePage,
    StorageServiceReview,
    StorageServiceSheet,
    StorageServiceSpace,
    StorageServiceUploads,
    StorageServiceVaFolders,
)
from ofmhelpers.integrations.storage import (
    PerThreadDrive,
    ReadOnlyDrive,
    StorageClient,
)
from ofmhelpers.integrations.storage.dropbox import (
    connect_as as dropbox_connect_as,
)
from ofmhelpers.integrations.storage.dropbox import dropbox_constants
from ofmhelpers.integrations.storage.gdrive import (
    connect,
    connect_as,
    service_account_email,
)

logger = logging.getLogger(__name__)


class _Provider(ABC):
    @abstractmethod
    def token(self, user_id: int) -> str | None: ...

    @abstractmethod
    def connect(self, refresh_token: str, *, interactive: bool) -> StorageClient: ...

    @abstractmethod
    def constants(self) -> StorageConstants: ...


class _GoogleProvider(_Provider):
    @override
    def token(self, user_id: int) -> str | None:
        return users.refresh_token(user_id)

    @override
    def connect(self, refresh_token: str, *, interactive: bool) -> StorageClient:
        return connect_as(refresh_token, interactive=interactive)

    @override
    def constants(self) -> StorageConstants:
        return StorageConstants()


class _DropboxProvider(_Provider):
    @override
    def token(self, user_id: int) -> str | None:
        return storage_accounts.refresh_token(user_id, StorageProvider.DROPBOX)

    @override
    def connect(self, refresh_token: str, *, interactive: bool) -> StorageClient:
        return dropbox_connect_as(refresh_token, interactive=interactive)

    @override
    def constants(self) -> StorageConstants:
        return StorageConstants.model_validate(
            dropbox_constants(),
            from_attributes=True,
        )


class _PersonConnection:
    def __init__(self, provider: _Provider, token: str, *, interactive: bool) -> None:
        self._provider = provider
        self._token = token
        self._interactive = interactive

    def __call__(self) -> StorageClient:
        return self._provider.connect(self._token, interactive=self._interactive)


class _BotConnection:
    def __init__(self, *, interactive: bool) -> None:
        self._interactive = interactive

    def __call__(self) -> StorageClient:
        return connect(interactive=self._interactive)


_providers = MappingProxyType(
    {
        StorageProvider.GDRIVE: _GoogleProvider(),
        StorageProvider.DROPBOX: _DropboxProvider(),
    },
)


def _provider_of(user_id: int) -> StorageProvider:
    user = users.get_user(user_id)
    return user.storage_provider if user else StorageProvider.GDRIVE


def _session(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def read_live() -> bool:
    return settings.gdrive.live_read(production=settings.infra.production)


def storage_owner(user_id: int) -> int:
    user = users.get_user(user_id)
    return user.owner_id if user and user.owner_id else user_id


def _bot_root(user_id: int) -> BotRoot | None:
    gdrive = settings.gdrive
    if not (gdrive.service_account and gdrive.root_folder_id):
        return None
    if users.refresh_token(user_id):
        return None
    email = service_account_email()
    if email is None:
        logger.warning("drive: OFM_GDRIVE_SERVICE_ACCOUNT is not a usable key")
        return None
    agency = users.get_user(user_id)
    if agency is None or not agency.is_password_account:
        return None
    return BotRoot(folder_id=gdrive.root_folder_id, email=email)


def access(user_id: int, *, interactive: bool) -> StorageAccess:
    provider = _provider_of(user_id)
    entry = _providers[provider]
    live, constants = read_live(), entry.constants()
    token = entry.token(user_id)
    if token:
        person = PerThreadDrive(
            _PersonConnection(entry, token, interactive=interactive),
        )
        return StorageAccess(
            owner_id=user_id,
            client=person,
            constants=constants,
            read_live=live,
            session=_session(token),
        )
    bot = _bot_root(user_id) if provider is StorageProvider.GDRIVE else None
    if bot is None:
        return StorageAccess(
            owner_id=user_id,
            client=None,
            constants=constants,
            read_live=live,
        )
    user = users.get_user(user_id)
    if user is not None and user.drive_root_id != bot.folder_id:
        users.set_drive_root(user_id, bot.folder_id)
    return StorageAccess(
        owner_id=user_id,
        client=PerThreadDrive(_BotConnection(interactive=interactive)),
        constants=constants,
        bot=bot,
        read_live=live,
    )


def storage_from(storage_access: StorageAccess) -> StorageService:
    owner = storage_access.owner_id
    live = storage_access.read_live
    constants = storage_access.constants
    raw = storage_access.client
    reader = ReadOnlyDrive(raw) if live and raw is not None else raw
    person = None if storage_access.bot else raw
    person_reader = None if storage_access.bot else reader
    va_folders = StorageServiceVaFolders(client=reader, owner_id=owner, read_live=live)
    folders = StorageServiceFolders(
        client=reader,
        owner_id=owner,
        constants=constants,
        bot=storage_access.bot,
        va_folders=va_folders,
    )
    review = StorageServiceReview(
        client=person,
        owner_id=owner,
        read_live=live,
        constants=constants,
        folders=folders,
    )
    return StorageService(
        uploads=StorageServiceUploads(
            client=person_reader,
            user_id=owner,
            constants=constants,
            folders=folders,
            review=review,
        ),
        space=StorageServiceSpace(
            client=person_reader,
            user_id=owner,
            read_live=live,
            constants=constants,
            session=storage_access.session,
        ),
        page=StorageServicePage(constants=constants, folders=folders),
        recycle_bin=StorageServiceBin(
            user_id=owner,
            client=reader,
            read_live=live,
            constants=constants,
            folders=folders,
        ),
        sheet=StorageServiceSheet(
            client=reader,
            owner_id=owner,
            constants=constants,
            folders=folders,
        ),
    )


def storage_of(user_id: int, *, interactive: bool) -> StorageService:
    return storage_from(access(user_id, interactive=interactive))


def saved_storage(user_id: int) -> StorageService:
    return storage_from(
        StorageAccess(
            owner_id=user_id,
            client=None,
            constants=_providers[_provider_of(user_id)].constants(),
            read_live=read_live(),
        ),
    )
