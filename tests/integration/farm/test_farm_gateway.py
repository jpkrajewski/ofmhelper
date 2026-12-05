# Copyright (C) 2026 jpkrajewski

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import statistics
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi.testclient import TestClient
from pydantic import SecretStr
from signin import make_user, sign_in
from sqlalchemy import event, text

from ofmhelpers.background import sweeps
from ofmhelpers.config import settings
from ofmhelpers.config.settings import FarmSettings
from ofmhelpers.db.farm_audit.repository import FarmAuditRepository
from ofmhelpers.db.farm_keys.errors import FarmKeyError
from ofmhelpers.db.farm_keys.secret import FarmSecret
from ofmhelpers.db.farm_macs.repository import FarmMacRepository
from ofmhelpers.db.farm_sessions.repository import FarmSessionRepository
from ofmhelpers.db.session import session_scope
from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.schema import Role
from ofmhelpers.features.farm.cleanup import FarmCleanup
from ofmhelpers.features.farm.errors import MacUnreachableError, TicketKeyError
from ofmhelpers.features.farm.gate import _target
from ofmhelpers.features.farm.health import HealthPoller, HttpxMacHttp, MacHttp
from ofmhelpers.features.farm.loop import HealthLoop
from ofmhelpers.features.farm.models import GateRequest
from ofmhelpers.features.farm.schema import HttpReply, MacName
from ofmhelpers.features.farm.ticket import TicketRequest, Tickets
from ofmhelpers.features.farm.transports import WireGuardTransport
from ofmhelpers.web.main import app

pytestmark = pytest.mark.filterwarnings("ignore")

FARM = "farm.test"
MAIN = "https://main.test"
TOKEN = "internal-token-for-tests"
FARM_ORIGIN = f"https://{FARM}"
KEY_SECRET = Fernet.generate_key().decode()
WG_SERVER_KEY = base64.b64encode(os.urandom(32)).decode()


@pytest.fixture(autouse=True)
def farm_env(monkeypatch):
    monkeypatch.setenv("OFM_FARM_HOST", FARM)
    monkeypatch.setenv("OFM_FARM_INTERNAL_TOKEN", TOKEN)
    monkeypatch.setenv("OFM_FARM_KEY_SECRET", KEY_SECRET)
    monkeypatch.setenv("OFM_FARM_WG_SERVER_PUBLIC_KEY", WG_SERVER_KEY)
    monkeypatch.setenv("OFM_FARM_WG_ENDPOINT", "vps.test:51820")
    monkeypatch.setenv("APP_BASE_URL", MAIN)
    app.state.farm.gate.forget_all()
    yield
    app.state.farm.gate.forget_all()


@pytest.fixture
def farm():
    return app.state.farm


@pytest.fixture
def farm_client():
    return TestClient(app, base_url=FARM_ORIGIN, follow_redirects=False)


@pytest.fixture
def main_client():
    return TestClient(app, base_url=MAIN, follow_redirects=False)


@pytest.fixture
def admin_client(main_client):
    sign_in(main_client, "boss@example.com", Role.ADMIN)
    return main_client


def new_key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


def enrol(client, code, public_key=None):
    return client.post(
        "/_farm/enroll",
        json={
            "code": code,
            "name": "Mac",
            "transport": "wireguard",
            "public_key": public_key or new_key(),
            "farm_version": "1.0",
        },
    )


class Enrolled:
    def __init__(self, mac_id, ticket_key, listen_ip):
        self.mac_id = mac_id
        self.ticket_key = ticket_key
        self.listen_ip = listen_ip


@pytest.fixture
def mac(farm, farm_client):
    added = farm.registry.add(MacName(name="Mac one"))
    answer = enrol(farm_client, added.code)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    return Enrolled(body["mac_id"], body["ticket_key"], body["transport"]["listen_ip"])


def admin_cookie(farm, farm_client, mac_id, email="boss@example.com"):
    user = make_user(email, Role.ADMIN)
    url = farm.sessions.handoff_url(user.id, mac_id)
    code = url.split("code=", 1)[1]
    reply = farm_client.get(f"/_farm/handoff?code={code}")
    assert reply.status_code == 302, reply.text
    return reply.cookies.get("__Host-farm") or re.search(
        r"__Host-farm=([^;]+)",
        reply.headers["set-cookie"],
    ).group(1)


def gate(client, cookie=None, uri="/m/mac-01/", method="GET", **extra):
    headers = {
        "X-Internal-Token": TOKEN,
        "X-Original-URI": uri,
        "X-Original-Method": method,
        "X-Real-IP": "203.0.113.9",
    }
    headers.update(extra)
    if cookie is not None:
        headers["Cookie"] = f"__Host-farm={cookie}"
    return client.get("/internal/farm/auth", headers=headers)


def claims_of(ticket, key):
    header, payload, signature = ticket.split(".")
    raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    expected = hmac.new(raw, f"{header}.{payload}".encode(), hashlib.sha256).digest()
    given = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    assert hmac.compare_digest(expected, given)
    head = json.loads(base64.urlsafe_b64decode(header + "=" * (-len(header) % 4)))
    body = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return head, body


def test_admin_adds_renames_and_revokes_a_mac(admin_client):
    origin = {"Origin": MAIN}

    added = admin_client.post(
        "/admin/farm/macs",
        data={"name": "Studio"},
        headers=origin,
    )
    assert added.status_code == 201
    assert f"./remote.sh join https://{FARM} " in added.text
    page = admin_client.get("/admin/farm")
    assert "Studio" in page.text
    assert "mac-01" in page.text

    renamed = admin_client.post(
        "/admin/farm/macs/mac-01/name",
        data={"name": "Loft"},
        headers=origin,
    )
    assert renamed.status_code == 303
    assert "Loft" in admin_client.get("/admin/farm").text

    revoked = admin_client.post("/admin/farm/macs/mac-01/revoke", headers=origin)
    assert revoked.status_code == 303
    assert "Revoked" in admin_client.get("/admin/farm").text


@pytest.mark.parametrize("origin", [None, "https://evil.test", FARM_ORIGIN])
def test_admin_writes_need_the_main_origin(admin_client, origin):
    headers = {} if origin is None else {"Origin": origin}

    refused = admin_client.post("/admin/farm/macs", data={"name": "X"}, headers=headers)

    assert refused.status_code == 403
    assert FarmMacRepository(FarmSecret()).listed() == []


def test_a_user_who_is_not_admin_cannot_open_the_page(main_client):
    sign_in(main_client, "plain@example.com", Role.USER)

    assert main_client.get("/admin/farm").status_code == 403


def test_enrolment_answer_has_the_contract_shape(farm, farm_client):
    added = farm.registry.add(MacName(name="Mac one"))
    key = new_key()

    answer = enrol(farm_client, added.code, key)

    assert answer.status_code == 200
    body = answer.json()
    assert body["mac_id"] == "mac-01"
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", body["ticket_key"])
    assert body["gateway"] == FARM_ORIGIN
    wire = body["transport"]
    assert wire["kind"] == "wireguard"
    assert wire["listen_ip"] == "10.77.0.2"
    assert wire["address"] == "10.77.0.2/32"
    assert wire["allowed_ips"] == "10.77.0.1/32"
    assert wire["server_public_key"] == WG_SERVER_KEY
    assert len(wire["server_public_key"]) == 44
    assert wire["endpoint"] == "vps.test:51820"
    assert isinstance(wire["keepalive"], int)


def test_a_code_works_once(farm, farm_client):
    added = farm.registry.add(MacName(name="Mac one"))

    assert enrol(farm_client, added.code).status_code == 200
    assert enrol(farm_client, added.code).status_code == 403


def test_an_expired_code_is_refused(farm, farm_client):
    added = farm.registry.add(MacName(name="Mac one"))
    with session_scope() as s:
        s.execute(
            text("UPDATE farm_enroll_codes SET expires_at = :gone"),
            {"gone": datetime.now(UTC) - timedelta(hours=2)},
        )

    assert enrol(farm_client, added.code).status_code == 403


def test_an_unknown_code_and_a_bad_key_are_refused(farm, farm_client):
    added = farm.registry.add(MacName(name="Mac one"))

    assert enrol(farm_client, "x" * 40).status_code == 403
    assert enrol(farm_client, added.code, "not-a-key").status_code == 403
    assert enrol(farm_client, added.code).status_code == 200


def test_enrolment_is_rate_limited(monkeypatch, farm_client):
    monkeypatch.setenv("OFM_FARM_ENROL_PER_MINUTE", "3")

    codes = [enrol(farm_client, "y" * 40).status_code for _ in range(5)]

    assert codes[:3] == [403, 403, 403]
    assert codes[3:] == [429, 429]


def test_enrolment_from_a_browser_origin_is_refused(farm, farm_client):
    added = farm.registry.add(MacName(name="Mac one"))

    refused = farm_client.post(
        "/_farm/enroll",
        json={
            "code": added.code,
            "transport": "wireguard",
            "public_key": new_key(),
        },
        headers={"Origin": "https://evil.test"},
    )

    assert refused.status_code == 403


def test_handoff_sets_the_host_cookie(farm, farm_client, mac):
    user = make_user("boss@example.com", Role.ADMIN)
    url = farm.sessions.handoff_url(user.id, mac.mac_id)
    code = url.split("code=", 1)[1]

    reply = farm_client.get(f"/_farm/handoff?code={code}")

    assert reply.status_code == 302
    assert reply.headers["location"] == "/m/mac-01/"
    cookie = reply.headers["set-cookie"]
    assert cookie.startswith("__Host-farm=")
    lowered = cookie.lower()
    assert "secure" in lowered
    assert "httponly" in lowered
    assert "samesite=strict" in lowered
    assert "path=/" in lowered
    assert "domain" not in lowered
    assert farm_client.get(f"/_farm/handoff?code={code}").status_code == 403


def test_the_open_button_hands_off_to_the_farm_host(admin_client, mac):
    reply = admin_client.get("/admin/farm/open/mac-01")

    assert reply.status_code == 302
    assert reply.headers["location"].startswith(f"https://{FARM}/_farm/handoff?code=")


def test_a_non_admin_gets_no_farm_session(farm, farm_client, mac):
    user = make_user("plain@example.com", Role.USER)
    url = farm.sessions.handoff_url(user.id, mac.mac_id)

    reply = farm_client.get(f"/_farm/handoff?code={url.split('code=', 1)[1]}")

    assert reply.status_code == 403
    assert "set-cookie" not in reply.headers


def test_the_gate_lets_a_valid_session_through_with_a_ticket(
    farm,
    farm_client,
    main_client,
    mac,
):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    reply = gate(main_client, cookie, uri="/m/mac-01/api/phones?x=1")

    assert reply.status_code == 200
    assert reply.headers["X-Farm-Upstream"] == "farm_mac_01"
    assert reply.headers["X-Farm-User"] == "boss%40example.com"
    head, body = claims_of(reply.headers["X-Farm-Ticket"], mac.ticket_key)
    assert head == {"alg": "HS256", "typ": "JWT", "kid": "mac-01"}
    assert sorted(body) == sorted(
        [
            "iss",
            "aud",
            "sub",
            "name",
            "role",
            "models",
            "iat",
            "exp",
            "jti",
            "htm",
            "htu",
            "sid",
            "ip",
        ],
    )
    assert body["iss"] == "farm-gateway"
    assert body["aud"] == "mac-01"
    assert body["sub"] == "boss@example.com"
    assert body["role"] == "admin"
    assert body["htm"] == "GET"
    assert body["htu"] == "/api/phones"
    assert body["ip"] == "203.0.113.9"
    assert body["exp"] - body["iat"] == 60
    assert body["models"] == ["*"]
    assert len(body["jti"]) >= 16


def test_the_ticket_path_is_the_normalized_path(farm, farm_client, main_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    reply = gate(main_client, cookie, uri="/m/mac-01//api//phones")

    _, body = claims_of(reply.headers["X-Farm-Ticket"], mac.ticket_key)
    assert body["htu"] == "/api/phones"


def test_the_gate_refuses_without_a_session(main_client, mac):
    assert gate(main_client).status_code == 401
    assert gate(main_client, "not-a-session").status_code == 401


def test_the_gate_refuses_a_non_admin(farm, farm_client, main_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id, "demoted@example.com")
    assert gate(main_client, cookie).status_code == 200
    user = make_user("demoted@example.com", Role.USER)
    assert user.role == Role.USER
    farm.gate.forget_all()

    assert gate(main_client, cookie).status_code == 403


def test_the_gate_refuses_a_revoked_mac_at_once(farm, farm_client, main_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    assert gate(main_client, cookie).status_code == 200

    farm.registry.revoke(mac.mac_id)

    assert gate(main_client, cookie).status_code == 403


def test_the_gate_refuses_an_unknown_mac(farm, farm_client, main_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    assert gate(main_client, cookie, uri="/m/mac-77/").status_code == 403


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_a_write_needs_the_farm_origin(farm, farm_client, main_client, mac, method):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    assert gate(main_client, cookie, method=method).status_code == 403
    bad = gate(main_client, cookie, method=method, Origin="https://evil.test")
    assert bad.status_code == 403
    good = gate(main_client, cookie, method=method, Origin=FARM_ORIGIN)
    assert good.status_code == 200
    _, body = claims_of(good.headers["X-Farm-Ticket"], mac.ticket_key)
    assert body["htm"] == method


def test_a_websocket_needs_the_farm_origin(farm, farm_client, main_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    assert gate(main_client, cookie, Upgrade="websocket").status_code == 403
    bad = gate(main_client, cookie, Upgrade="websocket", Origin="https://evil.test")
    assert bad.status_code == 403
    good = gate(main_client, cookie, Upgrade="websocket", Origin=FARM_ORIGIN)
    assert good.status_code == 200


@pytest.mark.parametrize(
    "uri",
    [
        "/other",
        "/m/",
        "/m/mac-01/../../etc/passwd",
        "/m/mac-01/%2e%2e/x",
        "/m/mac-01/a%5c..%5cb",
        "/m/MAC-01/",
        "",
    ],
)
def test_the_gate_refuses_a_bad_path(farm, farm_client, main_client, mac, uri):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    assert gate(main_client, cookie, uri=uri).status_code == 403


def test_the_gate_needs_the_internal_token(farm, farm_client, main_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    missing = main_client.get(
        "/internal/farm/auth",
        headers={"X-Original-URI": "/m/mac-01/", "Cookie": f"__Host-farm={cookie}"},
    )
    wrong = gate(main_client, cookie, **{"X-Internal-Token": "nope"})

    assert missing.status_code == 403
    assert wrong.status_code == 403


def test_the_gate_answers_only_200_401_403(farm, farm_client, main_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    seen = {
        gate(main_client, cookie).status_code,
        gate(main_client).status_code,
        gate(main_client, cookie, uri="/x").status_code,
        gate(main_client, cookie, method="POST").status_code,
    }

    assert seen <= {200, 401, 403}


def test_the_hot_path_needs_no_database_and_is_fast(
    farm,
    farm_client,
    mac,
    monkeypatch,
):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    request = GateRequest(
        original_uri="/m/mac-01/api/phones",
        method="GET",
        session_cookie=cookie,
        origin=None,
        upgrade=None,
        client_address="203.0.113.9",
    )
    assert farm.gate.check(request).status == 200

    def boom(*args, **kwargs):
        msg = "the hot path touched the database"
        raise AssertionError(msg)

    monkeypatch.setattr(FarmSessionRepository, "get", boom)
    monkeypatch.setattr(FarmSessionRepository, "touch", boom)
    monkeypatch.setattr(FarmMacRepository, "gate", boom)
    monkeypatch.setattr("ofmhelpers.db.users.store.get_user", boom)
    timings = []
    for _ in range(200):
        started = time.perf_counter()
        answer = farm.gate.check(request)
        timings.append((time.perf_counter() - started) * 1000)
        assert answer.status == 200

    assert statistics.median(timings) < 5
    assert max(timings) < 50


def test_the_state_route_lists_macs_for_the_sync(farm, main_client, mac):
    farm.registry.add(MacName(name="Pending one"))

    reply = main_client.get("/internal/farm/state", headers={"X-Internal-Token": TOKEN})

    assert reply.status_code == 200
    macs = reply.json()["macs"]
    assert len(macs) == 1
    assert set(macs[0]) == {"id", "seq", "status", "revision", "upstream", "public_key"}
    assert macs[0]["id"] == "mac-01"
    assert macs[0]["seq"] == 1
    assert macs[0]["upstream"] == "10.77.0.2:8789"
    assert macs[0]["status"] == "active"
    assert macs[0]["public_key"] is not None
    assert main_client.get("/internal/farm/state").status_code == 403


def test_the_farm_host_serves_only_its_own_paths(farm_client, mac):
    for path in ["/m/mac-01/", "/admin/farm", "/users", "/x"]:
        assert farm_client.get(path).status_code == 404, path
    assert farm_client.get("/").status_code == 302
    assert farm_client.get("/").headers["location"] == "/login"
    login = farm_client.get("/login")
    assert login.status_code == 302
    assert login.headers["location"] == f"{MAIN}/login?next=/admin/farm"


def test_the_portal_lists_the_macs_for_an_admin(farm, farm_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    page = farm_client.get("/", headers={"Cookie": f"__Host-farm={cookie}"})

    assert page.status_code == 200
    assert "/m/mac-01/" in page.text


def test_logout_ends_the_session(farm, farm_client, main_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    headers = {"Cookie": f"__Host-farm={cookie}"}

    assert farm_client.post("/logout", headers=headers).status_code == 403
    bad = farm_client.post(
        "/logout",
        headers={**headers, "Origin": "https://evil.test"},
    )
    assert bad.status_code == 403
    done = farm_client.post("/logout", headers={**headers, "Origin": FARM_ORIGIN})
    assert done.status_code == 204

    assert gate(main_client, cookie).status_code == 401


class FakeHttp(MacHttp):
    def __init__(self, reply=None, error=None):
        self.reply = reply
        self.error = error
        self.calls = []

    def get(self, url, ticket, timeout_s):
        self.calls.append((url, ticket, timeout_s))
        if self.error is not None:
            raise self.error
        return self.reply


def poller(http):
    return HealthPoller(
        macs=FarmMacRepository(FarmSecret()),
        transport=WireGuardTransport(),
        tickets=Tickets(),
        http=http,
    )


def test_the_poller_marks_a_mac_online(farm, mac):
    http = FakeHttp(reply=HttpReply(status=200, body=b'{"ok":true,"iphones":7}'))

    assert poller(http).poll_all() == 1

    view = farm.registry.views()[0]
    assert view.online is True
    assert view.iphones == 7
    url, ticket, _ = http.calls[0]
    assert url == "http://10.77.0.2:8789/health"
    _, body = claims_of(ticket, mac.ticket_key)
    assert body["role"] == "monitor"
    assert body["htm"] == "GET"
    assert body["htu"] == "/health"


def test_the_poller_marks_a_mac_offline(farm, mac):
    error = MacUnreachableError("connection refused")

    poller(FakeHttp(error=error)).poll_all()

    view = farm.registry.views()[0]
    assert view.online is False
    assert view.mac.health is not None
    assert view.mac.health.ok is False
    assert "refused" in view.mac.health.error


def test_the_poller_marks_a_failing_answer_offline(farm, mac):
    poller(FakeHttp(reply=HttpReply(status=503, body=b"x"))).poll_all()
    poller(FakeHttp(reply=HttpReply(status=200, body=b"<html>"))).poll_all()

    assert farm.registry.views()[0].online is False


def test_a_mac_stays_online_only_while_seen_lately(farm, mac):
    poller(FakeHttp(reply=HttpReply(status=200, body=b'{"ok":true}'))).poll_all()
    with session_scope() as s:
        s.execute(
            text("UPDATE farm_macs SET last_seen_at = :old"),
            {"old": datetime.now(UTC) - timedelta(minutes=10)},
        )

    assert farm.registry.views()[0].online is False


def test_the_ticket_key_is_not_readable_with_the_vault_key(mac, monkeypatch):
    with session_scope() as s:
        stored = s.execute(text("SELECT ticket_key FROM farm_macs")).scalar_one()
    assert mac.ticket_key not in stored

    vault = Fernet(settings.vault.key_list()[0])
    with pytest.raises(InvalidToken):
        vault.decrypt(stored.encode())
    plain = Fernet(KEY_SECRET).decrypt(stored.encode()).decode()
    assert plain == mac.ticket_key


def test_without_the_farm_secret_no_ticket_key_is_readable(mac, monkeypatch):
    monkeypatch.delenv("OFM_FARM_KEY_SECRET")
    monkeypatch.setenv("OFM_FARM_HOST", "")
    app.state.farm.gate.forget_all()

    with pytest.raises(FarmKeyError):
        FarmMacRepository(FarmSecret()).gate(mac.mac_id)


def test_no_secret_reaches_the_logs(farm, farm_client, main_client, mac, caplog):
    with caplog.at_level(logging.DEBUG):
        added = farm.registry.add(MacName(name="Second"))
        enrol(farm_client, added.code)
        enrol(farm_client, "z" * 40)
        cookie = admin_cookie(farm, farm_client, mac.mac_id)
        ticket = gate(main_client, cookie).headers["X-Farm-Ticket"]
        gate(main_client, cookie, method="POST", Origin="https://evil.test")
        gate(main_client, "bad-cookie")
        poller(FakeHttp(error=MacUnreachableError("down"))).poll_all()
        farm_client.post("/logout", headers={"Cookie": f"__Host-farm={cookie}"})

    secrets = [added.code, cookie, ticket, mac.ticket_key, TOKEN, KEY_SECRET]
    for secret in secrets:
        assert secret not in caplog.text
    assert ticket.split(".")[2] not in caplog.text


def test_the_audit_records_writes_and_sockets_not_reads(
    farm,
    farm_client,
    main_client,
    mac,
):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    gate(main_client, cookie)
    gate(main_client, cookie, method="POST", uri="/m/mac-01/api/x", Origin=FARM_ORIGIN)
    gate(main_client, cookie, Upgrade="websocket", Origin=FARM_ORIGIN)

    with session_scope() as s:
        rows = s.execute(
            text("SELECT method, path, websocket FROM farm_audit ORDER BY id"),
        ).all()

    assert [tuple(row) for row in rows] == [
        ("POST", "/api/x", False),
        ("GET", "/", True),
    ]


def test_internal_paths_reach_the_main_app_on_the_farm_host(farm, farm_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    headers = {
        "X-Internal-Token": TOKEN,
        "X-Original-URI": "/m/mac-01/",
        "X-Original-Method": "GET",
        "X-Real-IP": "203.0.113.9",
    }

    ok = farm_client.get(
        "/internal/farm/auth",
        headers={**headers, "Cookie": f"__Host-farm={cookie}"},
    )
    fresh = TestClient(app, base_url=FARM_ORIGIN, follow_redirects=False)
    anonymous = fresh.get("/internal/farm/auth", headers=headers)
    no_token = farm_client.get("/internal/farm/auth")
    state = farm_client.get("/internal/farm/state", headers=headers)

    assert ok.status_code == 200
    assert anonymous.status_code == 401
    assert no_token.status_code == 403
    assert state.status_code == 200


def test_session_and_code_hashes_are_keyed(farm, farm_client, mac):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    with session_scope() as s:
        stored = s.execute(text("SELECT id_hash FROM farm_sessions")).scalar_one()
        handoffs = s.execute(text("SELECT code_hash FROM farm_handoffs")).scalars()
        spent = list(handoffs)

    plain = hashlib.sha256(cookie.encode()).hexdigest()
    assert stored != plain
    assert stored == FarmSecret().digest(cookie)
    assert plain not in spent


def test_a_changed_public_key_drops_the_mac_from_state_and_gate(
    farm,
    farm_client,
    main_client,
    mac,
):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    assert gate(main_client, cookie).status_code == 200

    with session_scope() as s:
        s.execute(text("UPDATE farm_macs SET public_key = :key"), {"key": new_key()})
    farm.gate.forget_all()

    assert gate(main_client, cookie).status_code == 403
    state = main_client.get("/internal/farm/state", headers={"X-Internal-Token": TOKEN})
    assert state.json() == {"macs": []}


def test_a_status_flipped_in_the_database_is_not_trusted(
    farm,
    farm_client,
    main_client,
    mac,
):
    farm.registry.revoke(mac.mac_id)
    with session_scope() as s:
        s.execute(text("UPDATE farm_macs SET status = 'active'"))
    farm.gate.forget_all()
    cookie = admin_cookie_for_existing(farm, farm_client, mac.mac_id)

    assert cookie is None
    state = main_client.get("/internal/farm/state", headers={"X-Internal-Token": TOKEN})
    assert state.json() == {"macs": []}


def admin_cookie_for_existing(farm, farm_client, mac_id):
    user = make_user("boss@example.com", Role.ADMIN)
    with pytest.raises(Exception, match="No such active Mac"):
        farm.sessions.handoff_url(user.id, mac_id)


def test_view_as_cannot_reach_the_farm_pages(admin_client, mac):
    target = make_user("viewed@example.com", Role.USER)
    assert admin_client.post(
        f"/users/{target.id}/viewing",
        follow_redirects=False,
    ).is_redirect

    assert admin_client.get("/admin/farm").status_code == 403
    assert admin_client.get("/admin/farm/open/mac-01").status_code == 403


def test_a_farm_session_dies_when_the_main_sessions_end(
    farm,
    farm_client,
    main_client,
    mac,
):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    assert gate(main_client, cookie).status_code == 200
    user = users.by_email("boss@example.com")

    time.sleep(1.1)
    users.end_sessions(user.id)
    farm.gate.forget_all()

    assert gate(main_client, cookie).status_code == 401


def test_a_farm_session_dies_when_the_password_changes(
    farm,
    farm_client,
    main_client,
    mac,
):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)
    assert gate(main_client, cookie).status_code == 200

    with session_scope() as s:
        s.execute(text("UPDATE users SET password_hash = 'changed' || id"))
    farm.gate.forget_all()

    assert gate(main_client, cookie).status_code == 401


def test_a_wireguard_key_must_be_exactly_32_bytes_and_one_line():
    transport = WireGuardTransport()
    good = new_key()

    assert transport.valid_key(good)
    assert not transport.valid_key(good + "\n")
    assert not transport.valid_key(good[:-1] + "!")
    assert not transport.valid_key(base64.b64encode(os.urandom(31)).decode())
    assert not transport.valid_key(None)


def test_a_mac_uri_with_a_trailing_newline_is_not_a_target():
    assert _target("/m/mac-01/\n") is not None
    assert _target("/m/mac-01\n") is None
    assert _target("/m/mac-01/../x") is None


def test_a_health_answer_over_64_kb_is_refused(farm, mac):
    big = b"x" * (65536 + 10)
    client = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, content=big)),
    )

    health = poller(HttpxMacHttp(client)).poll_all()

    assert health == 1
    row = FarmMacRepository(FarmSecret()).get(mac.mac_id)
    assert row.health.ok is False
    assert "larger than" in row.health.error


def test_a_health_answer_under_the_cap_is_read(farm, mac):
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"ok": True, "iphones": 3}),
        ),
    )

    poller(HttpxMacHttp(client)).poll_all()

    assert FarmMacRepository(FarmSecret()).get(mac.mac_id).health.iphones == 3


def test_the_farm_settings_refuse_a_half_set_host():
    with pytest.raises(ValueError, match="OFM_FARM_KEY_SECRET"):
        FarmSettings(OFM_FARM_HOST="farm.test", OFM_FARM_KEY_SECRET=None)


@pytest.mark.parametrize("endpoint", ["203.0.113.5:51820", "vps.test", "vps.test:x"])
def test_the_wireguard_endpoint_must_be_a_dns_name_and_port(endpoint):
    with pytest.raises(ValueError, match="OFM_FARM_WG_ENDPOINT"):
        FarmSettings(OFM_FARM_WG_ENDPOINT=endpoint)


def test_the_farm_host_sends_frame_blocking_headers(farm_client):
    reply = farm_client.get("/login")

    assert reply.headers["X-Frame-Options"] == "DENY"
    assert reply.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in reply.headers["Content-Security-Policy"]


def test_a_ticket_key_of_the_wrong_length_is_refused(farm):
    request = TicketRequest(
        mac_id="mac-01",
        key=SecretStr("c2hvcnQ"),
        method="GET",
        path="/",
        now=datetime.now(UTC),
    )

    with pytest.raises(TicketKeyError):
        Tickets().monitor(request)


class CountingCleanup(FarmCleanup):
    runs = 0

    def run(self):
        CountingCleanup.runs += 1
        return super().run()


def test_the_health_loop_cleans_up_once_per_interval(farm, farm_client, mac):
    user = make_user("boss@example.com", Role.ADMIN)
    url = farm.sessions.handoff_url(user.id, mac.mac_id)
    old = datetime.now(UTC) - timedelta(days=200)
    with session_scope() as s:
        s.execute(
            text(
                "INSERT INTO farm_audit (user_email, mac_id, method, path,"
                " client_address, websocket, happened_at)"
                " VALUES ('a@b.c', 'mac-01', 'POST', '/x', '1.1.1.1', false, :old)",
            ),
            {"old": old},
        )
        s.execute(
            text("UPDATE farm_handoffs SET expires_at = :old"),
            {"old": old},
        )
    CountingCleanup.runs = 0
    loop = HealthLoop(
        poller(FakeHttp(reply=HttpReply(status=200, body=b'{"ok":true}'))),
        build_cleanup_for(CountingCleanup),
    )

    loop.round()
    loop.round()

    assert CountingCleanup.runs == 1
    with session_scope() as s:
        audit = s.execute(text("SELECT count(*) FROM farm_audit")).scalar_one()
        handoffs = s.execute(text("SELECT count(*) FROM farm_handoffs")).scalar_one()
    assert audit == 0
    assert handoffs == 0
    assert url


def build_cleanup_for(kind):
    return kind(
        macs=FarmMacRepository(FarmSecret()),
        sessions=FarmSessionRepository(),
        audit=FarmAuditRepository(),
    )


def test_the_farm_cleanup_is_no_longer_a_sweep():
    assert "farm cleanup" not in [sweep.name for sweep in sweeps.sweeps()]


def test_revisions_rise_with_every_signed_change_and_revoke_wipes_the_key(
    farm,
    farm_client,
    main_client,
    mac,
):
    repo = FarmMacRepository(FarmSecret())
    assert repo.get(mac.mac_id).revision == 1
    assert repo.get(mac.mac_id).public_key is not None

    farm.registry.revoke(mac.mac_id)

    revoked = repo.get(mac.mac_id)
    assert revoked.revision == 2
    assert revoked.public_key is None
    state = main_client.get("/internal/farm/state", headers={"X-Internal-Token": TOKEN})
    assert state.json()["macs"][0]["revision"] == 2
    assert state.json()["macs"][0]["status"] == "revoked"


def test_revoke_works_on_a_tampered_row_and_signs_the_result(farm, mac):
    repo = FarmMacRepository(FarmSecret())
    with session_scope() as s:
        s.execute(text("UPDATE farm_macs SET public_key = :key"), {"key": new_key()})
    assert repo.get(mac.mac_id) is None

    farm.registry.revoke(mac.mac_id)

    after = repo.get(mac.mac_id)
    assert after.status == "revoked"
    assert after.public_key is None


def test_a_tampered_row_shows_on_the_page_with_a_revoke_button(admin_client, mac):
    with session_scope() as s:
        s.execute(text("UPDATE farm_macs SET public_key = :key"), {"key": new_key()})

    page = admin_client.get("/admin/farm")

    assert "Tampered (ignored)" in page.text
    assert "/admin/farm/macs/mac-01/revoke" in page.text
    assert "/admin/farm/open/mac-01" not in page.text
    revoked = admin_client.post(
        "/admin/farm/macs/mac-01/revoke",
        headers={"Origin": MAIN},
    )
    assert revoked.status_code == 303
    again = admin_client.get("/admin/farm")
    assert "Tampered" not in again.text
    assert "Revoked" in again.text


def test_listing_and_polling_read_the_database_once(farm, farm_client, mac):
    for number in range(2):
        added = farm.registry.add(MacName(name=f"Extra {number}"))
        assert enrol(farm_client, added.code).status_code == 200
    seen = []
    with session_scope() as s:
        engine = s.get_bind()

    def count(*args):
        seen.append(args[2])

    event.listen(engine, "before_cursor_execute", count)
    try:
        repo = FarmMacRepository(FarmSecret())
        assert len(repo.listed()) == 3
        listed_queries = len(seen)
        seen.clear()
        assert len(repo.pollable()) == 3
        pollable_queries = len(seen)
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert listed_queries == 1
    assert pollable_queries == 1


def test_an_audited_write_leaves_one_log_line_without_secrets(
    farm,
    farm_client,
    main_client,
    mac,
    caplog,
):
    cookie = admin_cookie(farm, farm_client, mac.mac_id)

    with caplog.at_level(logging.INFO):
        reply = gate(
            main_client,
            cookie,
            method="POST",
            uri="/m/mac-01/api/x?token=abc",
            Origin=FARM_ORIGIN,
        )

    lines = [line for line in caplog.messages if line.startswith("farm: audit user")]
    assert len(lines) == 1
    assert "mac-01 /api/x" in lines[0]
    assert "token=abc" not in lines[0]
    assert cookie not in caplog.text
    assert reply.headers["X-Farm-Ticket"] not in caplog.text


class SlowStream(httpx.SyncByteStream):
    def __iter__(self):
        for _ in range(100):
            time.sleep(0.05)
            yield b"x"


def test_a_mac_that_trickles_its_answer_is_cut_at_the_deadline():
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, stream=SlowStream()),
        ),
    )
    started = time.monotonic()

    with pytest.raises(MacUnreachableError, match="took longer"):
        HttpxMacHttp(client).get("http://10.77.0.2:8789/health", "ticket", 0.3)

    assert time.monotonic() - started < 2


@pytest.mark.parametrize("endpoint", ["vps.test:0", "vps.test:99999"])
def test_the_wireguard_port_must_be_in_range(endpoint):
    with pytest.raises(ValueError, match="OFM_FARM_WG_ENDPOINT"):
        FarmSettings(OFM_FARM_WG_ENDPOINT=endpoint)


def test_a_mac_id_with_a_newline_is_refused_on_the_admin_route(admin_client, mac):
    reply = admin_client.post(
        "/admin/farm/macs/mac-01%0A/revoke",
        headers={"Origin": MAIN},
    )

    assert reply.status_code in {404, 422}
