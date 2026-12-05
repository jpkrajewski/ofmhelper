# Copyright (C) 2026 jpkrajewski

import re
lazy from pathlib import Path

import requests
lazy from playwright.sync_api import Browser, Response, Route

from ofmhelpers.integrations.ai_providers.kie.constants import kie_constants
from ofmhelpers.integrations.ai_providers.kie.fake import KieFilesHandler
from ofmhelpers.integrations.instagram.fake import cdn_reply
from ofmhelpers.integrations.instagram.models import GLOBAL_CDN_HOST
from ofmhelpers.integrations.snapchat.constants import snapchat_constants
from ofmhelpers.integrations.x.fake import CDN as X_CDN

DEV_ROOT = "DEV - ALL ACCOUNTS"


TIME_ZONE = "Europe/Warsaw"


def connect_google(session: Session, email: str) -> None:
    session.goto("/account")
    session.page.click('#main a[href^="/auth/google/start?link=1"]')
    session.page.fill("#fake-email", email)
    with session.page.expect_navigation():
        session.page.click("button[type=submit]")


def my_root(drive, email: str) -> str:
    (root,) = drive.named(DEV_ROOT, f"mydrive-{email}")
    return root


def log_in(
    browser: Browser,
    base_url: str,
    email: str,
    password: str,
    state: Path,
) -> None:
    context = browser.new_context(base_url=base_url, timezone_id=TIME_ZONE)
    page = context.new_page()
    page.goto("/login")
    page.fill("#email", email)
    page.fill("#password", password)
    with page.expect_navigation():
        page.click("button[type=submit]")
    assert "/login" not in page.url, "login failed -- wrong email or password?"
    context.storage_state(path=state)
    context.close()


_CDN = re.compile(rf"^https://{re.escape(GLOBAL_CDN_HOST)}/")
_FAKE_IMAGES = re.compile(
    rf"^(?:{re.escape(snapchat_constants().cdn)}|{re.escape(X_CDN)})/.+\.jpg$",
)
_KIE_RESULTS = re.compile(rf"^https://{re.escape(kie_constants().result_host)}/")


def _serve_kie_result(route: Route) -> None:
    request = requests.Request("GET", route.request.url).prepare()
    reply = KieFilesHandler()(request, {})
    route.fulfill(
        status=reply.status,
        headers={**reply.headers, "Access-Control-Allow-Origin": "*"},
        body=reply.body,
    )


def _serve_cdn(route: Route) -> None:
    reply = cdn_reply(route.request.url)
    route.fulfill(
        status=reply.status,
        headers={**reply.headers, "Access-Control-Allow-Origin": "*"},
        body=reply.body,
    )


class Session:
    def __init__(self, browser: Browser, base_url: str, state: Path) -> None:
        self.context = browser.new_context(
            base_url=base_url,
            storage_state=state,
            accept_downloads=True,
            timezone_id=TIME_ZONE,
        )
        self.context.tracing.start(screenshots=True, snapshots=True)
        self.context.route(_CDN, _serve_cdn)
        self.context.route(_FAKE_IMAGES, _serve_cdn)
        self.context.route(_KIE_RESULTS, _serve_kie_result)
        self.page = self.context.new_page()
        self.js_errors: list[str] = []
        self.failed_requests: list[str] = []
        self.page.on("pageerror", lambda exc: self.js_errors.append(str(exc)))
        self.page.on(
            "console",
            lambda msg: msg.type == "error" and self.js_errors.append(msg.text),
        )
        self.page.on(
            "requestfailed",
            lambda r: self.failed_requests.append(
                f"{r.method} {r.url}: {r.failure or 'failed'}",
            ),
        )
        self.page.on("response", self._on_response)

    def _on_response(self, response: Response) -> None:
        if response.status >= 400:
            self.failed_requests.append(
                f"{response.request.method} {response.url}: {response.status}",
            )

    def goto(self, path: str) -> int:
        response = self.page.goto(path)
        assert response is not None
        return response.status

    def close(self, trace: Path | None) -> None:
        self.context.tracing.stop(path=trace)
        self.context.close()
