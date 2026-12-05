# Copyright (C) 2026 jpkrajewski

import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from signin import make_user, sign_in
from sqlalchemy import update

from ofmhelpers.db.documents.jobs import GenerationRecord, JobMeta
from ofmhelpers.db.jobs import store as job_store
from ofmhelpers.db.jobs.schema import JobCost
from ofmhelpers.db.jobs.store import create_job, get_job, keep_cost, log_event
from ofmhelpers.db.models import JobRow
from ofmhelpers.db.session import session_scope
from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.schema import Role, User, UserForm
from ofmhelpers.features.clone_pricing.cost import cost_of
from ofmhelpers.features.jobs.runner import run_job
from ofmhelpers.features.vas import service
from ofmhelpers.features.vas.models import Amount, Period
from ofmhelpers.integrations.ai_providers import tasks
from ofmhelpers.web.main import app
from ofmhelpers.web.time_zones import time_zone

pytestmark = pytest.mark.filterwarnings("ignore")

OWNER = "owner@example.com"
WARSAW = ZoneInfo("Europe/Warsaw")
NOW = datetime(2026, 11, 15, 12, 0, tzinfo=WARSAW)
APIYI_CLONE = "apiyi:wan3.0-video"


def _va(email: str, owner: User, name: str = "") -> User:
    va = users.add_user(
        UserForm(email=email, role=Role.VA, name=name, owner_id=owner.id),
    )
    assert va is not None
    return va


def _client(email: str, role: Role = Role.USER) -> TestClient:
    client = TestClient(app)
    sign_in(client, email, role)
    return client


def _generation(cost_usd: float | None = None) -> GenerationRecord:
    return GenerationRecord(
        provider="kie",
        model="m",
        task_id="t",
        state="done",
        cost_usd=cost_usd,
    )


def _run(
    user: User,
    at: datetime,
    usd: str | None,
    *,
    estimated: bool = False,
    task: str = "clone",
) -> str:
    job_id = create_job(task, {}, actor=str(user.id))
    cost = JobCost(usd=None if usd is None else Decimal(usd), estimated=estimated)
    keep_cost(job_id, JobMeta(generations=[_generation()]), cost)
    with session_scope() as s:
        s.execute(
            update(JobRow).where(JobRow.id == job_id).values(created_at=at.timestamp()),
        )
    return job_id


def _amounts(view, va: User) -> dict[Period, Amount]:
    (row,) = [row for owner in view.owners for row in owner.vas if row.user_id == va.id]
    return {column.period: column.amount for column in row.columns}


def _view(owner: User, va: User, now: datetime = NOW, zone: str = "Europe/Warsaw"):
    return service.page_view(
        owner.id,
        {owner.id, va.id},
        everyone=False,
        zone=time_zone(zone),
        now=now,
    )


def _at(day: int, hour: int, minute: int = 0, second: int = 0, month: int = 11):
    return datetime(2026, month, day, hour, minute, second, tzinfo=WARSAW)


def test_each_period_starts_at_its_midnight_and_sums_what_is_inside():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _run(va, _at(15, 0), "1")
    _run(va, _at(14, 23, 59, 59), "2")
    _run(va, _at(9, 0), "4")
    _run(va, _at(8, 23, 59, 59), "8")
    _run(va, _at(1, 0), "16")
    _run(va, _at(31, 23, 59, 59, month=10), "32")

    amounts = _amounts(_view(owner, va), va)

    assert (amounts[Period.TODAY].runs, amounts[Period.TODAY].usd) == (1, Decimal(1))
    assert (amounts[Period.WEEK].runs, amounts[Period.WEEK].usd) == (3, Decimal(7))
    assert (amounts[Period.MONTH].runs, amounts[Period.MONTH].usd) == (5, Decimal(31))


def test_a_run_later_today_counts_and_tomorrows_does_not():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _run(va, _at(15, 23, 59, 59), "1")
    _run(va, _at(16, 0), "2")

    today = _amounts(_view(owner, va), va)[Period.TODAY]

    assert (today.runs, today.usd) == (1, Decimal(1))


def test_days_are_the_readers_time_zones():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _run(va, _at(14, 21), "3")

    warsaw = _amounts(_view(owner, va), va)[Period.TODAY]
    ambala = _amounts(_view(owner, va, zone="Asia/Kolkata"), va)[Period.TODAY]

    assert (warsaw.runs, ambala.runs, ambala.usd) == (0, 1, Decimal(3))
    assert _view(owner, va, zone="Asia/Kolkata").zone == "Ambala"
    assert _view(owner, va, zone="no/such-zone").zone == "Warsaw"


def test_reported_estimated_and_unpriced_runs_are_told_apart():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _run(va, _at(15, 9), "1.25")
    _run(va, _at(15, 10), "0.5", estimated=True)
    _run(va, _at(15, 11), None)
    _run(va, _at(15, 11), None)

    today = _amounts(_view(owner, va), va)[Period.TODAY]

    assert today == Amount(
        runs=4,
        usd=Decimal("1.75"),
        estimated_usd=Decimal("0.5"),
        unpriced=2,
    )
    assert (today.dollars, today.runs_label) == ("$1.75", "4 runs")


def test_runs_without_any_price_show_no_amount_never_zero():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _run(va, _at(15, 9), None)

    today = _amounts(_view(owner, va), va)[Period.TODAY]

    assert (today.runs, today.unpriced, today.priced) == (1, 1, False)
    assert (today.dollars, today.runs_label) == ("—", "1 run")


def test_a_job_that_asked_no_provider_is_not_a_run():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    job_id = create_job("download_media", {"urls": ["u"]}, actor=str(va.id))
    run_job(job_id, list, {})

    view = service.page_view(
        owner.id,
        {owner.id, va.id},
        everyone=False,
        zone=time_zone(None),
    )

    assert _amounts(view, va)[Period.MONTH] == Amount()


def test_a_provider_that_reports_a_cost_is_believed():
    params = {"provider": "apiyi", "model": APIYI_CLONE, "resolution": "720P"}
    cost = cost_of({**params, "duration": 10}, [_generation(0.4), _generation(0.25)])

    assert cost == JobCost(usd=Decimal("0.65"), estimated=False)


def test_a_clone_run_without_a_reported_cost_gets_the_clone_price(monkeypatch):
    monkeypatch.setenv("OFM_CLONE_APIYI_USD_PER_VIDEO_S", '{"720P": 0.1176}')
    params = {"provider": "apiyi", "model": APIYI_CLONE, "resolution": "720P"}

    assert cost_of({**params, "duration": 10}, [_generation()]) == JobCost(
        usd=Decimal("1.1760"),
        estimated=True,
    )
    assert cost_of({**params, "seconds": 20.0}, [_generation()]).usd == Decimal("2.352")
    assert cost_of({**params, "source_seconds": 5}, [_generation()]).usd == Decimal(
        "0.588",
    )


@pytest.mark.parametrize(
    "params",
    [
        {"provider": "apiyi", "model": "apiyi:gemini-3-pro-image", "resolution": "2K"},
        {"provider": "apiyi", "model": APIYI_CLONE, "resolution": "720P"},
        {"provider": "apiyi", "model": APIYI_CLONE, "resolution": "8K", "duration": 5},
        {"provider": "nobody", "model": "x", "resolution": "720P", "duration": 5},
        {"prompt": "p"},
    ],
    ids=["another model", "no length", "no such resolution", "no provider", "bare"],
)
def test_a_run_the_app_has_no_price_for_has_no_cost(params):
    assert cost_of(params, [_generation()]) == JobCost(usd=None, estimated=False)


def test_a_request_that_was_never_made_is_not_estimated():
    params = {
        "provider": "apiyi",
        "model": APIYI_CLONE,
        "resolution": "720P",
        "duration": 10,
    }
    failed = GenerationRecord(provider="apiyi", model="m", task_id="t", state="failed")

    assert cost_of(params, [failed]) == JobCost()


def test_a_finished_job_keeps_its_estimate_in_its_row(monkeypatch):
    monkeypatch.setenv("OFM_CLONE_APIYI_USD_PER_VIDEO_S", '{"720P": 0.1176}')
    va = make_user()
    params = {
        "provider": "apiyi",
        "model": APIYI_CLONE,
        "resolution": "720P",
        "duration": 10,
    }
    job_id = create_job("clone", params, actor=str(va.id))
    tasks.remember(
        tasks.ProviderTask(
            job_id=job_id,
            provider="apiyi",
            model="wan3.0-video",
            task_id="t1",
            api_key="k",
        ),
    )
    tasks.settle(job_id, 0, "done", None)

    run_job(job_id, list, {})

    job = get_job(job_id)
    assert (job.cost_usd, job.cost_estimated) == (Decimal("1.1760"), True)
    assert [g.cost_usd for g in job.meta.generations] == [None]


def _settled(job_id: str, part: int, task_id: str, cost_usd: float | None) -> None:
    tasks.remember(
        tasks.ProviderTask(
            job_id=job_id,
            part=part,
            provider="apiyi",
            model="wan3.0-video",
            task_id=task_id,
            api_key="k",
        ),
    )
    tasks.settle(job_id, part, "done", cost_usd)


def test_a_second_run_of_a_job_keeps_the_first_runs_generations_once_each():
    va = make_user()
    params = {
        "provider": "apiyi",
        "model": APIYI_CLONE,
        "resolution": "720P",
        "duration": 30,
        "pieces": 3,
    }
    job_id = create_job("clone_long", params, actor=str(va.id))
    _settled(job_id, 0, "t1", 0.4)
    run_job(job_id, list, {})
    _settled(job_id, 0, "t1", 0.4)
    _settled(job_id, 1, "t2", 0.25)

    run_job(job_id, list, {})

    job = get_job(job_id)
    kept: list[tuple[str, float | None]] = []
    for generation in job.meta.generations:
        pair = (generation.task_id, generation.cost_usd)
        kept.append(pair)
    assert kept == [("t1", 0.4), ("t2", 0.25)]
    assert (job.cost_usd, job.cost_estimated) == (Decimal("0.65"), False)


def test_a_cost_that_could_not_be_kept_leaves_its_requests_remembered(monkeypatch):
    va = make_user()
    params = {
        "provider": "apiyi",
        "model": APIYI_CLONE,
        "resolution": "720P",
        "duration": 30,
        "pieces": 3,
    }
    job_id = create_job("clone_long", params, actor=str(va.id))
    _settled(job_id, 0, "t1", 0.4)

    def store_down(_job_id, _meta, _cost):
        msg = "database is down"
        raise OSError(msg)

    monkeypatch.setattr(job_store, "keep_cost", store_down)

    run_job(job_id, list, {})

    remembered: list[str] = []
    for task in tasks.of_job(job_id):
        task_id = task.task_id
        remembered.append(task_id)
    assert get_job(job_id).status == "done"
    assert remembered == ["t1"]
    assert get_job(job_id).meta.generations == []


def test_a_long_clones_estimate_is_shared_by_its_planned_pieces(monkeypatch):
    monkeypatch.setenv("OFM_CLONE_APIYI_USD_PER_VIDEO_S", '{"720P": 0.1176}')
    params = {
        "provider": "apiyi",
        "model": APIYI_CLONE,
        "resolution": "720P",
        "duration": 30,
        "pieces": 3,
    }

    assert cost_of(params, [_generation()]) == JobCost(
        usd=Decimal("1.1760"),
        estimated=True,
    )
    assert cost_of(params, [_generation(), _generation()]).usd == Decimal("2.3520")


def _rows(html: str) -> list[str]:
    return re.findall(r'<tr data-va="(\d+)">', html)


def _cell(html: str, va: User, period: Period) -> str:
    row = re.search(rf'<tr data-va="{va.id}">.*?</tr>', html, re.DOTALL)
    assert row, f"no row of VA {va.id}"
    cell = re.search(
        rf'<td data-period="{period.value}">(.*?)</td>',
        row.group(0),
        re.DOTALL,
    )
    assert cell
    return " ".join(re.sub(r"<[^>]+>", " ", cell.group(1)).split())


def _today() -> datetime:
    return datetime.now(WARSAW).replace(hour=0, minute=0, second=0, microsecond=0)


def test_a_user_sees_only_their_own_vas_with_money_and_marks():
    owner, other = make_user(OWNER), make_user("other@example.com")
    mine = _va("va@example.com", owner, "Vera")
    theirs = _va("their-va@example.com", other, "Theo")
    _run(mine, _today(), "2.5")
    _run(mine, _today(), "1", estimated=True)
    _run(mine, _today(), None)
    _run(theirs, _today(), "99")

    r = _client(OWNER).get("/vas")

    assert r.status_code == 200
    assert _rows(r.text) == [str(mine.id)]
    assert "Vera" in r.text
    assert "Theo" not in r.text
    assert "$99" not in r.text
    assert _cell(r.text, mine, Period.TODAY) == "$3.50 3 runs"
    assert "est." not in r.text
    assert "without a price" not in r.text
    assert _cell(r.text, mine, Period.MONTH).startswith("$3.50")
    assert "Days in Warsaw time" in r.text


def test_an_estimated_amount_reads_like_any_other():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _run(va, _today(), "4", estimated=True)

    r = _client(OWNER).get("/vas")

    assert _cell(r.text, va, Period.TODAY) == "$4.00 1 run"


def test_the_time_zone_cookie_names_the_days():
    owner = make_user(OWNER)
    _va("va@example.com", owner)
    client = _client(OWNER)
    client.cookies.set("ofm_timezone", "Asia/Kolkata")

    assert "Days in Ambala time" in client.get("/vas").text


def test_an_admin_sees_every_va_under_its_owner():
    ann, bob = make_user("ann@example.com"), make_user("bob@example.com")
    a = _va("a@example.com", ann, "Va A")
    b = _va("b@example.com", bob, "Va B")
    _run(a, _today(), "1")
    _run(b, _today(), "2")

    r = _client("boss@example.com", Role.ADMIN).get("/vas")

    assert r.status_code == 200
    assert _rows(r.text) == [str(a.id), str(b.id)]
    assert re.findall(r"<h2 data-owner>([^<]+)</h2>", r.text) == [
        "ann@example.com",
        "bob@example.com",
    ]
    assert _cell(r.text, a, Period.TODAY) == "$1.00 1 run"
    assert _cell(r.text, b, Period.TODAY) == "$2.00 1 run"


def test_a_va_cannot_open_spending():
    owner = make_user(OWNER)
    _va("va@example.com", owner)

    r = _client("va@example.com", Role.VA).get("/vas")

    assert r.status_code == 403


def test_a_user_with_no_va_sees_the_empty_state():
    make_user(OWNER)

    r = _client(OWNER).get("/vas")

    assert r.status_code == 200
    assert re.search(r'<p class="empty-state">No VAs yet</p>', r.text)
    assert _rows(r.text) == []


def test_spending_is_in_the_more_menu_of_users_not_of_vas():
    owner = make_user(OWNER)
    _va("va@example.com", owner)

    assert 'href="/vas"' in _client(OWNER).get("/home").text
    assert 'href="/vas"' not in _client("va@example.com", Role.VA).get("/home").text


def _reel(va: User, at: datetime, usd: str | None = None, *, status: str = "done"):
    job_id = _run(va, at, usd)
    with session_scope() as s:
        s.execute(update(JobRow).where(JobRow.id == job_id).values(status=status))


def _event(va: User, task: str, at: datetime) -> None:
    log_event(task, actor=str(va.id), at=at.timestamp())


def _days(view, va: User) -> list:
    return [day for day in view.days if day.user_id == va.id]


def test_a_day_says_when_the_va_logged_in_and_out_the_reels_and_the_money():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner, "Vera")
    _event(va, "login", _at(14, 9, 2))
    _event(va, "logout", _at(14, 12, 0))
    _event(va, "login", _at(14, 13, 0))
    _event(va, "logout", _at(14, 17, 40))
    _reel(va, _at(14, 10), "1.25")
    _reel(va, _at(14, 11), "2")
    _reel(va, _at(14, 15), None, status="failed")
    _run(va, _at(14, 16), "0.5", task="ai")

    (day,) = _days(_view(owner, va), va)

    assert (day.day_label, day.name) == ("Sat 14 Nov", "Vera")
    assert (day.logged_in, day.logged_out) == ("09:02", "17:40")
    assert day.hours == "7 h 38 m"
    assert (day.reels, day.spent) == (2, "$3.75")


def test_an_idle_logout_is_marked_and_a_va_still_in_today_is_active():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _event(va, "login", _at(14, 9, 0))
    _event(va, "idle_logout", _at(14, 11, 30))
    _event(va, "login", _at(15, 8, 0))
    users.seen(va.id, _at(15, 11, 45).timestamp())

    today, yesterday = _days(_view(owner, va), va)

    assert (yesterday.logged_in, yesterday.logged_out) == ("09:00", "11:30 · idle")
    assert (today.logged_in, today.logged_out) == ("08:00", "Active 11:45")
    assert (yesterday.hours, today.hours) == ("2 h 30 m", "3 h 45 m")
    assert (today.reels, today.spent) == (0, "—")


def test_days_are_the_readers_zone_newest_first_and_only_this_month():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _event(va, "login", _at(14, 21, 0))
    _reel(va, _at(13, 12), "1")
    _reel(va, _at(31, 12, month=10), "9")

    warsaw = _days(_view(owner, va), va)
    manila = _days(_view(owner, va, zone="Asia/Manila"), va)

    assert [(d.day.day, d.logged_in) for d in warsaw] == [(14, "21:00"), (13, "—")]
    assert [(d.day.day, d.logged_in) for d in manila] == [(15, "04:00"), (13, "—")]


def test_the_page_lists_the_days_of_the_readers_vas_only():
    owner, other = make_user(OWNER), make_user("other@example.com")
    mine = _va("va@example.com", owner, "Vera")
    theirs = _va("their-va@example.com", other, "Theo")
    _event(mine, "login", _today())
    _reel(mine, _today(), "2")
    _event(theirs, "login", _today())

    page = _client(OWNER).get("/vas").text

    table = page[page.index('class="vas-days"') :]
    assert ">Days this month</h2>" in page
    assert re.findall(r'<tr data-day="[^"]+" data-va="(\d+)">', table) == [str(mine.id)]
    assert '<td class="num" data-reels>1</td>' in table
    assert '<td class="num" data-hours>' in table
    assert '<td class="num" data-spent>$2.00</td>' in table
    assert "Theo" not in page


def test_a_sign_in_with_no_logout_counts_until_the_last_job_before_the_next():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _event(va, "login", _at(14, 9, 0))
    _reel(va, _at(14, 10, 30), "1")
    _event(va, "login", _at(14, 13, 0))
    _event(va, "logout", _at(14, 14, 0))

    (day,) = _days(_view(owner, va), va)

    assert day.hours == "2 h 30 m"


def test_a_session_over_midnight_is_split_between_its_days():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _event(va, "login", _at(13, 23, 0))
    _event(va, "logout", _at(14, 1, 30))

    fourteenth, thirteenth = _days(_view(owner, va), va)

    assert (thirteenth.hours, fourteenth.hours) == ("1 h 00 m", "1 h 30 m")


def test_a_session_signed_in_before_the_month_keeps_its_part_inside_it():
    owner = make_user(OWNER)
    va = _va("va@example.com", owner)
    _event(va, "login", _at(31, 22, 0, month=10))
    _event(va, "logout", _at(1, 2, 30))

    (first,) = _days(_view(owner, va), va)

    assert (first.day.day, first.hours) == (1, "2 h 30 m")
