"""On a phone: camera pages, iPhone photos, installing, and nothing wider than the screen."""
import base64
import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from conftest import SAMPLES
from paperos.model import Document
from paperos.server import app
from test_paper import portrait

HEIC = SAMPLES / "phone" / "iphone.heic"


def test_an_iphone_photo_is_read(fake_reader):
    seen = fake_reader(portrait()).seen
    answer = TestClient(app).post("/api/read", files={"file": ("IMG_1.HEIC", HEIC.read_bytes(), "")})
    assert answer.status_code == 200, answer.text
    shown = Image.open(io.BytesIO(base64.b64decode(answer.json()["image"].split(",")[1])))
    assert shown.format == "JPEG" and seen[0][0][1] > seen[0][0][0]


def test_it_can_be_installed(server, page):
    app_info = json.loads(TestClient(app).get("/manifest.webmanifest").text)
    for icon in app_info["icons"]:
        picture = Image.open(io.BytesIO(TestClient(app).get("/" + icon["src"]).content))
        assert f"{picture.width}x{picture.height}" == icon["sizes"]
    page.evaluate("navigator.serviceWorker.ready.then(() => true)")
    page.reload()
    page.wait_for_load_state("networkidle")
    page.context.set_offline(True)
    page.goto(server + "/#pages")
    page.get_by_text("Nothing here yet").wait_for()
    page.context.set_offline(False)


@pytest.fixture
def phone(browser, server):
    from playwright.sync_api import sync_playwright  # noqa: F401
    context = browser.new_context(viewport={"width": 375, "height": 740}, has_touch=True, is_mobile=True, device_scale_factor=2)
    pg = context.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(server + "/#upload")
    yield pg
    context.close()
    assert errors == []


def test_camera_pages_wait_until_all_are_there(phone, fake_reader):
    fake_reader(portrait())
    assert phone.locator("#camera").is_visible()
    for _ in range(3):
        phone.set_input_files("#camera input", SAMPLES / "whiteboard" / "wb-flowchart.jpg")
    phone.locator("#tray li button").first.tap()
    assert phone.locator("#tray li").count() == 2
    phone.get_by_role("button", name="Read 2 pages").tap()
    phone.wait_for_selector("#review .part")
    assert phone.locator("#work figure img").count() == 2


@pytest.mark.parametrize("view", ["landing", "upload", "work", "pages"])
def test_nothing_is_wider_than_the_screen(phone, fake_reader, server, view):
    if view == "work":
        fake_reader(portrait())
        phone.set_input_files("#drop input", SAMPLES / "whiteboard" / "wb-flowchart.jpg")
        phone.wait_for_selector(".spot")
    else:
        phone.goto(server + {"landing": "/", "upload": "/#upload", "pages": "/#pages"}[view])
    assert phone.evaluate("document.documentElement.scrollWidth") <= 375


def test_a_finger_scrolls_over_the_page_until_a_part_is_picked(phone, fake_reader):
    fake_reader(portrait())
    phone.set_input_files("#drop input", SAMPLES / "whiteboard" / "wb-flowchart.jpg")
    spot = phone.locator(".spot[data-kind=table]")
    spot.wait_for()
    action = "e => getComputedStyle(e).touchAction"
    assert spot.evaluate(action) == "auto"
    spot.tap()
    assert spot.evaluate(action) == "none"
    assert phone.locator(".spot").first.evaluate(action) == "auto"


def test_the_browser_always_checks_for_a_newer_version():
    from fastapi.testclient import TestClient

    from paperos.server import app
    client = TestClient(app)
    for path in ("/", "/app.js", "/editors.js", "/style.css"):
        first = client.get(path)
        assert first.headers["cache-control"] == "no-cache", path
        assert client.get(path, headers={"If-None-Match": first.headers["etag"]}).status_code == 304, "unchanged files are not sent again"
