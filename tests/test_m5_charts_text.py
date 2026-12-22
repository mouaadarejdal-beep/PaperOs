"""Milestone 5: charts -> Excel, CSV, Python; text -> Word, TXT."""
import os
import re
import subprocess
import sys

import docx
import openpyxl
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import office
from conftest import SAMPLES, expected
from paperos.checks import CheckedReader
from paperos.cleanup import find_tilt, straighten
from paperos.exporters.chart import to_csv, to_py, to_svg_text, to_xlsx
from paperos.exporters.text import to_docx, to_txt
from paperos.model import UNSURE_BELOW, Block, Cell, Chart, Document, Point, Run, Series, Table, Text
from paperos.pipeline import read_photo
from paperos.server import app

client = TestClient(app)
CHARTS, TEXTS = expected("charts"), expected("text")


def chart(kind="bar", **series):
    return Chart(kind=kind, title="Sales $ & 'more'", x_label="Day", y_label="Units", categories=["Mon", "Tue", "Wed"],
                 series=[Series(name=n, points=[Point(value=v) for v in values]) for n, values in series.items()])


CHART = chart(A=[12, 19.5, None], B=[1, 2, 3])
TEXT = Text(blocks=[Block(kind="heading", text="Notes"), Block(text="Café <b> & tea"), Block(kind="bullet", text="one"),
                    Block(kind="number", text="first"), Block(kind="number", text="second")])


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_chart_excel_has_numbers_and_a_real_chart(kind, tmp_path):
    to_xlsx(chart(kind, A=[12, 19.5, None], B=[1, 2, 3]), tmp_path / "c.xlsx")
    ws = openpyxl.load_workbook(tmp_path / "c.xlsx").active
    assert [[c.value for c in r] for r in ws.iter_rows(max_col=3)] == [
        ["Day", "A", "B"], ["Mon", 12, 1], ["Tue", 19.5, 2], ["Wed", None, 3]]
    assert len(ws._charts) == 1


def test_chart_csv(tmp_path):
    to_csv(CHART, tmp_path / "c.csv")
    assert (tmp_path / "c.csv").read_text("utf-8-sig").splitlines() == ["Day,A,B", "Mon,12,1", "Tue,19.5,2", "Wed,,3"]


@pytest.mark.parametrize("kind", ["bar", "line"])
def test_python_script_redraws_the_chart(kind, tmp_path):
    to_py(chart(kind, A=[12, 19.5, None], B=[1, 2, 3]), tmp_path / "c.py")
    run = subprocess.run([sys.executable, "c.py"], cwd=tmp_path, capture_output=True, timeout=50,
                         env={**os.environ, "MPLBACKEND": "Agg"})
    assert run.returncode == 0, run.stderr.decode()
    assert (tmp_path / "chart.png").stat().st_size > 2000


def test_text_from_a_photo_never_becomes_code(tmp_path):
    c = chart(A=[1, 2, 3])
    c.title = c.categories[0] = '"\n__import__("os").mkdir("hacked")\n"'
    to_py(c, tmp_path / "c.py")
    subprocess.run([sys.executable, "c.py"], cwd=tmp_path, timeout=50, env={**os.environ, "MPLBACKEND": "Agg"}, check=True)
    assert not (tmp_path / "hacked").exists()


@pytest.mark.parametrize("tilt", [-6, -2.5, 0, 3])
def test_tilted_page_is_straightened(tilt):
    page = Image.new("RGB", (900, 700), "white")
    draw = ImageDraw.Draw(page)
    for y in range(100, 650, 60):
        draw.line((60, y, 840, y), fill="black", width=3)
    tilted = page.rotate(tilt, expand=True, fillcolor="white")
    assert find_tilt(tilted) == pytest.approx(-tilt, abs=0.3)
    assert abs(find_tilt(straighten(tilted))) < 0.3


def test_page_without_lines_is_left_alone():
    page = Image.new("RGB", (900, 700), "white")
    assert straighten(page) is page


def test_chart_preview():
    assert to_svg_text(CHART).startswith("<svg")


def test_word_and_txt(tmp_path):
    to_docx(TEXT, tmp_path / "t.docx")
    to_txt(TEXT, tmp_path / "t.txt")
    got = [(p.style.name, p.text) for p in docx.Document(tmp_path / "t.docx").paragraphs]
    assert got == [("Heading 1", "Notes"), ("Normal", "Café <b> & tea"), ("List Bullet", "one"),
                   ("List Number", "first"), ("List Number", "second")]
    assert (tmp_path / "t.txt").read_text("utf-8").splitlines() == ["Notes", "", "Café <b> & tea", "", "- one", "1. first", "2. second"]


def test_control_characters_do_not_break_exports():
    for doc, fmt in ((Document(type="text", text=Text(blocks=[Block(text="a\x00b\x0c")])), "docx"),
                     (Document(type="table", table=Table(rows=[[Cell(text="a\x01b")]])), "xlsx")):
        assert client.post(f"/api/export/{fmt}", json=doc.model_dump()).status_code == 200


def read_twice(one, two):
    fake = lambda d: type("R", (), {"read": lambda s, i, k: d})()
    return CheckedReader(fake(one), fake(two)).read(None, one.type)


def test_disagreements_are_flagged():
    got = read_twice(Document(type="chart", chart=chart(A=[10, 20, 30])), Document(type="chart", chart=chart(A=[10.2, 26, 30])))
    assert [p.confidence < UNSURE_BELOW for p in got.chart.series[0].points] == [False, True, False]
    one, two = (Document(type="text", text=Text(blocks=[Block(text="Hello  World"), Block(text=t)])) for t in ("at 5 pm", "at 6 pm"))
    assert [b.confidence < UNSURE_BELOW for b in read_twice(one, two).text.blocks] == [False, True]


def test_browser_edit_chart(page, fake_reader, tmp_path):
    fake_reader(Document(type="chart", chart=CHART))
    page.set_input_files("input[type=file]", SAMPLES / "charts" / next(iter(CHARTS)))
    page.wait_for_selector("#review .preview svg")
    cell = page.locator("#review table tr").nth(1).locator("td").nth(1)
    cell.fill("14,5")
    with page.expect_download() as d:
        page.click("button[data-format=csv]")
    d.value.save_as(tmp_path / "c.csv")
    assert "Mon,14.5,1" in (tmp_path / "c.csv").read_text("utf-8-sig")


def test_browser_edit_text(page, fake_reader, tmp_path):
    fake_reader(Document(type="text", text=TEXT))
    page.set_input_files("input[type=file]", SAMPLES / "text" / next(iter(TEXTS)))
    page.wait_for_selector("#review .ql-editor")
    page.locator("#review .ql-editor > *").nth(1).click()
    page.keyboard.press("End")
    page.keyboard.press("Shift+Home")
    page.keyboard.type("Changed")
    page.keyboard.press("Shift+Home")
    page.keyboard.press("Control+b")
    page.locator("#review .ql-editor > *").nth(0).click()  # the heading, in a font and a size
    page.keyboard.press("End")
    page.keyboard.press("Shift+Home")
    page.click(".ql-font .ql-picker-label")
    page.click(".ql-font .ql-picker-item[data-value=serif]")
    page.click(".ql-size .ql-picker-label")
    page.click(".ql-size .ql-picker-item[data-value='24pt']")
    with page.expect_download() as d:
        page.click("button[data-format=txt]")
    d.value.save_as(tmp_path / "t.txt")
    assert (tmp_path / "t.txt").read_text("utf-8").startswith("Notes\n\nChanged\n\n- one\n1. first\n2. second")
    with page.expect_download() as d:
        page.click("button[data-format=docx]")
    d.value.save_as(tmp_path / "t.docx")
    paragraphs = docx.Document(tmp_path / "t.docx").paragraphs
    assert [(r.text, r.bold) for r in paragraphs[1].runs] == [("Changed", True)]
    heading = paragraphs[0].runs[0]
    assert (heading.font.name, heading.font.size.pt, paragraphs[0].style.name) == ("Georgia", 24, "Heading 1")


def test_styled_text_in_word(tmp_path):
    styled = Text(blocks=[Block(text="ignored", runs=[Run(text="Red "), Run(text="bold", bold=True, color="#e5484d"),
                                                       Run(text=" mono", font="mono", size=14, italic=True, underline=True)])])
    assert styled.blocks[0].text == "Red bold mono"
    to_docx(styled, tmp_path / "s.docx")
    runs = docx.Document(tmp_path / "s.docx").paragraphs[0].runs
    assert [r.text for r in runs] == ["Red ", "bold", " mono"]
    assert (runs[1].bold, str(runs[1].font.color.rgb)) == (True, "E5484D")
    assert (runs[2].font.name, runs[2].font.size.pt, runs[2].italic, runs[2].underline) == ("Courier New", 14, True, True)
    to_txt(styled, tmp_path / "s.txt")
    assert (tmp_path / "s.txt").read_text("utf-8") == "Red bold mono\n"


@pytest.mark.skipif(not office.installed("Excel"), reason="Excel is not installed")
def test_opens_in_excel(tmp_path):
    to_xlsx(CHART, tmp_path / "c.xlsx")
    seen = office.open_in("Excel", tmp_path / "c.xlsx")
    assert (seen["charts"], seen["a1"], seen["b2"]) == (1, "Day", 12), seen


@pytest.mark.skipif(not office.installed("Word"), reason="Word is not installed")
def test_text_opens_in_word(tmp_path):
    to_docx(TEXT, tmp_path / "t.docx")
    assert "Café <b> & tea" in office.open_in("Word", tmp_path / "t.docx")["text"]


@pytest.mark.live
@pytest.mark.parametrize("name", CHARTS)
def test_sample_chart(name):
    _, doc = read_photo(SAMPLES / "charts" / name)
    want, got = CHARTS[name], doc.chart
    values = [[p.value for p in s.points] for s in got.series]
    print("got:", got.kind, got.categories, values)
    assert (doc.type, got.kind, got.categories) == ("chart", want["kind"], want["categories"])
    assert [len(v) for v in values] == [len(v) for v in want["values"]]
    for row, target in zip(values, want["values"]):
        assert row == pytest.approx(target, rel=0.05)


@pytest.mark.live
@pytest.mark.parametrize("name", TEXTS)
def test_sample_text(name):
    _, doc = read_photo(SAMPLES / "text" / name)
    plain = lambda s: re.sub(r"\s+", " ", s).strip()
    got = [[b.kind, plain(b.text)] for b in doc.text.blocks]
    print("got:", got)
    # Where a paragraph ends is a matter of taste; every word, heading and list item is not.
    words = lambda blocks: " ".join(t for _, t in blocks)
    marked = lambda blocks: [b for b in blocks if b[0] != "paragraph"]
    assert doc.type == "text"
    assert (words(got), marked(got)) == (words(TEXTS[name]), marked(TEXTS[name]))
