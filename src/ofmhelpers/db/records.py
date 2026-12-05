# Copyright (C) 2026 jpkrajewski

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, SecretStr
from pydantic.types import JsonValue

from ofmhelpers.db.documents.audit_log import AuditCell
from ofmhelpers.db.documents.clone_ai_checks import Glitch
from ofmhelpers.db.documents.distribution import ModelPreset
from ofmhelpers.db.documents.drive_folders import AccountScan
from ofmhelpers.db.documents.farm_macs import MacHealth
from ofmhelpers.db.documents.jobs import JobMeta, JobPreview
from ofmhelpers.db.documents.phone_revisions import PhoneSnapshot
from ofmhelpers.db.documents.report_runs import ReportMarks
from ofmhelpers.db.documents.short_links import Usage
from ofmhelpers.db.documents.tracked_accounts import AccountMetrics, AccountProfile


class AccountSnapshotRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    id: int
    account_id: int
    taken_at: float
    followers: int | None
    metrics: AccountMetrics


class ApplicationRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: str
    first_name: str
    last_name: str
    email: str
    phone: str
    telegram_handle: str
    instagram_handle: str
    monthly_revenue: str
    experience_level: str
    goals: str
    created_at: float


class AuditLogRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    id: int
    created_at: datetime
    table_name: str
    row_id: str
    op: str
    owner_id: int | None
    actor_id: int | None
    viewing_id: int | None
    via: str
    ref: str
    trace_id: str | None
    txid: int
    changes: dict[str, AuditCell]


class ChatAccountRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    platform: str
    account_id: str
    username: str
    is_agency: bool
    needs_reconnect: bool
    access_token: SecretStr
    refresh_token: SecretStr
    expires_at: float
    connected_from: str


class ChatFanMessageRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    platform: str
    message_id: str
    channel_id: str
    model_username: str
    fan_name: str
    text: str
    sent_at: float
    replied_at: float | None


class ChatModelMessageRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    platform: str
    message_id: str
    channel_id: str
    sent_at: float


class ChatNotificationRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    platform: str
    event_id: str
    model_username: str
    kind: str
    amount_cents: int | None
    currency: str | None
    detail: str
    at: float


class ChatSaleRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    platform: str
    event_id: str
    model_username: str
    gross_cents: int
    currency: str
    source: str
    at: float


class ChatThreadRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    platform: str
    channel_id: str
    model_username: str
    last_message_id: str


class ChatWebhookRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    platform: str
    model_id: str
    model_username: str
    webhook_id: str
    url: str
    secret: SecretStr


class CloneAiCheckRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    id: int
    user_id: int | None
    job_id: str | None
    file_index: int | None
    video: str
    video_seconds: float | None
    stills_at: list[float]
    frame_px: int
    verdict: str | None
    glitch_percent: int | None
    glitches: list[Glitch]
    reasoning: str
    provider: str
    model: str
    prompt_system: str
    prompt_text: str
    raw_answer: str
    attempts: int
    sheet_s: float
    llm_s: float
    error: str | None
    error_kind: str | None
    error_detail: str | None
    input_tokens: int | None
    thinking_tokens: int | None
    output_tokens: int | None
    created_at: float


class CloneExampleRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    title: str
    prompt: str
    position: int
    job_id: str | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class CloneFromLinkRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    job_id: str
    file_index: int
    user_id: int
    status: str
    check_id: int | None
    folder_name: str | None
    drive_file_id: str | None
    drive_url: str | None
    error: str | None
    path: str | None
    attempts: int
    created_at: float
    started_at: float | None
    finished_at: float | None


class CreatorRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    user_id: int
    name: str
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class DeviceLoginRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    device_id: int
    login_id: int
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class DeviceRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    user_id: int
    label: str
    model_id: str | None
    color_id: str | None
    custom_model: str
    owner: str
    phone_number: str
    notes: str
    retired_at: float | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class DistributionChannelRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    user_id: int
    platform: str
    account_name: str
    paused_at: datetime | None
    error: str | None
    next_at: datetime | None
    resume_at: datetime | None
    cookies_expire_at: datetime | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class DistributionPostRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    channel_id: int
    file_id: str
    name: str
    kind: str
    source: str
    preset: str
    status: str
    attempts: int
    job_id: str | None
    remote_id: str | None
    title: str | None
    description: str | None
    link: str | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    published_at: datetime | None


class DistributionPresetRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    id: int
    user_id: int
    key: str
    data: ModelPreset
    link_id: int | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class DownloadRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    user_id: int
    job_id: str
    url: str
    position: int
    file_path: str
    asset_path: str | None
    stored: bool
    created_at: datetime
    last_used_at: datetime
    removed_at: datetime | None


class DriveAccountFolderRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    login_id: int
    folder_id: str
    name: str
    updated_at: float
    root_folder_id: str | None
    posted_folder_id: str | None
    scan: AccountScan | None
    scanned_at: float | None


class DrivePostedFileRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    file_id: str
    login_id: int
    name: str
    kind: str
    first_seen_at: float
    folder_id: str | None


class DriveUploadRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    job_id: str
    file_index: int
    login_id: int | None
    va_id: int | None
    user_id: int
    folder_name: str
    status: str
    drive_file_id: str | None
    drive_url: str | None
    error: str | None
    created_at: float
    finished_at: float | None


class DriveVaFolderRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    user_id: int
    folder_id: str
    name: str
    root_folder_id: str
    updated_at: datetime


class FarmAuditRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    happened_at: datetime
    user_email: str
    mac_id: str
    method: str
    path: str
    client_address: str
    websocket: bool


class FarmEnrollCodeRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    code_hash: str
    mac_id: str
    expires_at: datetime
    used_at: datetime | None


class FarmHandoffRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    code_hash: str
    user_id: int
    mac_id: str
    expires_at: datetime
    used_at: datetime | None


class FarmMacRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    id: str
    name: str
    status: str
    seq: int
    transport: str
    public_key: str | None
    identity_sig: str
    revision: int
    created_at: datetime
    enrolled_at: datetime | None
    revoked_at: datetime | None
    last_seen_at: datetime | None
    health: MacHealth | None


class FarmSessionRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id_hash: str
    user_id: int
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    credential_stamp: str
    client_address: str
    user_agent: str
    revoked_at: datetime | None


class IdempotencyKeyRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    user_id: int
    key: str
    path: str
    fingerprint: str
    status: str
    response_status: int | None
    response_body: JsonValue | None
    created_at: datetime
    finished_at: datetime | None


class JobRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    id: str
    task: str
    user_id: int | None
    status: str
    created_at: float
    finished_at: float | None
    error: str | None
    params: dict[str, JsonValue]
    result: JsonValue | None
    preview: JobPreview | None
    hidden_at: float | None
    meta: JobMeta
    cost_usd: Decimal | None
    cost_estimated: bool
    creator_id: int | None


class LinkSyncRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    user_id: int
    provider: str
    synced_at: float | None
    claimed_at: float | None
    error: str | None
    usage: Usage | None


class LoginRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    user_id: int
    service: str
    provider: str
    username: str
    notes: str
    archived_at: float | None
    created_with_phone_number: str | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class PasswordLinkRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    token_hash: str
    user_id: int
    expires_at: float


class PhoneRevisionRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    id: int
    user_id: int
    created_at: datetime
    txid: int
    change: str
    snapshot: PhoneSnapshot


class PicturePresetRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    user_id: int
    name: str
    prompt: str
    images: list[str]
    aspect_ratio: str | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class ProfileGroupRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    user_id: int
    name: str
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class ProfileScanStatRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    username: str
    group_name: str | None
    scanned_at: float
    window_days: float
    followers: int
    reels: int
    eligible: int
    views_total: int
    views_max: int
    views_median: int


class ReportRunRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    name: str
    day: date
    ran_at: float
    sent: bool
    marks: ReportMarks


class SelfLinkClickRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    link_id: int
    ts: float
    kind: str
    ip: str | None
    country: str | None
    region: str | None
    city: str | None
    tz: str | None
    referrer: str | None
    platform: str | None
    device: str | None
    browser: str | None
    ua: str | None


class SelfLinkDomainRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    host: str
    owner_id: int | None
    status: str
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class ShortLinkDayRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    link_id: int
    day: date
    views: int
    clicks: int


class ShortLinkRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    user_id: int
    provider: str
    remote_id: str | None
    slug: str
    domain: str
    url: str
    destination: str
    target: str | None
    creator_id: int | None
    account_id: int | None
    status: str
    adult: bool | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class StorageAccountRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    user_id: int
    provider: str
    account_id: str
    email: str
    connected_at: datetime
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class TrackedAccountRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    id: int
    user_id: int
    platform: str
    handle: str
    creator_id: int | None
    notes: str
    scanned_at: float | None
    claimed_at: float | None
    untracked_at: float | None
    platform_account_id: str | None
    failed_scans: int
    error: str | None
    profile: AccountProfile | None
    metrics: AccountMetrics | None
    covered_since: float | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class TrackedPostRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    account_id: int
    post_id: str
    url: str
    thumbnail_url: str
    views: int
    posted_at: float
    first_seen_at: float
    last_seen_at: float


class UserApiKeyRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    user_id: int
    provider: str
    api_key: SecretStr
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class UserCookiesRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    user_id: int
    cookies: SecretStr
    file_name: str
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class UserEventTargetRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    user_id: int
    sender: str
    target: str
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class UserIdentityRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    provider: str
    subject: str
    user_id: int
    email: str
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class UserRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    drive_connected: bool
    id: int
    email: str
    name: str
    role: str
    active: bool
    last_login_at: float | None
    password_hash: str
    drive_root_id: str | None
    storage_provider: str
    is_password_account: bool
    owner_id: int | None
    sessions_ended_at: datetime | None
    last_seen_at: datetime | None
    created_at: datetime
    updated_at: datetime
    created_by: int | None
    updated_by: int | None


class VideoJobRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    job_id: str
    state: str
    plan: JsonValue | None
    attempts: int
    error_code: str | None
    error_message: str | None
    output_path: str | None
    assembled_pieces: int
    next_retry_at: datetime | None
    lease_until: datetime | None
    lease_token: str | None
    version: int
    correlation_id: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class VideoPieceRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
    )
    id: int
    job_id: str
    index: int
    state: str
    attempts: int
    provider_task_id: str | None
    input_path: str | None
    output_path: str | None
    last_error: str | None
    next_retry_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WatchedProfileRecord(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        frozen=True,
        arbitrary_types_allowed=True,
    )
    user_id: int
    username: str
    group_name: str | None
    added_at: float
    scanned_at: float | None
    claimed_at: float | None
    error: str | None
    result: dict[str, JsonValue] | None
