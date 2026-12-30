"""The page that comes out has the sizes and places of the paper."""
import base64
import io
import re

import docx
import pytest
from docx.shared import Mm
from PIL import Image
from pypdf import PdfReader

from conftest import SAMPLES
from paperos.exporters import paper
from paperos.exporters.browser import find_browser
from paperos.exporters.page import preview
from paperos.model import Box, Document
from test_mixed import CHART, DIAGRAM, PDFLATEX, SPANS, maths, mixed, save, table, text


def at(part, x, y, w, h, **more):
    return part.model_copy(update={"box": Box(x=x, y=y, w=w, h=h), **more}, deep=True)


def photo(width=300, height=200):
    out = io.BytesIO()
    Image.new("RGB", (width, height), "#88aabb").save(out, "JPEG")
    return Document(type="image", picture=base64.b64encode(out.getvalue()).decode())


WORDS = text(("heading", "Loi de Faraday"), ("paragraph", "soit e fem induit par le phénomène d'induction en convention générateur"))


def portrait():
    """A big chart, a small table next to a diagram, on A4 paper."""
    return mixed(at(WORDS, .08, .05, .8, .1), at(maths(r"e = -\frac{d\Phi}{dt}"), .1, .17, .3, .06), at(DIAGRAM, .05, .27, .55, .22),
                 at(table(["a", "b"], ["1", "2"], ["3", "4"]), .68, .33, .2, .09), at(CHART, .05, .55, .88, .3), at(photo(), .1, .87, .2, .09),
                 sheets=[(1000, 1414)])


def test_sizes_and_places_in_millimetres():
    (sheet,) = paper.sheets(portrait())
    assert (sheet.width, sheet.height) == paper.A4
    words, equation, pair, chart, picture = sheet.lines
    assert abs(words.columns[0].left - (.08 * 210 - paper.MARGIN)) < 1.5
    drawing, small = (c.items[0] for c in pair.columns)
    assert abs(small.width - .2 * 210) < 2 and abs(small.height - .09 * 297) < 2
    assert abs(chart.columns[0].items[0].width - .88 * 210) < 6
    assert chart.columns[0].items[0].width > 4 * small.width, "the big chart stays big, the small table small"
    assert abs(small.gap - .06 * 297) < 2, "the table starts lower than the diagram next to it"
    assert abs(pair.gap - .04 * 297) < 4
    assert drawing.part.type == "diagram"


def test_letters_are_as_large_as_the_writing():
    def size(h):
        return paper.sheets(mixed(at(WORDS, .1, .1, .8, h), at(CHART, .1, .6, .8, .3), sheets=[(1000, 1414)]))[0].lines[0].columns[0].items[0].size
    assert 8 <= size(.03) < size(.06) < size(.12) <= 18


def test_a_wide_photo_gives_a_wide_page_and_unknown_sizes_change_nothing():
    wide = mixed(at(CHART, .05, .1, .4, .5), at(SPANS, .55, .1, .35, .4), sheets=[(1414, 1000)])
    assert paper.sheets(wide)[0].wide
    assert paper.sheets(mixed(CHART, SPANS, sheets=[(1414, 1000)])) is None
    assert paper.sheets(wide.model_copy(update={"sheets": []})) is None
    assert paper.sheets(wide.model_copy(update={"arrange": "clean"})) is None


def test_long_text_never_leaves_the_sheet_when_white_space_can_give_way():
    full = mixed(at(text(*[("paragraph", "word " * 60)] * 12), .1, .05, .8, .2), at(CHART, .1, .5, .8, .3), sheets=[(1000, 1414)])
    (sheet,) = paper.sheets(full)
    words, chart = (line.columns[0].items[0] for line in sheet.lines)
    assert chart.height > 85 and sheet.lines[1].gap < .25 * 297 * .8, "the white space gave way, not the chart"
    assert sheet.lines[0].gap + words.filled + sheet.lines[1].gap + chart.height <= 277


def test_a_sheet_that_is_too_full_becomes_smaller_instead_of_a_second_page():
    full = mixed(at(CHART, .1, .02, .8, .3), at(text(*[("paragraph", "word " * 60)] * 14), .1, .33, .8, .3), at(CHART, .1, .65, .8, .33),
                 sheets=[(1000, 1414)])
    (sheet,) = paper.sheets(full)
    used = sum(line.gap + max(line.height, sum(i.gap + max(i.height, i.filled) for i in line.columns[0].items)) for line in sheet.lines)
    assert used <= 277 and all(i.size >= 6 for line in sheet.lines for i in line.columns[0].items)


def test_word_keeps_the_sizes(tmp_path):
    page = portrait()
    page.parts += [at(CHART, .05, .1, .4, .5, page=1), at(SPANS, .55, .1, .35, .4, page=1)]
    page.sheets.append((1414, 1000))
    doc = docx.Document(save(page, tmp_path, "docx"))
    assert [round(s.page_width / Mm(1)) for s in doc.sections] == [210, 297]
    assert abs(doc.inline_shapes[1].width / Mm(1) - .88 * 210) < 6, "the chart"
    words = next(p for p in doc.paragraphs if p.text.startswith("soit"))
    assert words.runs[0].font.size.pt >= 8 and words.paragraph_format.left_indent > Mm(5)


@pytest.mark.skipif(not find_browser(), reason="No browser installed: PDF NOT tested")
def test_pdf_has_one_page_for_each_photo(tmp_path):
    page = portrait()
    page.parts += [at(CHART, .05, .1, .4, .5, page=1), at(SPANS, .55, .1, .35, .4, page=1)]
    page.sheets.append((1414, 1000))
    pages = PdfReader(save(page, tmp_path, "pdf")).pages
    assert [p.mediabox.width > p.mediabox.height for p in pages] == [False, True]


@pytest.mark.skipif(not PDFLATEX, reason="No LaTeX engine installed: compilation NOT tested")
def test_latex_compiles_with_sizes(tmp_path):
    import subprocess
    import zipfile
    with zipfile.ZipFile(save(portrait(), tmp_path, "tex")) as z:
        z.extractall(tmp_path)
    run = subprocess.run([PDFLATEX, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", "page.tex"],
                         cwd=tmp_path, capture_output=True, timeout=300)
    assert run.returncode == 0, run.stdout.decode("utf-8", "replace")[-1500:]
    assert len(PdfReader(tmp_path / "page.pdf").pages) == 1


def test_browser_move_and_resize_on_the_page(page, fake_reader):
    fake_reader(portrait())
    page.set_input_files("#drop input", SAMPLES / "whiteboard" / "wb-flowchart.jpg")
    spot = page.locator(".spot[data-kind=table]")
    spot.wait_for()
    order = lambda: page.locator("#review .part h2").all_inner_texts()
    assert order()[3] == "4. Table"
    before = spot.bounding_box()
    spot.scroll_into_view_if_needed()
    before = spot.bounding_box()
    corner = (before["x"] + before["width"], before["y"] + before["height"])
    page.mouse.move(*corner)
    page.mouse.down()
    page.mouse.move(corner[0] + 30, corner[1] + 10, steps=4)
    page.mouse.up()
    page.wait_for_function(f"document.querySelector('.spot[data-kind=table]').offsetWidth > {before['width'] + 15}")
    now = spot.bounding_box()
    page.mouse.move(now["x"] + 20, now["y"] + 10)
    page.mouse.down()
    page.mouse.move(now["x"] + 20, now["y"] - 230, steps=5)
    page.mouse.up()
    page.wait_for_function("document.querySelector('#review .part h2').textContent.includes('Table') || "
                           "[...document.querySelectorAll('#review .part h2')].findIndex((h) => h.textContent.includes('Table')) < 3")
    page.select_option("select[aria-label='Page layout']", "clean")
    page.wait_for_function("document.querySelector('.pages').hidden")


def test_preview_carries_no_script_of_the_photo():
    html = preview(mixed(at(text(("paragraph", "<script>boom()</script>")), .1, .1, .5, .1), at(CHART, .1, .4, .5, .3), sheets=[(1000, 1414)]))
    assert "<script" not in html and re.search(r'data-part="2"', html)
