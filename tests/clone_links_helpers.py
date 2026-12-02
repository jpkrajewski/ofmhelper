# Copyright (C) 2026 jpkrajewski

import json

import pytest
from fastapi.testclient import TestClient
from signin import sign_in

from ofmhelpers.db.users import store as users
from ofmhelpers.db.users.store import _repository as user_repository
from ofmhelpers.features.assets import store as task_helper_uploads
from ofmhelpers.integrations.ai_providers.kie.fake import FAKE_KEY as KIE_KEY
from ofmhelpers.integrations.downloaders import media as downloader
from ofmhelpers.integrations.llm.gemini.constants import gemini_constants
from ofmhelpers.integrations.storage.gdrive.fake import fake_drive
from ofmhelpers.media import fake_media
from ofmhelpers.web.main import app

NEW = json.dumps([{"kind": "new"}])
REEL = "https://www.instagram.com/reel/ABC123/"
OTHER = "https://www.instagram.com/reel/XYZ789/"
GLITCHY = {
    "reasoning": "At 0:03.0 the face melts into the wall.",
    "glitches": [{"at_s": 3.0, "what": "face melting", "severity": "blocking"}],
    "glitch_percent": 92,
}
GOOD = {"reasoning": "Nothing looks off.", "glitches": [], "glitch_percent": 3}


@pytest.fixture
def clone_links_env(fake_externals, monkeypatch, tmp_path):
    monkeypatch.setenv("OFM_UPLOADS_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setenv("GEMINI_API_KEY", gemini_constants().fake_key)
    monkeypatch.setenv("OFM_LLM_RETRIES", "0")
    monkeypatch.setenv("LLM_FALLBACK_VIDEO", "")
    monkeypatch.setattr(task_helper_uploads, "assets_root", lambda: tmp_path / "assets")
    monkeypatch.setattr(downloader, "_OUTPUT_ROOT", tmp_path / "downloads")
    return fake_drive()


def client(email: str = "ann@example.com", *, google: bool = True) -> TestClient:
    c = TestClient(app)
    user = sign_in(c, email)
    if google:
        user_repository().signed_in(user.id, "", f"fake-refresh:{email}")
    return c


def post_run(c: TestClient, links: list[str], **data):
    form = {
        "api_key": KIE_KEY,
        "provider": "kie",
        "image_manifest": NEW,
        "export": "original",
        "links": links,
        **data,
    }
    files = [("image", ("face.png", fake_media.image("salmon"), "image/png"))]
    return c.post("/clone-links/run", data=form, files=files)


def run(c: TestClient, links: list[str], **data) -> dict:
    r = post_run(c, links, **data)
    assert r.status_code == 202, r.text
    return r.json()


def root(email: str = "ann@example.com") -> str:
    found = users.by_email(email).drive_root_id
    assert found, f"{email} has no Drive root"
    return found


def files_in(drive, folder: str, email: str = "ann@example.com") -> list[str]:
    (folder_id,) = drive.named(folder, root(email))
    return drive.names_in(folder_id)
