def statuses(job, task):
    # ruleid: status-compared-to-string
    if job.status == "done":
        return 1
    # ruleid: status-compared-to-string
    if task.state in ("failed", "cancelled"):
        return 2
    # ok: status-compared-to-string
    if job.status is JobStatus.DONE:
        return 3
    # ok: status-compared-to-string
    if span.kind == b"moov":
        return 4


# ruleid: dict-bag-parameter
def update(self, job_id: str, fields: dict[str, Any]) -> None:
    return None


# ok: dict-bag-parameter
def finish(self, job_id: str, finished: JobFinished) -> None:
    return None


# ruleid: dict-bag-parameter
def upsert_posts(session: Session, posts: list[dict[str, Any]]) -> None:
    return None


# ruleid: dict-bag-parameter
def upsert_rows(session: Session, rows: Sequence[dict[str, Any]]) -> None:
    return None


# ruleid: dict-bag-parameter
def posts_of(account_id: int) -> list[dict[str, Any]]:
    return []


# ok: dict-bag-parameter
def upsert_writes(session: Session, writes: list[TrackedPostWrite]) -> None:
    return None


# ok: dict-bag-parameter
def get(url: str, headers: dict[str, str], params: dict[str, str]) -> Answer:
    return Answer()


# ok: dict-bag-parameter
def signed_in(cookies: dict[str, str] | None) -> Answer:
    return Answer()


# ok: dict-bag-parameter
def through(url: str, proxies: Mapping[str, str], query: Mapping[str, str]) -> Answer:
    return Answer()


# ruleid: dict-bag-parameter
def fill(values: Mapping[str, str]) -> Answer:
    return Answer()


# ruleid: dict-bag-parameter
def post(url: str, headers: dict[str, Any]) -> Answer:
    return Answer()


# ruleid: dict-bag-parameter
def save(settings: dict[str, str]) -> None:
    return None


def sent(
    headers: dict[str, str],
    # ruleid: dict-bag-parameter
    fields: dict[str, Any],
) -> None:
    return None


def none_at_the_call(repo, store, payload, found):
    # ruleid: none-passed-positionally
    repo.finish(job_id, None)
    # ruleid: none-passed-positionally
    store.finish_sync(user_id, provider, None, "No API key")
    # ruleid: none-passed-positionally
    record_scan(account_id, None, error)
    # ok: none-passed-positionally
    repo.mark_done(job_id)
    # ok: none-passed-positionally
    wait(job_id, deadline=None)
    # ok: none-passed-positionally
    payload.get("key", None)
    # ok: none-passed-positionally
    negative_prompt: JsonValue = Field(None, serialization_alias="negativePrompt")
    # ok: none-passed-positionally
    unclaimed = select(JobRow).where(JobRow.claimed_at.is_(None))
    # ok: none-passed-positionally
    first = next(iter(found), unclaimed)
    return first


def loops(accounts, tries):
    # ruleid: comprehension
    names = [account.name for account in accounts if account.active]
    # ruleid: comprehension
    by_id = {account.id: account for account in accounts}
    # ruleid: comprehension
    ids = {account.id for account in accounts}
    # ok: comprehension
    active = any(account.active for account in accounts)
    # ok: comprehension
    total = sum(account.clicks for account in accounts)
    return names, by_id, ids, active, total


def naming(settings, tries):
    # ruleid: short-name
    s = settings.links
    # ok: short-name
    links = settings.links
    # ok: short-name
    _ = settings.links
    # ruleid: short-name
    for e in tries:
        print(e)
    # ok: short-name
    for attempt in tries:
        print(attempt)
    # ok: short-name
    id = settings.post_id


# ruleid: callback-parameter
def write_atomic(dest: Path, write: Callable[[Path], None]) -> Path:
    return dest


# ok: callback-parameter
def write_with(dest: Path, writer: FileWriter) -> Path:
    return dest


def bound(fetch):
    # ruleid: callback-parameter
    return partial(fetch, 3)


# ok: callback-parameter
def traced(function: Callable[P, R]) -> Callable[P, R]:
    @wraps(function)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return function(*args, **kwargs)

    return wrapper


# ok: callback-parameter
def newest_first(rows: list[Row], key: Callable[[Row], float]) -> list[Row]:
    return sorted(rows, key=key, reverse=True)


# ruleid: callback-parameter
def retried(times: int, attempt: Callable[[], Answer]) -> Answer:
    def wrapper() -> Answer:
        return attempt()

    return wrapper()


@lru_cache(maxsize=1)
# ruleid: cached-singleton-accessor
def drive_client() -> DriveClient:
    return DriveClient()


@lru_cache(maxsize=64)
# ok: cached-singleton-accessor
def preset(name: str) -> Preset:
    return Preset(name=name)


# ruleid: any-or-cast
def handle(payload: Any) -> Handled:
    return Handled()


def narrowing(result):
    # ruleid: any-or-cast
    rows = cast(list[JobRow], result)
    return rows


# ok: any-or-cast
def handle_event(payload: WebhookEvent) -> Handled:
    return Handled()


# ruleid: lint-suppression
def start_job(user_id, task, params, queue, timeout, retry):  # noqa: PLR0913
    # ruleid: lint-suppression
    return task.run()  # type: ignore[no-any-return]


# ok: lint-suppression
def start(request: JobRequest) -> JobQueued:
    return request.queue()


def names(provider, logger):
    # ruleid: runtime-type-name
    logger.warning("%s failed", type(provider).__name__)
    # ruleid: runtime-type-name
    label = provider.__class__.__name__
    # ok: runtime-type-name
    logger.warning("%s failed", provider.kind)
    return label


# ruleid: module-mutable-state, uppercase-module-constant
_PROVIDERS: dict[str, type] = {}

# ruleid: module-mutable-state, uppercase-module-constant
_SEEN = []

# ok: module-mutable-state
# ruleid: uppercase-module-constant
_KINDS = ("image", "video")

# ruleid: uppercase-module-constant
THUMB_SIZE = 270

# ruleid: uppercase-module-constant
READ_TIMEOUT_S: float = 30.0

# ok: uppercase-module-constant
logger = logging.getLogger(__name__)

# ok: uppercase-module-constant
router = APIRouter(prefix="/refs")

# ok: uppercase-module-constant
T = TypeVar("T")


class Limits(BaseModel):
    # ok: uppercase-module-constant
    MAX: int = 5


def compare(level):
    # ok: uppercase-module-constant
    return level == LEVEL


# ruleid: exception-outside-errors
class FetchFailedError(RuntimeError): ...


# ruleid: exception-outside-errors
class DriveFullError(DriveError): ...


# ruleid: exception-outside-errors
class NotPublicError(requests.RequestException): ...


# ok: exception-outside-errors
class Fetched(BaseModel):
    url: str


class AccountRow(Base):
    # ruleid: varchar-length
    platform: Mapped[str] = mapped_column(String(32), primary_key=True)
    # ruleid: varchar-length
    handle: Mapped[str] = mapped_column(String(length=255), nullable=False)
    # ok: varchar-length
    username: Mapped[str] = mapped_column(Text, nullable=False)
    # ok: varchar-length
    note: Mapped[str] = mapped_column(String, nullable=False)


def upgrade():
    # ruleid: varchar-length
    op.add_column("accounts", sa.Column("label", sa.String(64), nullable=True))


def local_state():
    # ok: module-mutable-state
    found = []
    return found


def unpacking(job):
    # ruleid: model-unpacked-to-dict
    Row(**job.model_dump())
    # ruleid: model-unpacked-to-dict
    status = job.model_dump()["status"]
    # ok: model-unpacked-to-dict
    Row(job_id=job.job_id, status=job.status)
    # ok: model-unpacked-to-dict
    body = job.model_dump(mode="json")
    return status, body


class DriveStorage(Storage):
    # ok: short-name
    @override
    def thumbnail(self, item: DriveFile, px: int) -> DriveThumb | None:
        # ruleid: short-name
        s = item.size
        return DriveThumb(size=s, width=px)

    # ok: dict-bag-parameter
    @override
    def answers_unsigned(self, raw: bytes, headers: Mapping[str, str]) -> bool:
        return bool(headers)

    # ok: any-or-cast
    @override
    def handled(self, payload: Any) -> Any:
        return payload

    # ok: callback-parameter
    @override
    def written(self, dest: Path, write: Callable[[Path], None]) -> Path:
        return dest


def parsing(response, data):
    # ruleid: hand-parsed-json
    url = response.json()["data"]
    # ruleid: hand-parsed-json
    created = data.get("lastMessage", {}).get("createdAt")
    # ruleid: hand-parsed-json
    first = data["output"]["first"]["url"]
    # ok: hand-parsed-json
    answer = TaskAnswer.model_validate(response.json())
    # ok: hand-parsed-json
    pixel = frame[0][1][2]
    # ok: hand-parsed-json
    channel = frame[row][column][channel_index]
    return url, created, first, answer, pixel, channel
