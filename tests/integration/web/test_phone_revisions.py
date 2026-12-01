# Copyright (C) 2026 jpkrajewski

from io import BytesIO
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from signin import make_user, sign_in, sign_in_admin
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from ofmhelpers.db.devices import store as devices
from ofmhelpers.db.devices.models import DeviceFields, LoginFields
from ofmhelpers.db.encrypted import VaultError
from ofmhelpers.db.phone_revisions import store
from ofmhelpers.db.session import session_scope
from ofmhelpers.features.phones import backup
from ofmhelpers.web.main import app

OWNER = "owner@example.com"
OTHER = "other@example.com"
PASSWORD = "s3cret-pass"
CODES = "1111 2222"


@pytest.fixture(autouse=True)
def vault_key(monkeypatch):
    monkeypatch.setenv("OFM_VAULT_KEY", Fernet.generate_key().decode())


@pytest.fixture
def owner() -> int:
    return make_user(OWNER).id


@pytest.fixture
def client(owner) -> TestClient:
    c = TestClient(app)
    sign_in(c, OWNER)
    return c


def _phone(owner: int, label: str = "Phone 01") -> int:
    return devices.add_device(DeviceFields(label=label), owner)


def _login(device_id: int, owner: int, username: str = "danewalker") -> int:
    fields = LoginFields(
        service="instagram",
        username=username,
        password=PASSWORD,
        backup_codes=CODES,
    )
    added = devices.add_login(device_id, fields, owner)
    assert added is not None
    return added.id


def _revisions(owner: int):
    return store.page(owner, 100)


def _labels(owner: int) -> list[str]:
    return sorted(d.label for d in devices.list_devices(owner))


def _usernames(owner: int) -> list[str]:
    return sorted(x.username for d in devices.list_devices(owner) for x in d.logins)


def test_every_kind_of_change_leaves_exactly_one_revision(owner):
    steps = []
    phone = _phone(owner)
    steps.append(len(_revisions(owner)))
    login = _login(phone, owner)
    steps.append(len(_revisions(owner)))
    devices.update_device(phone, DeviceFields(label="Phone 02"), owner)
    steps.append(len(_revisions(owner)))
    devices.update_login(
        login,
        LoginFields(service="instagram", username="renamed"),
        owner,
    )
    steps.append(len(_revisions(owner)))
    devices.retire_device(phone, owner)
    steps.append(len(_revisions(owner)))
    devices.restore_device(phone, owner)
    steps.append(len(_revisions(owner)))
    devices.archive_logins([login], owner)
    steps.append(len(_revisions(owner)))
    devices.restore_login(login, owner)
    steps.append(len(_revisions(owner)))
    devices.remove_login(phone, login, owner)
    steps.append(len(_revisions(owner)))
    devices.delete_device(phone, owner)
    steps.append(len(_revisions(owner)))

    assert steps == list(range(1, 11))
    newest = _revisions(owner)[0]
    assert (newest.phones, newest.accounts) == (0, 1)
    assert "devices DELETE" in newest.change


def test_one_transaction_names_every_table_it_touched_once(owner):
    phone = _phone(owner)
    login = _login(phone, owner)

    with session_scope() as s:
        s.execute(text("UPDATE device_logins SET created_at = created_at"))
        s.execute(text("UPDATE logins SET notes = notes WHERE id = :id"), {"id": login})
        s.execute(text("UPDATE logins SET notes = notes WHERE id = :id"), {"id": login})

    assert _revisions(owner)[0].change == "device_logins UPDATE, logins UPDATE"


def test_a_revision_is_only_its_owners_and_holds_no_plain_secret(owner):
    other = make_user(OTHER).id
    _login(_phone(owner), owner)
    _phone(other, "Their phone")

    with session_scope() as s:
        stored = s.execute(
            text("SELECT snapshot::text FROM phone_revisions WHERE user_id = :u"),
            {"u": owner},
        ).scalars()
        snapshots = "".join(stored)

    assert [r.phones for r in _revisions(other)] == [1]
    assert "Their phone" not in snapshots
    assert "danewalker" in snapshots
    assert PASSWORD not in snapshots
    assert CODES not in snapshots


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE phone_revisions SET change = 'tampered'",
        "UPDATE phone_revisions SET snapshot = '{}'::jsonb",
        "DELETE FROM phone_revisions",
        "TRUNCATE phone_revisions",
    ],
)
def test_the_history_cannot_be_changed_or_deleted(owner, statement):
    _phone(owner)

    with pytest.raises(DBAPIError, match="append-only"), session_scope() as s:
        s.execute(text(statement))

    assert [r.change for r in _revisions(owner)] == ["devices INSERT"]


def _seen(revision: int, owner: int) -> list[tuple[str, list[str]]]:
    found = store.phones(revision, owner)
    assert found is not None
    shown: list[tuple[str, list[str]]] = []
    for device in found.devices:
        usernames: list[str] = [login.username for login in device.logins]
        shown.append((device.label, usernames))
    return shown


def test_a_revision_shows_a_deleted_phone_with_its_accounts_and_changes_nothing(owner):
    phone = _phone(owner)
    _login(phone, owner)
    before = _revisions(owner)[0].id
    devices.delete_device(phone, owner)
    count = len(_revisions(owner))

    seen = _seen(before, owner)
    found = store.phones(before, owner)

    assert seen == [("Phone 01", ["danewalker"])]
    assert found is not None
    login = found.devices[0].logins[0]
    assert (login.has_password, login.has_codes, login.on) == (True, True, ["Phone 01"])
    assert login.password.get_secret_value() == ""
    assert _labels(owner) == []
    assert len(_revisions(owner)) == count


def test_each_revision_shows_its_own_moment(owner):
    first = _phone(owner)
    before = _revisions(owner)[0].id
    second = _phone(owner, "Phone 02")
    _login(second, owner)
    devices.update_device(first, DeviceFields(label="Renamed"), owner)
    after = _revisions(owner)[0].id

    assert _seen(before, owner) == [("Phone 01", [])]
    assert _seen(after, owner) == [("Phone 02", ["danewalker"]), ("Renamed", [])]


def test_nobody_sees_another_persons_revision(owner):
    other = make_user(OTHER).id
    _phone(other, "Theirs")
    revision = _revisions(other)[0].id

    assert store.phones(revision, owner) is None


def test_history_offers_view_only_and_the_view_page_shows_the_old_phones(client, owner):
    phone = _phone(owner)
    _login(phone, owner)
    before = _revisions(owner)[0].id
    devices.delete_device(phone, owner)

    listed = client.get("/phones/revisions").text
    page = client.get(f"/phones/revisions/{before}")
    gone = client.post(f"/phones/revisions/{before}/restoration")

    assert 'id="ph-history-open"' in client.get("/phones").text
    assert listed.count("ph-revision-view") == 2
    assert f'href="/phones/revisions/{before}"' in listed
    assert "Restore" not in listed
    assert "1 phone · 1 account" in listed
    assert page.status_code == 200
    assert "Phone 01" in page.text
    assert "danewalker" in page.text
    assert 'href="/phones"' in page.text
    assert "See current" in page.text
    assert f'data-secrets="/phones/revisions/{before}/logins"' in page.text
    assert f'href="/phones/revisions/{before}/export.xlsx"' in page.text
    assert "ph-login-edit" not in page.text
    assert "ph-add-login" not in page.text
    assert PASSWORD not in page.text
    assert gone.status_code == 404
    assert _labels(owner) == []


def _changed_password(owner: int) -> tuple[int, int]:
    phone = _phone(owner)
    login = _login(phone, owner)
    before = _revisions(owner)[0].id
    devices.update_login(
        login,
        LoginFields(service="instagram", username="danewalker", password="new-pass"),
        owner,
    )
    return before, login


def test_a_revision_reveals_the_password_it_had_then(client, owner):
    before, login = _changed_password(owner)

    old = client.get(f"/phones/revisions/{before}/logins/{login}/secret")
    now = client.get(f"/phones/logins/{login}/secret")

    assert old.status_code == 200
    assert old.headers["cache-control"] == "no-store"
    assert (old.json()["password"], old.json()["backup_codes"]) == (PASSWORD, CODES)
    assert now.json()["password"] == "new-pass"


def test_a_login_not_in_the_revision_or_not_theirs_reveals_nothing(client, owner):
    phone = _phone(owner)
    before = _revisions(owner)[0].id
    login = _login(phone, owner)
    other = make_user(OTHER).id
    theirs = _login(_phone(other, "Theirs"), other, "theirlogin")
    their_revision = _revisions(other)[0].id

    added_later = client.get(f"/phones/revisions/{before}/logins/{login}/secret")
    not_mine = client.get(f"/phones/revisions/{their_revision}/logins/{theirs}/secret")

    assert (added_later.status_code, added_later.json()["detail"]) == (
        404,
        "No such login in this revision",
    )
    assert not_mine.status_code == 404
    assert PASSWORD not in not_mine.text


def test_a_revision_exports_its_phones_with_the_passwords_it_had_then(client, owner):
    before, _ = _changed_password(owner)
    _phone(owner, "Added later")

    r = client.get(f"/phones/revisions/{before}/export.xlsx")

    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"].startswith('attachment; filename="phones-')
    book = load_workbook(BytesIO(r.content), read_only=True)
    cells = {str(c) for row in book["Logins"].iter_rows(values_only=True) for c in row}
    assert {"Phone 01", "danewalker", PASSWORD, CODES} <= cells
    assert "new-pass" not in cells
    assert "Added later" not in cells


def test_a_revision_shows_and_exports_its_accounts_without_phones(client, owner):
    phone = devices.add_device(
        DeviceFields(label="Phone 01", phone_number="+1 555 0100"),
        owner,
    )
    login = _login(phone, owner)
    assert devices.remove_login(phone, login, owner)
    (newest, *_) = _revisions(owner)

    page = client.get(f"/phones/revisions/{newest.id}").text
    book = load_workbook(
        BytesIO(client.get(f"/phones/revisions/{newest.id}/export.xlsx").content),
        read_only=True,
    )

    assert "Accounts without phones (1)" in page
    assert "danewalker" in page
    assert 'href="/phones?place=' not in page
    rows = [row for row in book["Phones"].iter_rows(values_only=True) if row[0]]
    assert ("No phone", "+1 555 0100") in [(row[0], row[1]) for row in rows]


def test_an_admin_viewing_as_the_owner_sees_no_password_of_a_revision(owner):
    before, login = _changed_password(owner)
    admin = TestClient(app)
    sign_in_admin(admin)
    assert admin.post(f"/users/{owner}/viewing", follow_redirects=False).is_redirect

    page = admin.get(f"/phones/revisions/{before}")
    secret = admin.get(f"/phones/revisions/{before}/logins/{login}/secret")
    book = admin.get(f"/phones/revisions/{before}/export.xlsx")

    assert page.status_code == 200
    assert "danewalker" in page.text
    assert "ph-reveal" not in page.text
    assert "ph-copy-all" not in page.text
    assert "export.xlsx" not in page.text
    assert (secret.status_code, book.status_code) == (403, 403)
    assert PASSWORD not in secret.text + book.text


def test_a_login_on_two_phones_shows_on_both_naming_both(owner):
    first = _phone(owner)
    second = _phone(owner, "Phone 02")
    login = _login(first, owner)
    _login(second, owner)
    revision = _revisions(owner)[0].id

    found = store.phones(revision, owner)

    assert found is not None
    on_each: list[tuple[str, int, list[str]]] = [
        (device.label, device.logins[0].id, device.logins[0].on)
        for device in found.devices
    ]
    assert on_each == [
        ("Phone 01", login, ["Phone 01", "Phone 02"]),
        ("Phone 02", login, ["Phone 01", "Phone 02"]),
    ]
    assert found.devices[0].logins[0] is not found.devices[1].logins[0]


def test_a_revision_missing_columns_added_later_still_shows(owner):
    phone = _phone(owner)
    _login(phone, owner)
    with session_scope() as s:
        revision = s.execute(
            text(
                """
                INSERT INTO phone_revisions (user_id, txid, change, snapshot)
                SELECT :o, txid_current(), 'older shape', jsonb_build_object(
                    'devices', (SELECT jsonb_agg(to_jsonb(d) - 'owner' - 'notes'
                        - 'phone_number' - 'custom_model' - 'updated_at')
                        FROM devices d WHERE d.user_id = :o),
                    'logins', (SELECT jsonb_agg(to_jsonb(l) - 'provider' - 'notes'
                        - 'backup_codes') FROM logins l WHERE l.user_id = :o),
                    'device_logins', (SELECT jsonb_agg(to_jsonb(dl))
                        FROM device_logins dl JOIN devices d ON d.id = dl.device_id
                        WHERE d.user_id = :o))
                RETURNING id
                """,
            ),
            {"o": owner},
        ).scalar_one()

    found = store.phones(revision, owner)

    assert found is not None
    (device,) = found.devices
    (login,) = device.logins
    assert (device.owner, device.notes, device.phone_number) == ("", "", "")
    assert (login.username, login.has_password, login.has_codes) == (
        "danewalker",
        True,
        False,
    )


def test_exporting_a_revision_that_is_not_theirs_is_a_404(client):
    other = make_user(OTHER).id
    _login(_phone(other, "Theirs"), other)
    revision = _revisions(other)[0].id

    r = client.get(f"/phones/revisions/{revision}/export.xlsx")

    assert (r.status_code, r.json()["detail"]) == (404, "No such revision")


def test_viewing_a_revision_that_is_not_theirs_is_a_404(client):
    other = make_user(OTHER).id
    _phone(other, "Theirs")
    revision = _revisions(other)[0].id

    r = client.get(f"/phones/revisions/{revision}")

    assert (r.status_code, r.json()["detail"]) == (404, "No such revision")
    assert "Theirs" not in client.get("/phones/revisions").text


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "uploads_root", lambda: tmp_path)
    return tmp_path


def _lose_everything() -> None:
    with session_scope() as s:
        s.execute(text("SET LOCAL session_replication_role = replica"))
        for name in ("device_logins", "logins", "devices", "phone_revisions"):
            s.execute(text(f"DELETE FROM {name}"))  # noqa: S608


def test_the_backup_file_holds_the_whole_history_and_brings_it_back(owner, uploads):
    other = make_user(OTHER).id
    phone = _phone(owner)
    _login(phone, owner)
    devices.update_device(phone, DeviceFields(label="Renamed"), owner)
    _phone(other, "Theirs")
    history = [(r.created_at, r.change) for r in _revisions(owner)]
    with_login = _revisions(owner)[1].created_at

    written = backup.dump()
    content = Path(written.path).read_text(encoding="ascii")
    _lose_everything()
    loaded = backup.load(Path(written.path))
    again = backup.load(Path(written.path))

    assert (written.revisions, written.owners) == (4, 2)
    assert "danewalker" not in content
    assert "Phone 01" not in content
    assert (len(loaded.revisions), again.revisions) == (4, [])
    assert [(r.created_at, r.change) for r in _revisions(owner)] == history
    assert [r.phones for r in _revisions(other)] == [1]
    assert _labels(owner) == []

    back = next(r for r in _revisions(owner) if r.created_at == with_login)

    assert _seen(back.id, owner) == [("Phone 01", ["danewalker"])]
    assert _labels(other) == []


def test_a_file_is_written_only_when_a_phone_changed(owner, uploads):
    phone = _phone(owner)

    first = backup.dump()
    unchanged = backup.dump()
    devices.update_device(phone, DeviceFields(label="Renamed"), owner)
    changed = backup.dump()

    assert (first.revisions, unchanged.path, changed.revisions) == (1, None, 2)
    assert changed.path == first.path
    assert len(backup.read(Path(changed.path)).states) == 2


def test_a_backup_is_unreadable_under_another_key(owner, uploads, monkeypatch):
    _phone(owner)
    written = backup.dump()

    monkeypatch.setenv("OFM_VAULT_KEY", Fernet.generate_key().decode())

    with pytest.raises(VaultError):
        backup.read(Path(written.path))


def test_no_backup_is_written_without_the_vault_key(owner, uploads, monkeypatch):
    _phone(owner)
    monkeypatch.delenv("OFM_VAULT_KEY")

    with pytest.raises(VaultError):
        backup.dump()

    assert list(uploads.rglob("*.json*")) == []


def test_only_the_newest_backups_are_kept(owner, uploads, monkeypatch):
    _phone(owner)
    monkeypatch.setenv("OFM_PHONES_BACKUP_KEEP", "2")
    folder = uploads / "backups" / "phones"
    folder.mkdir(parents=True)
    for day in ("2020-01-01", "2020-01-02", "2020-01-03"):
        (folder / f"phones-{day}.json.enc").write_text("old", encoding="ascii")

    written = backup.dump()

    names = sorted(f.name for f in folder.glob("phones-*"))
    assert names == ["phones-2020-01-03.json.enc", Path(written.path).name]
