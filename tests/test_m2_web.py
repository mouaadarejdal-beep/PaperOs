"""Milestone 2: web app, type detection and review page."""
import io

import openpyxl
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from conftest import SAMPLES, expected
from paperos.model import Cell, Document, Table
from paperos.pipeline import upright
from paperos.server import app

client = TestClient(app)
TYPES = expected("types")
SIDEWAYS = "diagrams/WhatsApp Image 2026-12-20 at 3.13.04 AM.jpeg"
UPRIGHT = "equations/WhatsApp Image 2026-12-20 at 3.12.21 AM.jpeg"
TABLE_PHOTO = SAMPLES / "tables" / "WhatsApp Image 2026-12-20 at 3.12.02 AM.jpeg"
DOC = Document(type="table", table=Table(rows=[
    [Cell(text="Item"), Cell(text="Price")],
    [Cell(text="Pen"), Cell(text="$7", confidence=0.5)],
]))


def png(size=(60, 30)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "white").save(buffer, "PNG")
    return buffer.getvalue()


def sheet(content):
    return [[c.value for c in r] for r in openpyxl.load_workbook(io.BytesIO(content)).active.iter_rows()]


def test_upload_edit_export(fake_reader):
    fake_reader(DOC)
    answer = client.post("/api/read", files={"file": ("a.png", png())})
    assert answer.status_code == 200
    body = answer.json()
    assert body["image"].startswith("data:image/jpeg;base64,")
    assert [f["id"] for f in body["formats"]] == ["xlsx", "csv"]
    document = body["document"]
    document["table"]["rows"][1][1]["text"] = "$9"
    out = client.post("/api/export/xlsx", json=document)
    assert out.status_code == 200 and "table.xlsx" in out.headers["content-disposition"]
    assert sheet(out.content) == [["Item", "Price"], ["Pen", 9]]
    out = client.post("/api/export/csv", json=document)
    assert out.content.decode("utf-8-sig").splitlines() == ["Item,Price", "Pen,9"]


def test_user_can_override_the_type(fake_reader):
    reader = fake_reader(DOC)
    client.post("/api/read", files={"file": ("a.png", png())}, data={"kind": "table"})
    assert reader.seen[0][1] == "table"


def test_sideways_photo_is_turned_before_reading(fake_reader):
    reader = fake_reader(DOC, turns=1)
    client.post("/api/read", files={"file": ("a.png", png((60, 30)))})
    assert reader.seen[0][0] == (30, 60)


def test_upright_turns_the_right_way():
    img = Image.new("RGB", (40, 20), "white")
    img.putpixel((39, 10), (255, 0, 0))  # the top of the text points right
    assert upright(img, 1).getpixel((10, 0)) == (255, 0, 0)
    img.putpixel((0, 10), (0, 0, 255))
    assert upright(img, 3).getpixel((9, 0)) == (0, 0, 255)


@pytest.mark.parametrize("data", [b"", b"not an image", png()[:50]])
def test_bad_file_gives_a_readable_error(data, fake_reader):
    fake_reader(DOC)
    answer = client.post("/api/read", files={"file": ("a.png", data)})
    assert answer.status_code == 400 and "image" in answer.json()["detail"].lower()


def test_wrong_format_or_kind_is_refused(fake_reader):
    fake_reader(DOC)
    assert client.post("/api/export/docx", json=DOC.model_dump()).status_code == 404
    assert client.post("/api/read", files={"file": ("a.png", png())}, data={"kind": "spaceship"}).status_code == 422


def test_browser_upload_fix_export(page, fake_reader, tmp_path):
    fake_reader(DOC)
    page.set_input_files("input[type=file]", TABLE_PHOTO)
    page.wait_for_selector("#review table")
    assert page.locator("#photo").evaluate("i => i.naturalWidth") > 0
    cell = page.locator("td.unsure")
    assert cell.count() == 1 and cell.inner_text() == "$7"
    cell.click()
    page.keyboard.press("Control+A")
    page.keyboard.type("$12")
    page.keyboard.press("Enter")
    assert page.locator("td.unsure").count() == 0, "a checked cell is no longer highlighted"
    with page.expect_download() as d:
        page.click("button[data-format=xlsx]")
    d.value.save_as(tmp_path / "t.xlsx")
    assert sheet((tmp_path / "t.xlsx").read_bytes()) == [["Item", "Price"], ["Pen", 12]]


def test_text_from_a_photo_is_never_run_as_html(page, fake_reader):
    fake_reader(Document(type="table", table=Table(rows=[[Cell(text="<img src=x onerror=boom()>")]])))
    page.set_input_files("input[type=file]", TABLE_PHOTO)
    page.wait_for_selector("#review table")
    assert page.locator("#review td img").count() == 0


@pytest.mark.live
@pytest.mark.parametrize("name", TYPES)
def test_type_and_orientation_of_samples(name):
    from paperos.cleanup import clean_image
    from paperos.reader import get_reader
    look = get_reader().look(clean_image(SAMPLES / name))
    assert [look.type, look.turns, look.whiteboard] == [*TYPES[name], name.startswith("whiteboard/")]


@pytest.mark.live
@pytest.mark.parametrize("name, turned", [(SIDEWAYS, 0), (UPRIGHT, 1), (UPRIGHT, 2), (UPRIGHT, 3)])
def test_backup_model_also_sees_rotation(name, turned):
    import os
    from paperos.cleanup import clean_image
    from paperos.reader import LAST_RESORT, GeminiReader
    image = upright(clean_image(SAMPLES / name), turned)
    look = GeminiReader(os.environ["GEMINI_API_KEY"], [LAST_RESORT]).look(image)
    assert (look.turns + turned) % 4 == TYPES[name][1]


@pytest.mark.live
def test_browser_full_flow_with_real_photo(page, tmp_path):
    page.set_input_files("input[type=file]", TABLE_PHOTO)
    page.wait_for_selector("#review table", timeout=110_000)  # includes pauses for the rate limit
    cell = page.locator("#review tr").nth(1).locator("td, th").nth(1)
    cell.click()
    page.keyboard.press("Control+A")
    page.keyboard.type("$101")
    page.keyboard.press("Enter")
    with page.expect_download() as d:
        page.click("button[data-format=xlsx]")
    d.value.save_as(tmp_path / "t.xlsx")
    assert sheet((tmp_path / "t.xlsx").read_bytes())[1][1] == 101
