"""Arabic runs from right to left in the editor and in every file; French keeps its accents and decimal commas."""
import io
import re
import shutil
import subprocess

import docx
import openpyxl
import pytest
from docx.oxml.ns import qn
from PIL import Image

import arabic
from conftest import SAMPLES
from paperos import direction
from paperos.exporters import diagram, table
from paperos.exporters.page import html, to_docx, to_md, to_tex
from paperos.model import Cell, Table
from paperos.values import parse_value


@pytest.mark.parametrize("text, rtl", [
    ("القوة", True), ("Bonjour", False), ("12,50", False), ("", False), ("HTTP هو بروتوكول نقل النص", True),
    ("L'élève écrit « قوة » à côté", False), ("שלום", True)])
def test_direction(text, rtl):
    assert direction.is_rtl(text) is rtl


def test_words_of_the_other_script_are_cut_out_with_their_brackets():
    assert direction.segments("وحدة newton (N) في", True) == [("وحدة ", True), ("newton (N)", False), (" في", True)]
    assert direction.segments("le mot قوة (كتلة) ici", False) == [("le mot ", False), ("قوة (كتلة)", True), (" ici", False)]
    for text in ("a (ب) c", "ا (b ب) c", ")( ب a"):
        assert "".join(p for p, _ in direction.segments(text, True)) == text


@pytest.mark.parametrize("raw, value, fmt", [
    ("3,5", 3.5, "0.0"), ("1 234,50 €", 1234.5, '#,##0.00 "€"'), ("12,50 DH", 12.5, '#,##0.00 "DH"'), ("1.234,5", 1234.5, "#,##0.0"),
    ("٣", 3, "0"), ("١٢٫٥", 12.5, "0.0"), ("٥٠٪", 0.5, "0%"), ("1 250", 1250, "#,##0"), ("1,234", 1234, "#,##0"),
    ("12 34", "12 34", None), ("06 12 34 56 78", "06 12 34 56 78", None), ("3 DAYS", "3 DAYS", None)])
def test_french_and_arabic_numbers(raw, value, fmt):
    assert tuple(parse_value(raw)) == (value, fmt)


def test_word(tmp_path):
    to_docx(arabic.page(), tmp_path / "a.docx")
    doc = docx.Document(str(tmp_path / "a.docx"))
    title = doc.paragraphs[0]
    assert title._p.pPr.find(qn("w:bidi")) is not None and title.runs[0].font.rtl
    french = next(p for p in doc.paragraphs if p.text.startswith("L'élève"))
    assert french._p.pPr.find(qn("w:bidi")) is None and [r.text for r in french.runs if r.font.rtl] == ["قوة"]
    assert doc.tables[0]._tbl.tblPr.find(qn("w:bidiVisual")) is not None


def test_pdf_and_markdown(tmp_path):
    page = html(arabic.page())
    assert '<h1 dir="rtl">' in page and '<table dir="rtl">' in page and "<p>L&#x27;élève" in page and '<ul dir="rtl">' in page
    to_md(arabic.page(), tmp_path / "a.md")
    assert '<div dir="rtl">\n\n# قانون' in (tmp_path / "a.md").read_text("utf-8")


def test_excel_starts_on_the_right(tmp_path):
    table.to_xlsx(arabic.TABLE, tmp_path / "a.xlsx")
    sheet = openpyxl.load_workbook(tmp_path / "a.xlsx").active
    assert sheet.sheet_view.rightToLeft and sheet["C2"].value == 12.5 and sheet["A1"].value == "المادة"
    table.to_xlsx(Table(rows=[[Cell(text="Prix")]]), tmp_path / "f.xlsx")
    assert not openpyxl.load_workbook(tmp_path / "f.xlsx").active.sheet_view.rightToLeft


def test_letters_are_joined_in_pictures():
    assert direction.drawn("Prix") == "Prix"
    assert direction.drawn("نعم") == "\ufee2\ufecc\ufee7", "joined forms, last letter first"
    data, _, _ = diagram.png(arabic.FLOW)
    assert Image.open(io.BytesIO(data)).width > 500


@pytest.mark.parametrize("arrange", ["clean", "paper"])
def test_latex_compiles(tmp_path, arrange):
    to_tex(arabic.page(arrange), tmp_path / "a.tex")
    source = (tmp_path / "a.tex").read_text("utf-8")
    assert source.startswith("% !TEX program = xelatex") and r"\begin{Arabic}" in source and r"\textenglish{newton (N)}" in source
    if not shutil.which("xelatex"):
        pytest.skip("no XeLaTeX on this computer")
    done = subprocess.run(["xelatex", "-interaction=nonstopmode", "a.tex"], cwd=tmp_path, capture_output=True, timeout=300)
    log = done.stdout.decode("utf-8", "replace")
    assert not re.findall(r"^!.*", log, re.M) and "Missing character" not in log and (tmp_path / "a.pdf").exists()


def test_browser_arabic_lines_start_on_the_right(page, fake_reader):
    fake_reader(arabic.page())
    page.set_input_files("#drop input", SAMPLES / "whiteboard" / "wb-flowchart.jpg")
    page.wait_for_selector("#review .ql-editor h1")
    way = "e => getComputedStyle(e).direction"
    assert page.locator(".ql-editor h1").evaluate(way) == "rtl"
    last = page.locator(".ql-editor > p").last
    assert last.evaluate(way) == "ltr"
    assert page.locator("#review table[dir=rtl]").count() == 1
    last.click()
    page.keyboard.press("Control+End")
    page.keyboard.press("Enter")
    page.keyboard.type("سطر جديد")
    assert page.locator(".ql-editor > p").last.evaluate(way) == "rtl"
    page.keyboard.press("Control+a")
    page.keyboard.type("Bonjour")
    assert page.locator(".ql-editor > *").first.evaluate(way) == "ltr"


def test_an_arabic_table_is_mirrored_after_reading():
    from paperos.reader import _to_table
    seen = Table(rows=[row[::-1] for row in arabic.TABLE.rows])  # as it stands on the photo, from left to right
    assert _to_table(seen) == arabic.TABLE
    french = Table(rows=[[Cell(text="Nom"), Cell(text="Prix")]])
    assert _to_table(french) == french


def test_two_reads_outvote_a_close_up():
    from paperos.regions import _outvote

    def read(*words):
        return Table(rows=[[Cell(text=w) for w in words]])
    near = read("R ' ' eactif", "12", "7")
    _outvote(near, read("Réactif", "12", "1"), read("Réactif", "12", "2"))
    assert [(c.text, c.confidence) for c in near.rows[0]] == [("Réactif", 0.5), ("12", 1.0), ("7", 1.0)]


@pytest.mark.live
def test_real_french_and_arabic_pages():
    from paperos.pipeline import read_photo
    _, french = read_photo(SAMPLES / "languages" / "generated-french.jpg")
    words = " ".join(b.text for p in french.parts if p.text for b in p.text.blocks)
    assert "L'élève a mesuré l'absorbance à différentes" in words.replace("’", "'")
    grid = next(p.table for p in french.parts if p.table).grid()
    assert grid[0] == ["Réactif", "Quantité", "Prix"] and parse_value(grid[1][2]).value == 12.5
    _, arab = read_photo(SAMPLES / "languages" / "generated-arabic.jpg")
    words = " ".join(b.text for p in arab.parts if p.text for b in p.text.blocks)
    assert "القوة تساوي الكتلة في التسارع" in words
    grid = next(p.table for p in arab.parts if p.table).grid()
    assert grid[0] == ["المادة", "الكمية", "الثمن"] and grid[1][0] == "دفتر"
