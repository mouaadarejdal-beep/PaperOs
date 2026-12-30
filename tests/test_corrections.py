"""Corrected pages become test cases, only after a yes, and their score can be measured."""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from conftest import SAMPLES
from paperos import corrections
from paperos.cli import main
from paperos.model import Block, Cell, Chart, Diagram, Document, Edge, Node, Point, Series, Table, Text
from paperos.server import app

PHOTO = SAMPLES / "whiteboard" / "wb-flowchart.jpg"


@pytest.fixture
def folder(monkeypatch, tmp_path):
    monkeypatch.setenv("PAPEROS_CORRECTIONS", str(tmp_path / "kept"))
    return tmp_path / "kept"


def grid(*words, confidence=1.0):
    return Document(type="table", table=Table(rows=[[Cell(text=w, confidence=confidence) for w in words]]))


def test_score():
    assert corrections.score(grid("Pen", "3"), grid("Pen", "3")).share == 1
    half = corrections.score(grid("Pen", "3"), grid("Pen", "8"))
    assert (half.right, half.silent, half.share) == (1, 1, 0.5)
    assert corrections.score(grid("Pen", "3", confidence=0.5), grid("Pen", "8")).silent == 0
    words = lambda t: Document(type="text", text=Text(blocks=[Block(text=t)]))
    assert corrections.score(words("one two"), words("one two three")).share == pytest.approx(0.8)
    chart = lambda v: Document(type="chart", chart=Chart(kind="bar", categories=["a"], series=[Series(points=[Point(value=v)])]))
    assert corrections.score(chart(98), chart(100)).share == 1 and corrections.score(chart(80), chart(100)).share == 0


def test_a_reversed_arrow_is_wrong():
    def flow(a, b):
        return Document(type="diagram", diagram=Diagram(width=10, height=10, nodes=[
            Node(id=i, text=i, x=0, y=0, w=1, h=1) for i in "xy"], edges=[Edge(source=a, target=b)]))
    assert corrections.score(flow("x", "y"), flow("x", "y")).share == 1
    assert corrections.score(flow("y", "x"), flow("x", "y")).right == 2


def test_the_kept_photo_does_not_say_where_it_was_taken(folder):
    image, buffer = Image.new("RGB", (60, 40), "white"), io.BytesIO()
    exif = image.getexif()
    exif[0x0110], exif[0x0112] = "My phone", 6
    image.save(buffer, "JPEG", exif=exif)
    answer = TestClient(app).post("/api/corrections", files={"file": ("a.jpg", buffer.getvalue())},
                                  data={"read": grid("a").model_dump_json(), "expected": grid("b").model_dump_json()})
    assert answer.status_code == 200
    [case] = corrections.cases()
    kept = Image.open(case / "photo.jpg")
    assert kept.size == (40, 60) and not dict(kept.getexif())


def test_measure(folder, fake_reader, capsys):
    corrections.keep(Image.open(PHOTO), grid("Pen", "3"), grid("Pen", "8"))
    fake_reader(grid("Pen", "8"))
    assert main(["measure"]) == 0
    assert "50% -> 100%" in capsys.readouterr().out
    assert len((folder / "scores.csv").read_text("utf-8").splitlines()) == 2


def test_not_on_vercel(folder, monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    client = TestClient(app)
    assert client.get("/api/corrections").json() == {"possible": False}
    assert client.post("/api/corrections", files={"file": ("a.jpg", PHOTO.read_bytes())}, data={"read": "{}", "expected": "{}"}).status_code == 409


def download(page):
    with page.expect_download():
        page.click("#exports button[data-format=csv]")


def test_browser_asks_only_after_a_correction_and_once(page, fake_reader, folder):
    fake_reader(grid("Pen", "3"))
    page.set_input_files("#drop input", PHOTO)
    page.wait_for_selector("#review td")
    download(page)
    page.wait_for_timeout(300)
    assert page.locator("#learn").is_hidden(), "nothing was corrected"
    page.locator("#review td").nth(1).click()
    page.keyboard.press("Control+a")
    page.keyboard.type("8")
    download(page)
    page.get_by_role("button", name="Keep as a test").wait_for()
    assert corrections.cases() == [], "nothing is kept before the yes"
    page.get_by_role("button", name="Keep as a test").click()
    page.get_by_text("Kept as a test").wait_for()
    [case] = corrections.cases()
    assert corrections._load(case / "read.json").table.grid() == [["Pen", "3"]]
    assert corrections._load(case / "expected.json").table.grid() == [["Pen", "8"]]
    page.wait_for_timeout(300)
    page.reload()
    page.wait_for_selector("#review td")
    download(page)
    page.wait_for_timeout(300)
    assert page.locator("#learn").is_hidden(), "asked once per page"
