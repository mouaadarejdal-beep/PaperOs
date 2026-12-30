"""One shared code in front of the app, only when PAPEROS_CODE is set."""
import time

import pytest
from fastapi.testclient import TestClient

from conftest import SAMPLES
from paperos import access
from paperos.model import Block, Document, Text
from paperos.server import app

PHOTO = SAMPLES / "whiteboard" / "wb-flowchart.jpg"
NOTE = Document(type="text", text=Text(blocks=[Block(text="Hello")]))


@pytest.fixture
def code(monkeypatch):
    monkeypatch.setenv("PAPEROS_CODE", "blue-river-42")
    monkeypatch.setattr(access, "_wrong", {})
    monkeypatch.setattr(access.time, "sleep", lambda s: None)


def test_open_without_a_code(monkeypatch):
    monkeypatch.delenv("PAPEROS_CODE", raising=False)
    client = TestClient(app)
    assert client.get("/api/session").json() == {"needed": False, "open": True}
    assert client.post("/api/export/txt", json=NOTE.model_dump()).status_code == 200


def test_every_call_needs_the_code(code):
    client = TestClient(app)
    for path in sorted({r.path for r in app.routes if getattr(r, "path", "").startswith("/api/")} - set(access.OPEN)):
        assert client.post(path.replace("{format_id}", "txt"), json={}).status_code == 401, path
    assert client.get("/").status_code == 200
    assert client.post("/api/login", json={"code": "wrong"}).status_code == 403
    answer = client.post("/api/login", json={"code": " blue-river-42 "})
    assert answer.status_code == 200 and "HttpOnly" in answer.headers["set-cookie"] and "blue-river" not in answer.headers["set-cookie"]
    assert client.post("/api/export/txt", json=NOTE.model_dump()).status_code == 200
    client.post("/api/logout")
    assert client.post("/api/export/txt", json=NOTE.model_dump()).status_code == 401


def test_cookies_end_and_cannot_be_made_up(code, monkeypatch):
    soon, past = str(int(time.time()) + 100), str(int(time.time()) - 1)
    assert access._valid(f"{soon}.{access._sign(soon, 'blue-river-42')}", "blue-river-42")
    assert not access._valid(f"{past}.{access._sign(past, 'blue-river-42')}", "blue-river-42")
    longer = str(int(soon) + 1000)
    for cookie in (None, "", "x", f"{longer}.{access._sign(soon, 'blue-river-42')}", f"{soon}.é", "²." + "0" * 64):
        assert not access._valid(cookie, "blue-river-42")
    assert not access._valid(f"{soon}.{access._sign(soon, 'blue-river-42')}", "a new code")


def test_guessing_is_stopped(code):
    client = TestClient(app)
    for _ in range(access.TRIES):
        assert client.post("/api/login", json={"code": "guess"}).status_code == 403
    assert client.post("/api/login", json={"code": "blue-river-42"}).status_code == 429


def test_browser_asks_once(page, server, fake_reader, code):
    fake_reader(NOTE)
    page.goto(server + "/#upload")
    page.reload()
    page.wait_for_selector("#login input")
    page.fill("#login input", "nope")
    page.keyboard.press("Enter")
    page.get_by_text("That is not the access code.").wait_for()
    page.fill("#login input", "blue-river-42")
    page.keyboard.press("Enter")
    page.wait_for_selector("#drop")
    page.reload()
    page.set_input_files("#drop input", PHOTO)
    page.wait_for_selector("#review .ql-editor")


def test_browser_photos_wait_for_the_code(page, fake_reader, monkeypatch, code):
    fake_reader(NOTE)  # the page was opened before the code was set, or the cookie ended
    page.set_input_files("#drop input", PHOTO)
    page.wait_for_selector("#login input")
    page.fill("#login input", "blue-river-42")
    page.keyboard.press("Enter")
    page.wait_for_selector("#review .ql-editor")
