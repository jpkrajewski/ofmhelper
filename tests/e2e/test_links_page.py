# Copyright (C) 2026 jpkrajewski

import pytest
from e2e_session import Session
from playwright.sync_api import expect

from ofmhelpers.db.self_links import store as self_links
from ofmhelpers.db.short_links import store as short_links
from ofmhelpers.db.short_links.catalog import NewLink
from ofmhelpers.db.short_links.schema import PlannedLink
from ofmhelpers.db.tracked_accounts.store import track
from ofmhelpers.integrations.short_links.providers.self_host import SelfProvider

pytestmark = pytest.mark.e2e

VA_ID = 2
HOST = "edit.bridge.test"
OLD = "https://onlyfans.com/dane"
STACKED = "https://www.stacked.com/@dane_walker_johnson"


def _link(slug: str) -> int:
    [link_id] = short_links.add_creating(
        VA_ID,
        "self",
        [
            PlannedLink(
                slug=slug,
                domain=HOST,
                destination=OLD,
                target="onlyfans",
                account_id=None,
                creator="",
            ),
        ],
    )
    made = SelfProvider(str(VA_ID)).create(
        NewLink(slug=slug, domain=HOST, destination=OLD),
    )
    short_links.created(link_id, made)
    return link_id


def test_no_model_sends_one_link_with_no_account(va: Session):
    track("instagram", "dane.one", "Dane", user_id=VA_ID)
    page = va.page
    sent: list[str] = []
    page.route(
        "**/links/generate",
        lambda route: (
            sent.append(route.request.post_data or ""),
            route.fulfill(status=202, json={"count": 1}),
        ),
    )
    assert va.goto("/links") == 200

    page.locator("#links-generate-open").click()

    expect(page.locator("#links-gen-creator")).to_have_value("")
    expect(page.locator(".links-picker")).to_be_hidden()
    page.select_option("#links-gen-creator", "Dane")
    expect(page.locator("#links-gen-accounts label:visible")).to_have_text(
        ["@dane.one"],
    )
    page.select_option("#links-gen-creator", "")
    expect(page.locator(".links-picker")).to_be_hidden()
    page.evaluate(
        "() => { const p = document.getElementById('links-gen-provider');"
        " const bouncy = p.querySelector('option[value=bouncy]');"
        " bouncy.disabled = false; delete bouncy.dataset.room; bouncy.selected = true;"
        " p.dispatchEvent(new Event('change')); }",
    )
    page.fill("#links-gen-destination", "https://onlyfans.com/dane")
    with page.expect_request("**/links/generate"):
        page.locator('#links-generate-form button[type="submit"]').click()
    assert '"account_ids":[]' in sent[0]
    assert '"creator":""' in sent[0]
    assert va.js_errors == []


def test_one_picked_link_gets_a_new_target_from_the_edit_dialog(va: Session):
    self_links.add_domain(HOST, None)
    first = _link("dane")
    second = _link("dane-2")
    page = va.page
    assert va.goto("/links") == 200
    edit = page.locator("#links-bulk-edit")

    page.locator(f"#link-{first} .links-pick").check()
    expect(edit).to_be_visible()
    page.locator(f"#link-{second} .links-pick").check()
    expect(edit).to_be_hidden()
    page.locator(f"#link-{second} .links-pick").uncheck()
    expect(page.locator("#links-bulk")).not_to_contain_text("Turn on 18+")

    edit.click()
    field = page.locator("#links-edit-destination")
    expect(field).to_have_value(OLD)
    field.fill("https://example.com/dane")
    page.locator('#links-edit-form button[type="submit"]').click()
    expect(page.locator("#links-edit-status")).to_contain_text(
        "Not a link to a target page",
    )

    field.fill(STACKED)
    with page.expect_navigation():
        page.locator('#links-edit-form button[type="submit"]').click()

    expect(page.locator(f"#link-{first} td[data-label='Target']")).to_have_text(
        "Stacked",
    )
    bridge = self_links.bridge_target(HOST, "dane")
    assert bridge is not None
    assert bridge.destination == STACKED
    assert va.js_errors == [
        (
            "Failed to load resource: the server responded with a status of 422 "
            "(Unprocessable Content)"
        ),
    ]


def test_a_pending_edit_save_keeps_its_dialog_open_until_it_answers(va: Session):
    self_links.add_domain(HOST, None)
    first = _link("dane")
    page = va.page
    held: list = []

    def hold(route) -> None:
        held.append(route)

    page.route("**/links/destination", hold)
    assert va.goto("/links") == 200
    page.locator(f"#link-{first} .links-pick").check()
    page.locator("#links-bulk-edit").click()
    dialog = page.locator("#links-edit")
    cancel = page.locator("#links-edit-cancel")
    page.locator("#links-edit-destination").fill(STACKED)

    with page.expect_request("**/links/destination"):
        page.locator('#links-edit-form button[type="submit"]').click()
    page.keyboard.press("Escape")

    expect(dialog).to_be_visible()
    expect(cancel).to_be_disabled()
    held[0].fulfill(status=400, json={"detail": "Bridge busy: try again"})
    expect(page.locator("#links-edit-status")).to_contain_text("Bridge busy")
    expect(cancel).to_be_enabled()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    assert va.js_errors == [
        (
            "Failed to load resource: the server responded with a status of 400 "
            "(Bad Request)"
        ),
    ]
