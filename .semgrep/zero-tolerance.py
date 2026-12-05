from typing import Literal

# ruleid: no-protocol
from typing import Protocol


def copies(job):
    # ruleid: no-model-copy-update
    done = job.model_copy(update={"status": JobStatus.DONE})
    # ok: no-model-copy-update
    copied = job.model_copy(deep=True)
    job.status = JobStatus.DONE
    return done, copied


# ruleid: no-object-type
def handle(payload: object) -> Handled:
    return Handled()


# ok: no-object-type
def handle_event(payload: WebhookEvent) -> Handled:
    return Handled()


# ruleid: no-object-type
def answer(payload: WebhookEvent) -> object:
    return payload


# ruleid: no-object-type
def maybe(payload: object | None) -> Handled:
    return Handled()


# ruleid: no-object-type
def logged(*args: object) -> None:
    # ruleid: no-object-type
    seen: object = args
    # ok: no-object-type
    hint = "a value typed : object is banned"
    # ok: no-object-type
    note = "-> object"
    return seen, hint, note


# ruleid: no-protocol
class Storage(Protocol):
    def save(self, path: Path) -> Saved: ...


# ok: no-protocol
class FileStore(ABC):
    @abstractmethod
    def save(self, path: Path) -> Saved: ...


# ruleid: no-frozen-class-keyword
class Price(BaseModel, frozen=True):
    amount: int


# ok: no-frozen-class-keyword
class Cost(BaseModel):
    model_config = ConfigDict(frozen=True)
    amount: int


class Uploader:
    def __init__(self, drive: DriveClient) -> None:
        self._drive = drive

    # ruleid: no-compose-constructor
    @classmethod
    def compose(cls) -> Uploader:
        return cls(DriveClient())

    # ok: no-compose-constructor
    @classmethod
    def from_settings(cls, drive: DriveClient) -> Uploader:
        return cls(drive)


def load(name):
    # ruleid: no-dynamic-import
    module = importlib.import_module(name)
    # ruleid: no-dynamic-import
    other = __import__(name)
    return module, other


# ruleid: no-register-decorator
@register_provider
class KieProvider(ProviderBase):
    name = "kie"


# ok: no-register-decorator
class KieClient(ProviderBase):
    name = "kie"


class Media(BaseModel):
    # ruleid: closed-set-is-strenum
    kind: Literal["image", "video"]
    # ok: closed-set-is-strenum
    tag: Literal["image"]
    # ok: closed-set-is-strenum
    media: MediaKind


# ruleid: no-boolean-trap-noqa
def export(path: Path, overwrite: bool) -> None:  # noqa: FBT001
    return None


# ok: no-boolean-trap-noqa
def export_to(path: Path, *, overwrite: bool) -> None:
    return None


class Made(BaseModel):
    # ruleid: mutable-literal-default
    urls: list[str] = []
    # ruleid: mutable-literal-default
    headers: dict[str, str] = {}
    # ok: mutable-literal-default
    images: list[str] = Field(default_factory=list)
    # ok: mutable-literal-default
    sizes: tuple[int, ...] = ()
    # ok: mutable-literal-default
    extra_body: ClassVar[Mapping[str, str]] = MappingProxyType({})


# ruleid: dict-bag-return
def stats(self) -> dict[str, Any]:
    return {}


# ok: dict-bag-return
def job_stats(self) -> JobStats:
    return JobStats(done=1, failed=0)


class Spec(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)

    # ok: dict-bag-return
    @model_serializer
    def _as_given(self) -> dict[str, Any]:
        return dict(self.values)

    # ok: dict-bag-return
    @model_serializer(mode="wrap")
    def _wrapped(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        return handler(self)


def swallowed(client, key, logger):
    # ruleid: swallowed-exception
    try:
        return client.fetch(key)
    except ClientError:
        return None


def swallowed_pass(client):
    # ruleid: swallowed-exception
    try:
        client.close()
    except OSError:
        pass


def handled(client, key, logger):
    # ok: swallowed-exception
    try:
        return client.fetch(key)
    except ClientError as error:
        logger.warning("fetch %s failed", key, exc_info=True)
        raise FetchFailed(key) from error


def parsed_number(text):
    # ok: swallowed-exception
    try:
        return float(text)
    except ValueError:  # silent: not a number
        return None


def render(media):
    # ruleid: isinstance-ladder
    if isinstance(media, Image):
        return 1
    elif isinstance(media, Video):
        return 2
    elif isinstance(media, Audio):
        return 3
    # ok: isinstance-ladder
    if isinstance(media, Image):
        return 4
    # ok: isinstance-ladder
    match media:
        case Image():
            return 5
        case _:
            return 6


def dynamic(row, name, value):
    # ruleid: dynamic-attribute
    column = JobRow.__table__.c[name]
    # ruleid: dynamic-attribute
    scope = globals()
    # ok: dynamic-attribute
    row.status = value
    return column, scope


# ruleid: constant-rebound
THUMB_KEY = clone_links_constants().thumb_key

# ruleid: constant-rebound
too_slow: str = clone_links_constants().too_slow

# ok: constant-rebound
links = clone_links_constants()


def thumb(job):
    # ok: constant-rebound
    return job.files[clone_links_constants().thumb_key]


# ruleid: import-time-call
mimetypes.add_type("image/webp", ".webp")

# ruleid: import-time-call
configure_logging()

# ruleid: import-time-call
store.register_runner(run_job)

# ok: import-time-call
logger = logging.getLogger(__name__)

# ok: import-time-call
app = create_app()

# ok: import-time-call
add_job_routes(
    router,
    "Clean image",
)

# ok: import-time-call
router.add_api_route("/health", health)

if __name__ == "__main__":
    # ok: import-time-call
    main()


@router.put("/{device_id}/logins/{login_id}")
def link_login(device_id: int, login_id: int, phones: Phones) -> Linked:
    # ruleid: queue-call-in-route
    JobQueue(name=QueueName.DEFAULT).put(sync_drive, device_id)
    # ruleid: queue-call-in-route
    enqueue(run_job, login_id)
    # ok: queue-call-in-route
    return phones.link(device_id, login_id)


@router.post("/run", status_code=202)
async def run(form: Annotated[RunSubmission, Form()]) -> Started:
    # ruleid: queue-call-in-route
    job = queue.enqueue_to(QueueName.MEDIA, run_media, form.url)
    return Started(job_id=job.id)


def _encodes() -> JobQueue:
    # ok: queue-call-in-route
    return JobQueue(name=QueueName.MEDIA)


@router.post("/keys")
async def save_keys(request: Request, service: Account) -> Response:
    # ruleid: request-body-read-in-route
    form = await request.form()
    # ruleid: request-body-read-in-route
    data = await request.json()
    return service.save(form, data)


@router.get("/status")
def status(client: StatusClient) -> Status:
    answer = client.get("/status")
    # ok: request-body-read-in-route
    return Status.model_validate(answer.json())


async def _keys_form(request: Request) -> ApiKeysForm:
    # ok: request-body-read-in-route
    return service.keys_form(await request.form())


@contextmanager
def refused_as_400() -> Iterator[None]:
    try:
        yield
    except AssetRefusedError as exc:
        # ruleid: exception-text-in-response
        raise HTTPException(status_code=400, detail=str(exc)) from None


def vault_reason() -> Iterator[None]:
    try:
        yield
    except SecretsUnreadableError as error:
        # ruleid: exception-text-in-response
        raise HTTPException(500, detail=repr(error)) from error


def answered(request: Request) -> Response:
    try:
        return run(request)
    except ProviderError as failure:
        # ruleid: exception-text-in-response
        return JSONResponse({"detail": str(failure)}, status_code=502)


def limit(value: int) -> int:
    if value > settings.web.max_ref_limit:
        # ok: exception-text-in-response
        raise HTTPException(status_code=422, detail=f"limit: at most {settings.web.max_ref_limit}")
    # ok: exception-text-in-response
    raise HTTPException(status_code=403, detail="Passwords are shown only to their owner")


def unlinked(session, owner):
    # ruleid: not-in-subquery
    gone = select(DeviceRow).where(DeviceRow.id.not_in(select(LinkRow.device_id)))
    # ruleid: not-in-subquery
    stale = select(JobRow).where(JobRow.id.notin_(select(RunRow.job_id).scalar_subquery()))
    # ruleid: not-in-subquery
    owned = select(DeviceRow).where(DeviceRow.id.not_in(select(LinkRow.device_id).where(LinkRow.user_id == owner)))
    # ruleid: not-in-subquery
    raw = text("SELECT id FROM devices WHERE id NOT IN (SELECT device_id FROM device_logins)")
    # ok: not-in-subquery
    kept = select(JobRow).where(JobRow.task.not_in(["edit_cut", "edit_prepare"]))
    # ok: not-in-subquery
    free = select(DeviceRow).where(~exists().where(LinkRow.device_id == DeviceRow.id))
    return gone, stale, owned, raw, kept, free


class PriceRow(Base):
    # ruleid: column-type
    seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # ruleid: column-type
    paid_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    # ruleid: column-type
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
    # ok: column-type
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # ok: column-type
    price_usd: Mapped[Decimal] = mapped_column(Numeric(12, 4))
    # ok: column-type
    sent_at: Mapped[float] = mapped_column(Float, nullable=False)
    # ok: column-type
    feed_rate: Mapped[float] = mapped_column(Float, nullable=False)
    # ruleid: column-type
    total_fee: Mapped[float] = mapped_column(Float, nullable=False)


def upgrade():
    op.add_column(
        "jobs",
        # ruleid: column-type
        sa.Column("finished_at", sa.DateTime(), nullable=True),
    )
    # ruleid: column-type
    op.add_column("jobs", sa.Column("amount", sa.Float(), nullable=True))
    # ok: column-type
    op.add_column("jobs", sa.Column("started_at", sa.DateTime(timezone=True)))


class LinkRow(Base):
    # ruleid: foreign-key-without-ondelete
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), nullable=False)
    # ok: foreign-key-without-ondelete
    login_id: Mapped[int] = mapped_column(ForeignKey("logins.id", ondelete="CASCADE"))


def add_links():
    # ruleid: foreign-key-without-ondelete
    op.create_foreign_key("fk_links_device_id", "links", "devices", ["device_id"], ["id"])
    # ruleid: foreign-key-without-ondelete
    sa.ForeignKeyConstraint(["user_id"], ["users.id"])
    # ok: foreign-key-without-ondelete
    sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT")


def queue_work(queue, job, upload, source):
    # ruleid: job-argument-not-json-safe
    queue.put(run_cut, Path(upload))
    # ruleid: job-argument-not-json-safe
    JobQueue(name=QueueName.EDIT).put(run_cut, request=job.model_dump())
    # ruleid: job-argument-not-json-safe
    start_job(TASK, {"source": Path(source)}, run_cut, {"video": str(source)}, actor=actor)
    # ruleid: job-argument-not-json-safe
    enqueue(run_job, job.model_dump(), job_id)
    # ok: job-argument-not-json-safe
    queue.put(run_cut, str(Path(upload)))
    # ok: job-argument-not-json-safe
    enqueue(run_job, job.model_dump(mode="json"), job_id)
    # ruleid: job-argument-not-json-safe
    enqueue(run_job, job.model_dump(exclude={"key"}), job_id)
    # ok: job-argument-not-json-safe
    queue.put(run_cut, request=job.model_dump(mode="json", exclude={"key"}))
    # ok: job-argument-not-json-safe
    start_job(TASK, {"source": str(source)}, run_cut, {"video": str(source)}, actor=actor)


def read_config():
    # ruleid: environ-outside-config
    token = os.environ["LOGFIRE_TOKEN"]
    # ruleid: environ-outside-config
    region = os.getenv("AWS_REGION", "eu-west-1")
    # ruleid: environ-outside-config
    debug = os.environ.get("OFM_DEBUG")
    # ok: environ-outside-config
    timeout = settings.telemetry.flush_timeout_s
    return token, region, debug, timeout


def read_imported():
    from os import environ, getenv

    # ruleid: environ-outside-config
    home = environ["HOME"]
    # ruleid: environ-outside-config
    shell = getenv("SHELL")
    return home, shell


@router.post("/keys/typed")
def save_typed(form: Annotated[KeysSubmission, Form()], service: Account) -> Response:
    # ok: request-body-read-in-route
    return service.save_typed(form)


class JobState(StrEnum):
    # ruleid: enum-member-uppercase
    running = "running"
    # ruleid: enum-member-uppercase
    needsReview = "needs_review"
    # ok: enum-member-uppercase
    DONE = "done"
    # ok: enum-member-uppercase
    TWO_STEP = "two_step"

    def label(self):
        # ok: enum-member-uppercase
        text = self.value
        return text


class Settings(BaseModel):
    # ok: enum-member-uppercase
    retries = 3
