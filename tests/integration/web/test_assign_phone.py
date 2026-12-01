# Copyright (C) 2026 jpkrajewski

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from signin import sign_in_agency

from ofmhelpers.cache import lock as lock_module
from ofmhelpers.db.devices import store as devices
from ofmhelpers.db.devices.models import DeviceFields
from ofmhelpers.db.tracked_accounts.store import list_accounts
from ofmhelpers.db.users import store as users
from ofmhelpers.features.phones import service as phones_service
from ofmhelpers.integrations.storage.gdrive.fake import FakeDrive, fake_drive
from ofmhelpers.web.main import app

AGENCY = "agency@example.com"
MY_DRIVE = f"mydrive-{AGENCY}"
ROOT = "agency-root-folder"


@pytest.fixture
def drive(fake_externals, monkeypatch, tmp_path) -> FakeDrive:
    monkeypatch.setenv("OFM_UPLOADS_ROOT", str(tmp_path))
    fake = fake_drive()
    fake.seed_folder("My Drive", item_id=MY_DRIVE, owner=AGENCY, shared=True)
    fake.seed_folder("DEV - ALL ACCOUNTS", MY_DRIVE, item_id=ROOT, owner=AGENCY)
    users._repository().signed_in(users.agency_id(), "", f"fake-refresh:{AGENCY}")
    users.set_drive_root(users.agency_id(), ROOT)
    return fake


@pytest.fixture
def client(drive) -> TestClient:
    c = TestClient(app)
    sign_in_agency(c)
    return c


def _phone(label: str) -> int:
    return devices.add_device(
        DeviceFields(label=label, model_id="iphone-13", color_id="blue", owner="Anna"),
    )


def _account(client: TestClient, handle: str) -> int:
    r = client.post("/accounts/add", json={"platform": "instagram", "handles": handle})
    assert r.status_code == 200, r.text
    return next(a.id for a in list_accounts() if a.handle == handle)


def _assign(client: TestClient, phone: int, account: int, **extra):
    return client.post(
        f"/phones/{phone}/accounts",
        json={"account_id": account, **extra},
    )


def _on(phone: int) -> list[str]:
    device = devices.get_device(phone)
    assert device is not None
    return [x.username for x in device.logins]


def _tracked() -> set[str]:
    return {a.handle for a in list_accounts()}


def test_an_account_with_no_phone_is_assigned_and_gets_its_drive_folder(client, drive):
    phone = _phone("Phone 07")
    account = _account(client, "yuki_kanasiva")
    assert f'href="/phones?assign={account}"' in client.get("/accounts").text

    picking = client.get(f"/phones?assign={account}").text
    assert 'id="ph-pick"' in picking
    assert "data-pickable" in picking

    r = _assign(client, phone, account)

    assert r.status_code == 201, r.text
    assert _on(phone) == ["yuki_kanasiva"]
    accounts = client.get("/accounts").text
    assert f"/phones?assign={account}" not in accounts
    assert f'href="/phones#phone-{phone}"' in accounts
    assert len(drive.named("yuki_kanasiva - Anna", ROOT)) == 1


def test_a_phone_that_has_an_account_refuses_until_replace(client, drive):
    phone = _phone("Phone 07")
    old = _account(client, "sheep_love33")
    assert _assign(client, phone, old).status_code == 201
    new = _account(client, "yuki_kanasiva")

    refused = _assign(client, phone, new)

    assert refused.status_code == 409
    assert refused.json()["detail"] == "Phone 07 already has @sheep_love33"
    assert _on(phone) == ["sheep_love33"]
    assert 'data-has="sheep_love33"' in client.get(f"/phones?assign={new}").text

    replaced = _assign(client, phone, new, replace=True)

    assert replaced.status_code == 201, replaced.text
    assert _on(phone) == ["yuki_kanasiva"]
    assert _tracked() == {"sheep_love33", "yuki_kanasiva"}
    page = client.get("/phones").text
    assert "Accounts without phones (1)" in page
    assert "sheep_love33" in page
    assert len(drive.named("yuki_kanasiva - Anna", ROOT)) == 1


def test_a_replace_queues_the_drive_sync_once_after_the_old_account_left(
    client,
    monkeypatch,
):
    phone = _phone("Phone 07")
    old = _account(client, "sheep_love33")
    assert _assign(client, phone, old).status_code == 201
    new = _account(client, "yuki_kanasiva")
    steps: list[str] = []
    real_leaving = phones_service.store.remove_login
    real_folder = phones_service.Phone._make_drive_folder

    def leaving(*args, **kwargs):
        steps.append("old account leaves")
        return real_leaving(*args, **kwargs)

    def folder(*args, **kwargs):
        steps.append("drive sync queued")
        return real_folder(*args, **kwargs)

    monkeypatch.setattr(phones_service.store, "remove_login", leaving)
    monkeypatch.setattr(phones_service.Phone, "_make_drive_folder", folder)

    assert _assign(client, phone, new, replace=True).status_code == 201

    assert steps == ["old account leaves", "drive sync queued"]


def test_a_replaced_account_still_on_another_phone_stays_everywhere(client):
    first, second = _phone("Phone 07"), _phone("Phone 08")
    old = _account(client, "sheep_love33")
    assert _assign(client, first, old).status_code == 201
    assert _assign(client, second, old).status_code == 201
    new = _account(client, "yuki_kanasiva")

    assert _assign(client, first, new, replace=True).status_code == 201

    assert _on(first) == ["yuki_kanasiva"]
    assert _on(second) == ["sheep_love33"]
    assert _tracked() == {"sheep_love33", "yuki_kanasiva"}


def test_an_account_assigned_twice_to_its_phone_is_on_it_once(client, drive):
    phone = _phone("Phone 07")
    account = _account(client, "yuki_kanasiva")
    first = _assign(client, phone, account)

    again = _assign(client, phone, account)

    assert again.status_code == 201, again.text
    assert again.json()["id"] == first.json()["id"]
    assert _on(phone) == ["yuki_kanasiva"]
    assert len(drive.named("yuki_kanasiva - Anna", ROOT)) == 1


def test_a_replace_that_fails_half_way_loses_nothing_and_finishes_when_sent_again(
    client,
    monkeypatch,
):
    phone = _phone("Phone 07")
    old = _account(client, "sheep_love33")
    assert _assign(client, phone, old).status_code == 201
    new = _account(client, "yuki_kanasiva")

    def database_down(*_args, **_kwargs):
        msg = "Database is down"
        raise RuntimeError(msg)

    with monkeypatch.context() as broken:
        broken.setattr(phones_service.store, "remove_login", database_down)
        with pytest.raises(RuntimeError, match="Database is down"):
            _assign(client, phone, new, replace=True)

    assert sorted(_on(phone)) == ["sheep_love33", "yuki_kanasiva"]
    assert _tracked() == {"sheep_love33", "yuki_kanasiva"}

    again = _assign(client, phone, new, replace=True)

    assert again.status_code == 201, again.text
    assert _on(phone) == ["yuki_kanasiva"]
    assert _tracked() == {"sheep_love33", "yuki_kanasiva"}


def test_an_unknown_account_or_phone_is_not_found_and_the_page_stays_normal(client):
    phone = _phone("Phone 07")
    account = _account(client, "yuki_kanasiva")

    assert _assign(client, phone, 999_999).status_code == 404
    assert _assign(client, 999_999, account).status_code == 404
    assert _on(phone) == []
    assert 'id="ph-pick"' not in client.get("/phones?assign=999999").text
    assert 'id="ph-pick"' not in client.get("/phones").text


def _phoneless(client: TestClient, phone: int, handle: str) -> int:
    account = _account(client, handle)
    assert _assign(client, phone, account).status_code == 201
    device = devices.get_device(phone)
    assert device is not None
    login = device.accounts_of("instagram")[handle].id
    assert client.post(f"/phones/{phone}/logins/{login}/delete").status_code == 200
    return login


def test_a_ghost_account_asks_before_replacing_and_gets_its_folder_once(
    client,
    drive,
    monkeypatch,
):
    phone, other = _phone("Phone 07"), _phone("Phone 08")
    login = _phoneless(client, other, "yuki_kanasiva")
    assert _assign(client, phone, _account(client, "sheep_love33")).status_code == 201
    synced: list[int] = []
    real_folder = phones_service.Phone._make_drive_folder

    def folder(self, login_id, service):
        synced.append(login_id)
        return real_folder(self, login_id, service)

    monkeypatch.setattr(phones_service.Phone, "_make_drive_folder", folder)

    refused = client.put(f"/phones/{phone}/logins/{login}", json={})
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Phone 07 already has @sheep_love33"
    assert _on(phone) == ["sheep_love33"]

    placed = client.put(f"/phones/{phone}/logins/{login}", json={"replace": True})
    again = client.put(f"/phones/{phone}/logins/{login}", json={"replace": True})

    assert (placed.status_code, again.status_code) == (200, 200)
    assert _on(phone) == ["yuki_kanasiva"]
    assert synced == [login]
    assert [x.username for x in devices.phoneless_logins(users.agency_id())] == [
        "sheep_love33",
    ]
    assert len(drive.named("yuki_kanasiva - Anna", ROOT)) == 1


def test_a_ghost_account_placed_half_way_finishes_when_assigned_again(
    client,
    drive,
    monkeypatch,
):
    phone, other = _phone("Phone 07"), _phone("Phone 08")
    login = _phoneless(client, other, "yuki_kanasiva")
    assert _assign(client, phone, _account(client, "sheep_love33")).status_code == 201

    def database_down(*_args, **_kwargs):
        msg = "Database is down"
        raise RuntimeError(msg)

    with monkeypatch.context() as broken:
        broken.setattr(phones_service.store, "remove_login", database_down)
        with pytest.raises(RuntimeError, match="Database is down"):
            client.put(f"/phones/{phone}/logins/{login}", json={"replace": True})
    assert sorted(_on(phone)) == ["sheep_love33", "yuki_kanasiva"]

    again = client.put(f"/phones/{phone}/logins/{login}", json={"replace": True})

    assert again.status_code == 200, again.text
    assert _on(phone) == ["yuki_kanasiva"]
    assert len(drive.named("yuki_kanasiva - Anna", ROOT)) == 1


def test_two_accounts_placed_on_one_phone_at_once_leave_one_and_refuse_the_other(
    client,
    monkeypatch,
):
    phone, other = _phone("Phone 07"), _phone("Phone 08")
    first = _phoneless(client, other, "yuki_kanasiva")
    second = _phoneless(client, other, "sheep_love33")
    real_link = phones_service.store.link_login

    def slow_link(device_id: int, login_id: int, owner: int):
        time.sleep(0.3)
        return real_link(device_id, login_id, owner)

    monkeypatch.setattr(phones_service.store, "link_login", slow_link)

    def placed(login: int) -> int:
        return client.put(f"/phones/{phone}/logins/{login}", json={}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = sorted(pool.map(placed, [first, second]))

    assert answers == [200, 409]
    assert len(_on(phone)) == 1


def test_a_phone_that_cannot_be_locked_refuses_the_account_and_stays_as_it_was(
    client,
    monkeypatch,
):
    phone, other = _phone("Phone 07"), _phone("Phone 08")
    login = _phoneless(client, other, "yuki_kanasiva")

    class _LockOnRedisDown:
        def acquire(self) -> bool:
            raise RedisError

    class _RedisDown:
        def lock(self, *_args, **_kwargs) -> _LockOnRedisDown:
            return _LockOnRedisDown()

    monkeypatch.setattr(lock_module, "get_redis", _RedisDown)

    refused = client.put(f"/phones/{phone}/logins/{login}", json={})

    assert refused.status_code == 503
    assert refused.json()["detail"] == "This phone is being changed: try again"
    assert _on(phone) == []


def test_removing_a_ghost_account_on_accounts_archives_it_and_keeps_its_folder(
    client,
    drive,
):
    phone = _phone("Phone 07")
    login = _phoneless(client, phone, "yuki_kanasiva")
    (folder,) = drive.named("yuki_kanasiva - Anna", ROOT)
    account = next(a.id for a in list_accounts() if a.handle == "yuki_kanasiva")

    assert client.post("/accounts/delete", json={"ids": [account]}).status_code == 200

    assert devices.phoneless_logins(users.agency_id()) == []
    assert [a.id for a in devices.archived_logins()] == [login]
    assert not drive.item(folder).trashed


def test_a_retired_phone_takes_no_account(client):
    phone = _phone("Phone 07")
    devices.retire_device(phone)
    account = _account(client, "yuki_kanasiva")

    r = _assign(client, phone, account)

    assert r.status_code == 409
    assert _on(phone) == []


def test_an_instagram_login_added_on_a_phone_gets_its_folder_at_once(client, drive):
    phone = _phone("Phone 07")

    r = client.post(
        f"/phones/{phone}/logins",
        json={"service": "instagram", "username": "yuki_kanasiva"},
    )

    assert r.status_code == 201, r.text
    assert _tracked() == {"yuki_kanasiva"}
    assert len(drive.named("yuki_kanasiva - Anna", ROOT)) == 1
