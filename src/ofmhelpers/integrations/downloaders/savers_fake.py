# Copyright (C) 2026 jpkrajewski

import urllib.parse
from typing import TYPE_CHECKING, override
from urllib.parse import parse_qs, urlsplit
lazy from collections.abc import Mapping

if TYPE_CHECKING:
    import requests

from ofmhelpers.integrations.downloaders.constants import downloaders_constants
from ofmhelpers.integrations.outbound import FakeHandler, FakeReply, FakeRoute
from ofmhelpers.media import fake_media

_K_TOKEN = "ab" * 32


def _pack(js: str) -> str:
    out = []
    for ch in urllib.parse.quote(js, safe=""):
        value = ord(ch) + downloaders_constants().offset
        block = ""
        while value > 0:
            block = (
                downloaders_constants().charset[value % downloaders_constants().radix]
                + block
            )
            value //= downloaders_constants().radix
        delimiter = downloaders_constants().charset[downloaders_constants().radix]
        out.append(block + delimiter)
    return "".join(out)


def _items(url: str) -> list[str]:
    segments = []
    for part in urlsplit(url).path.split("/"):
        if part:
            segments.append(part)
    shortcode = segments[-1] if segments else "post"
    if downloaders_constants().carousel in url:
        items_2: list[str] = []
        for index in range(1, 13):
            items_2.append(f"fake-{shortcode}-{index}.jpg")
        return items_2
    if "/p/" in url:
        return [f"fake-{shortcode}-1.jpg", f"fake-{shortcode}-2.jpg"]
    return [f"fake-{shortcode}-1.mp4"]


def _result_html(url: str, host: str) -> str:
    brand = "SaveInsta" if "saveinta" in host else "SnapReels"
    items = _items(url)
    lis = []
    for token in items:
        ext = token.rsplit(".", 1)[-1]
        thumb = f"https://i.snapcdn.app/photo?token={token}"
        lis.append(
            '<li><div class="download-items">'
            f'<div class="download-items__thumb"><img src="{thumb}" alt="{brand}">'
            '<span class="format-icon"><i class="icon icon-dlvideo"></i></span></div>'
            '<div class="download-items__btn">'
            f'<a href="https://dl.snapcdn.app/get?token={token}">Download</a>'
            f"<span>{ext}</span></div></div></li>",
        )
    return '<div id="ig_page"><ul class="download-box">' + "".join(lis) + "</ul></div>"


def _ajax_search(host: str, body: bytes | str) -> FakeReply:
    raw = body.decode() if isinstance(body, bytes) else (body or "")
    fields = parse_qs(raw)
    url = fields.get("q", [""])[0]
    if downloaders_constants().savers_fake_fail in url:
        return FakeReply.json_body(
            {"status": "fail", "mess": "No data found. Please try again!"},
        )
    html = _result_html(url, host)
    if "saveinta" in host:
        escaped = html.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "")
        expiry = downloaders_constants().k_expiry_check
        js = (
            f"if ((Math.round(+new Date() / 1000)) < {expiry}){{\n"
            f"if (window.location.hostname === '{host}'){{\n"
            'document.getElementById("search-result").innerHTML = "'
            f'{escaped}";}}\n}}'
        )
        packed = _pack(js)
        data = downloaders_constants().prelude + downloaders_constants().eval.replace(
            "__PACKED__",
            packed,
        ).replace(
            "__CHARSET__",
            downloaders_constants().charset,
        ).replace("__OFFSET__", str(downloaders_constants().offset)).replace(
            "__RADIX__",
            str(downloaders_constants().radix),
        )
        return FakeReply.json_body(
            {"status": "ok", "p": "instagram", "v": "v2", "data": data},
        )
    return FakeReply.json_body({"status": "ok", "p": "instagram", "data": html})


def _dl(query: str) -> FakeReply:
    token = parse_qs(query).get("token", [""])[0]
    if token.endswith(".mp4"):
        return FakeReply(
            status=200,
            body=fake_media.mp4(),
            headers={"Content-Type": "video/mp4"},
        )
    return FakeReply(
        status=200,
        body=fake_media.image("salmon"),
        headers={"Content-Type": "image/jpeg"},
    )


class SaverHostHandler(FakeHandler):
    def __init__(self, host: str) -> None:
        self._host = host

    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        split = urlsplit(request.url or "")
        if request.method == "GET" and split.path.rstrip("/") in ("", "/en"):
            page = downloaders_constants().page.format(
                base=f"https://{self._host}",
                exp=downloaders_constants().k_exp,
                tok=_K_TOKEN,
            )
            return FakeReply.text(page)
        if request.method == "POST" and split.path == "/api/ajaxSearch":
            body = request.body if isinstance(request.body, (str, bytes)) else b""
            return _ajax_search(self._host, body)
        return FakeReply.text("not found", status=404)


class SnapCdnHandler(FakeHandler):
    @override
    def __call__(
        self,
        request: requests.PreparedRequest,
        _proxies: Mapping[str, str],
    ) -> FakeReply:
        split = urlsplit(request.url or "")
        if request.method == "GET" and split.hostname == "dl.snapcdn.app":
            return _dl(split.query)
        return FakeReply(
            status=200,
            body=fake_media.image("steelblue"),
            headers={"Content-Type": "image/jpeg"},
        )


def routes() -> list[FakeRoute]:
    return [
        FakeRoute(host="saveinta.com", handler=SaverHostHandler("saveinta.com")),
        FakeRoute(host="snapreels.net", handler=SaverHostHandler("snapreels.net")),
        FakeRoute(host="dl.snapcdn.app", handler=SnapCdnHandler()),
    ]
