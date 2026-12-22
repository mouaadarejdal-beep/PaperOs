"""Pages that mix text, equations, diagrams, charts and tables: read once, exported as one file."""
import os
import re
import shutil
import subprocess
import zipfile

import docx
import pytest
from fastapi.testclient import TestClient
from lxml import etree
from pydantic import ValidationError
from pypdf import PdfReader

import office
from conftest import SAMPLES
from paperos.checks import CheckedReader
from paperos.exporters import FORMATS, ExportError
from paperos.exporters.browser import find_browser
from paperos.exporters.math import to_pdf as math_pdf
from paperos.exporters.omml import M
from paperos.latex import canonical
from paperos.model import (UNSURE_BELOW, Block, Cell, Chart, Diagram, Document, Edge, Equation, Math, Node, Point, Run, Series,
                           Table, Text)
from paperos.pipeline import read_photo
from paperos.server import app

client = TestClient(app)
GENERATED = SAMPLES / "mixed" / "generated-page.jpg"
FARADAY = SAMPLES / "tests" / "mixed-faraday.png"  # a private page, not in the repository
PDFLATEX = shutil.which("pdflatex") or shutil.which(
    "pdflatex", path=os.path.expandvars(r"%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64"))
MATRIX = r"\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}"


def text(*blocks):
    return Document(type="text", text=Text(blocks=[Block(kind=k, text=t) for k, t in blocks]))


def maths(*formulas):
    return Document(type="math", math=Math(equations=[Equation(latex=x) for x in formulas]))


def table(*rows):
    return Document(type="table", table=Table(rows=[[c if isinstance(c, Cell) else Cell(text=c) for c in r] for r in rows]))


def mixed(*parts, **kw):
    return Document(type="mixed", parts=list(parts), **kw)


DIAGRAM = Document(type="diagram", diagram=Diagram(width=400, height=300, nodes=[
    Node(id="a", text='Start "é" & 100%', x=20, y=20, w=180, h=50), Node(id="b", text="ok?", shape="diamond", x=50, y=150, w=120, h=90),
    Node(id="c", text="DB", shape="cylinder", x=260, y=150, w=90, h=80), Node(id="d", text="User", shape="person", x=280, y=10, w=40, h=80)],
    edges=[Edge(source="a", target="b", label="go|on"), Edge(source="b", target="c", arrow="none"), Edge(source="d", target="c", arrow="both")]))
CHART = Document(type="chart", chart=Chart(kind="bar", title="Sales_2 #1, {A}", x_label="Day", y_label="Units $", categories=["Mon, am", "Tue"],
                                           series=[Series(name="A&B", points=[Point(value=3), Point(value=None)]),
                                                   Series(name="C", points=[Point(value=1.5), Point(value=2)])]))
SPANS = table([Cell(text="Both", colspan=2), Cell(text="Tall", rowspan=2)], ["x_1", "50% & more"], ["1", "2", "3"])
TEXT = text(("heading", "Loi d'été"), ("paragraph", r"100% of $5 \ {x} #1 <b> ~ ^ _ Φ → é"), ("bullet", "one"), ("bullet", "two"), ("number", "first"))
PAGE = mixed(TEXT, maths(r"E = \frac{1}{2} m v^2", MATRIX), DIAGRAM, CHART, SPANS, text(("number", "[again]")))


def save(doc, folder, fmt):
    path = folder / f"page.{fmt}"
    return FORMATS["mixed"][fmt].write(doc, path) or path


def test_model():
    assert mixed().is_empty() and mixed(text()).is_empty() and not mixed(text(("paragraph", "a"))).is_empty()
    with pytest.raises(ValidationError):
        mixed(mixed(TEXT))


def test_word_keeps_every_part_in_order(tmp_path):
    path = save(PAGE, tmp_path, "docx")
    doc = docx.Document(path)
    assert [p.text for p in doc.paragraphs if p.style.name == "Heading 1"] == ["Loi d'été"]
    assert len(doc.inline_shapes) == 2  # the diagram and the chart
    assert [[c.text for c in r.cells] for r in doc.tables[0].rows] == [["Both", "Both", "Tall"], ["x_1", "50% & more", "Tall"], ["1", "2", "3"]]
    xml = zipfile.ZipFile(path).read("word/document.xml")
    assert len(etree.fromstring(xml).findall(f".//{{{M}}}oMath")) == 2
    places = [xml.index(x.encode()) for x in ("Loi d", "oMathPara", "<w:drawing", "<w:tbl>", "[again]")]
    assert places == sorted(places)


def test_numbered_lists_start_again_in_word(tmp_path):
    two = [p for p in docx.Document(save(PAGE, tmp_path, "docx")).paragraphs if p.style.name == "List Number"]
    ids = [p._p.pPr.numPr.numId.val for p in two]
    assert len(ids) == 2 and ids[0] != ids[1]


def test_markdown(tmp_path):
    md = save(PAGE, tmp_path, "md").read_text("utf-8")
    assert md.startswith("# Loi d'été\n") and "$$\nE = " in md and "```mermaid\nflowchart" in md
    assert "| 1 | 2 | 3 |" in md and "| Mon, am | 3 | 1.5 |" in md
    assert r"\$5" in md and r"\<b>" in md and "#quot;" in md


def test_latex_text(tmp_path):
    tex = save(PAGE, tmp_path, "tex").read_text("utf-8")
    assert r"\section*{Loi d'été}" in tex and r"100\% of \$5" in tex and r"\begin{tikzpicture}" in tex
    assert r"\multicolumn{2}" in tex and r"\multirow{2}" in tex and r"\begin{axis}" in tex and "XeLaTeX" not in tex
    assert "XeLaTeX" in save(mixed(TEXT, text(("paragraph", "سلام"))), tmp_path, "tex").read_text("utf-8")


@pytest.mark.skipif(not PDFLATEX, reason="No LaTeX engine installed: compilation NOT tested")
def test_latex_compiles(tmp_path):
    save(PAGE, tmp_path, "tex")
    run = subprocess.run([PDFLATEX, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", "page.tex"],
                         cwd=tmp_path, capture_output=True, timeout=300)
    assert run.returncode == 0, run.stdout.decode("utf-8", "replace")[-1500:]


@pytest.mark.skipif(not find_browser(), reason="No browser installed: PDF NOT tested")
def test_pdf_has_everything(tmp_path):
    seen = " ".join(p.extract_text() for p in PdfReader(save(PAGE, tmp_path, "pdf")).pages)
    for words in ("Loi d'été", "<b>", "Start", "50% & more", "[again]"):
        assert words in seen, seen


@pytest.mark.skipif(not find_browser(), reason="No browser installed: PDF NOT tested")
def test_matrix_in_an_equation_pdf(tmp_path):
    math_pdf(maths(MATRIX).math, tmp_path / "m.pdf")
    assert len(PdfReader(tmp_path / "m.pdf").pages) == 1


def test_pdf_without_a_browser_gives_a_readable_error(tmp_path, monkeypatch):
    monkeypatch.setattr("paperos.exporters.browser.find_browser", lambda: None)
    with pytest.raises(ExportError, match="Edge or Chrome"):
        save(PAGE, tmp_path, "pdf")


@pytest.mark.parametrize("fmt", ["docx", "md", "tex", "pdf"])
def test_broken_equation_names_its_part(fmt):
    answer = client.post(f"/api/export/{fmt}", json=mixed(TEXT, maths("x", r"\frac{a}{")).model_dump())
    assert answer.status_code == 422 and "Part 2" in answer.json()["detail"] and "Equation 2" in answer.json()["detail"]


def test_empty_parts_are_skipped(tmp_path):
    for fmt in ("docx", "md", "tex"):
        save(mixed(maths(), text(("paragraph", "a"))), tmp_path, fmt)


@pytest.mark.skipif(not office.installed("Word"), reason="Word is not installed")
def test_opens_in_word(tmp_path):
    seen = office.open_in("Word", save(PAGE, tmp_path, "docx"))
    assert seen["equations"] == 2 and "Loi d'été" in seen["text"] and "50% & more" in seen["text"]


def read_twice(one, two):
    fake = lambda d: type("R", (), {"read": lambda s, i, k: d.model_copy(deep=True)})()
    return CheckedReader(fake(one), fake(two)).read(None, "mixed")


def test_two_reads_are_compared_part_by_part():
    one = mixed(text(("paragraph", "at 5 pm"), ("paragraph", "same")), maths("x^2", "a+1"), table(["a", "1"]))
    two = mixed(maths("x^{2}"), text(("paragraph", "at 6 pm")), text(("paragraph", "same")), maths("a-1"), table(["a", "7"]))
    got = read_twice(one, two)
    unsure = lambda items: [i.confidence < UNSURE_BELOW for i in items]
    assert unsure(got.parts[0].text.blocks) == [True, False]
    assert unsure(got.parts[1].math.equations) == [False, True]
    assert unsure(got.parts[2].table.rows[0]) == [False, True]
    assert got.warnings == []


def test_a_part_only_one_read_saw_is_reported():
    for one, two in ((mixed(TEXT, SPANS), mixed(TEXT)), (mixed(TEXT), mixed(TEXT, SPANS)), (mixed(TEXT), mixed(TEXT, maths("x")))):
        assert any("different number" in w for w in read_twice(one, two).warnings)


def test_totals_are_checked_inside_a_mixed_page():
    page = mixed(TEXT, table(["Item", "Cost"], ["a", "2"], ["b", "3"], ["Total", "9"]))
    got = read_twice(page, page)
    assert any("add up" in w for w in got.warnings) and got.parts[1].warnings == []


def test_a_single_part_becomes_that_type(fake_reader):
    fake_reader(mixed(SPANS, text(), warnings=["careful"]))
    _, doc = read_photo(GENERATED, "mixed")
    assert (doc.type, doc.warnings) == ("table", ["careful"])


def test_browser_review_and_download(page, fake_reader, tmp_path):
    fake_reader(PAGE)
    page.set_input_files("input[type=file]", GENERATED)
    page.wait_for_selector("#review .part .board .joint-element")
    assert page.locator("#kind").input_value() == "mixed" and page.locator("#review .part").count() == 6
    page.locator("#review .part").nth(0).locator(".ql-editor > *").first.click()
    page.keyboard.press("End")
    page.keyboard.press("Shift+Home")
    page.keyboard.type("New title")
    page.locator("#review .part").nth(5).get_by_role("button", name="Delete part").click()
    page.locator("#review .part").nth(4).get_by_role("button", name="Move up").click()
    with page.expect_download() as d:
        page.click("#exports button[data-format=md]")
    d.value.save_as(tmp_path / "p.md")
    md = (tmp_path / "p.md").read_text("utf-8")
    assert md.startswith("# New title") and "again" not in md and md.index("| 1 | 2 | 3 |") < md.index("Mon, am")
    with page.expect_download() as d:  # one part on its own, in its own format
        page.locator("#review .part").nth(2).locator("button[data-format=drawio]").click()
    assert d.value.suggested_filename == "generated-page-part3.drawio"


def everything(doc):
    words = " ".join(b.text for p in doc.parts if p.text for b in p.text.blocks)
    return re.sub(r"\s+", " ", words).casefold(), [canonical(e.latex) for p in doc.parts if p.math for e in p.math.equations]


def export_all(doc, folder):
    for fmt in FORMATS["mixed"]:
        assert save(doc, folder, fmt).stat().st_size > 100


@pytest.mark.live
def test_live_generated_page(tmp_path):
    _, doc = read_photo(GENERATED)
    words, formulas = everything(doc)
    print([p.type for p in doc.parts], words, formulas, doc.warnings)
    assert [p.type for p in doc.parts] == ["text", "math", "text", "table"]
    assert words == "kinetic energy a moving body has the energy we measured these speeds:"
    assert formulas == [canonical(r"E = \frac{1}{2} m v^2")]
    assert doc.parts[3].table.grid() == [["Run", "Mass", "Speed"], ["1", "20", "3.5"], ["2", "40", "2.8"], ["3", "60", "1.9"]]
    export_all(doc, tmp_path)


@pytest.mark.live
@pytest.mark.skipif(not FARADAY.exists(), reason="private sample, only on the author's computer")
def test_live_handwritten_notes(tmp_path):
    _, doc = read_photo(FARADAY)
    words, formulas = everything(doc)
    print([p.type for p in doc.parts], words, formulas, doc.warnings)
    assert "faraday" in words and "convention" in words
    assert any("frac" in f and "Phi" in f for f in formulas) and any("iint" in f for f in formulas)
    # Both sketches, each from its own place: a wrong box once cut out the page header instead.
    sketches = [p.box for p in doc.parts if p.type in ("image", "diagram")]
    for x, y in ((0.67, 0.45), (0.78, 0.59)):
        assert any(b.x <= x <= b.x + b.w and b.y <= y <= b.y + b.h for b in sketches), sketches
    export_all(doc, tmp_path)


@pytest.mark.live
@pytest.mark.parametrize("name", ["Screenshot 2026-12-20 031955.png", "WhatsApp Image 2026-12-20 at 3.12.42 AM.jpeg"])
def test_live_flowchart_next_to_a_chart(name, tmp_path):
    _, doc = read_photo(SAMPLES / "diagrams" / name)
    print([p.type for p in doc.parts], [c.chart.model_dump() for c in doc.parts if c.chart], doc.warnings)
    assert sorted(p.type for p in doc.parts if p.type != "text") == ["chart", "diagram", "diagram"]
    export_all(doc, tmp_path)


STYLED = mixed(Document(type="text", text=Text(blocks=[
    Block(kind="heading", text="", runs=[Run(text="Big ", size=24), Run(text="idea", italic=True, color="#2563eb")]),
    Block(text="", runs=[Run(text="Plain, "), Run(text="bold", bold=True), Run(text=" and "), Run(text="code", font="mono", underline=True)])])),
    maths("x^2"))


def test_styles_in_markdown_latex_and_pdf(tmp_path):
    md = save(STYLED, tmp_path, "md").read_text("utf-8")
    assert md.startswith("# Big *idea*\n\nPlain, **bold** and code")
    tex = save(STYLED, tmp_path, "tex").read_text("utf-8")
    assert r"\section*{{\fontsize{24}{29}\selectfont Big} \textcolor[HTML]{2563EB}{\textit{idea}}}" in tex
    assert r"Plain, \textbf{bold} and {\ttfamily \underline{code}}" in tex
    from paperos.exporters.page import _html_text
    html = _html_text(STYLED.parts[0].text)
    assert '<span style="color:#2563eb"><i>idea</i></span>' in html and "<b>bold</b>" in html and "font-family:'Courier New'" in html


def test_bad_colours_and_fonts_are_refused():
    for bad in ({"color": "red;background:url(x)"}, {"font": "Wingdings"}, {"size": 400}):
        assert client.post("/api/export/md", json=mixed(Document(type="text", text=Text(
            blocks=[Block(runs=[Run.model_construct(text="a", **bad)])]))).model_dump()).status_code == 422
