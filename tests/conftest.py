import json
import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
load_dotenv(ROOT / ".env")
os.environ.setdefault("GEMINI_WAIT", "40")  # the test suite sends far more images per minute than a person
os.environ["PAPEROS_CODE"] = ""  # whatever .env says
os.environ["PAPEROS_CORRECTIONS"] = str(ROOT / "out" / "no-corrections")  # tests never touch the real ones
os.environ["PAPEROS_CACHE"] = "0"  # repeated live reads must really be repeated


def expected(kind: str) -> dict:
    return json.loads((ROOT / "tests" / "expected" / f"{kind}.json").read_text("utf-8"))


def pytest_collection_modifyitems(items):
    if os.environ.get("GEMINI_API_KEY"):
        return
    skip = pytest.mark.skip(reason="GEMINI_API_KEY is not set: image reading NOT tested")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


class FakeReader:
    """Stands in for Gemini: returns a fixed document."""

    def __init__(self, document, turns=0):
        self.document, self.turns = document, turns
        self.seen = []

    def look(self, image):
        from paperos.model import Look
        return Look(type=self.document.type, turns=self.turns)

    def read(self, image, kind, detail=None):
        self.seen.append((image.size, kind))
        return self.document.model_copy(deep=True)


@pytest.fixture
def fake_reader(monkeypatch):
    def use(document, **kwargs):
        reader = FakeReader(document, **kwargs)
        monkeypatch.setattr("paperos.pipeline.get_reader", lambda: reader)
        return reader
    return use


@pytest.fixture(scope="session")
def server():
    import socket
    import threading
    import time

    import uvicorn
    from paperos.server import app

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")  # the Edge that comes with Windows
        yield b
        b.close()


@pytest.fixture
def page(browser, server):
    context = browser.new_context(viewport={"width": 1280, "height": 800}, accept_downloads=True)
    pg = context.new_page()
    pg.js_errors = []
    pg.on("pageerror", lambda e: pg.js_errors.append(str(e)))
    pg.goto(server)
    yield pg
    context.close()
    assert pg.js_errors == []
