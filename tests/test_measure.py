"""Sizes come from the ink: boxes that fit the writing, table columns between the drawn lines, shapes as large as on paper."""
import numpy as np
import pytest
from PIL import Image, ImageDraw

from conftest import SAMPLES
from paperos.exporters import paper
from paperos.exporters.browser import find_browser
from paperos.exporters.diagram import LARGE, SMALL, bounds, font_size
from paperos.measure import measure, shapes
from paperos.model import Box, Code, CodeLine, Diagram, Document, Edge, Node
from test_mixed import mixed, save, table, text

BLUE = "#26308f"
CODE = Document(type="code", code=Code(language="python", lines=[CodeLine(text=t) for t in (
    "def area(r):", "    # the surface", "    return 3.14 * r * r * something", "print(area(2))")]))


def sheet_of_paper() -> Image.Image:
    """Ruled paper with a title, a circle and a table with a narrow first column."""
    page = Image.new("RGB", (800, 1130), (240, 236, 222))
    pen = ImageDraw.Draw(page)
    for y in range(60, 1100, 45):
        pen.line((40, y, 760, y), fill=(190, 186, 176), width=2)
    pen.line((100, 100, 380, 130), fill=BLUE, width=5)
    pen.ellipse((200, 250, 500, 450), outline=BLUE, width=4)
    pen.rectangle((100, 700, 700, 900), outline=BLUE, width=4)
    for x in (220, 520):
        pen.line((x + 6, 700, x - 6, 900), fill=BLUE, width=4)  # drawn by hand: never quite upright
    pen.line((100, 760, 700, 766), fill=BLUE, width=4)
    return page


def loose(part, x, y, w, h, off=16):
    """A box as the reader gives it: too large on every side."""
    return part.model_copy(update={"box": Box(x=(x - off) / 800, y=(y - off) / 1130, w=(w + 2 * off) / 800, h=(h + 2 * off) / 1130)}, deep=True)


def test_boxes_fit_the_ink_and_columns_the_drawn_lines():
    circle = Document(type="diagram", diagram=Diagram(width=300, height=200, nodes=[Node(id="a", text="A", shape="ellipse", x=0, y=0, w=300, h=200)]))
    page = mixed(loose(text(("heading", "Title")), 100, 100, 280, 30), loose(circle, 200, 250, 300, 200),
                 loose(table(["a", "bb", "c"], ["1", "2", "3"]), 100, 700, 600, 200), sheets=[(800, 1130)])
    measure(page, sheet_of_paper())
    for part, (x, y, w, h) in zip(page.parts, ((100, 100, 280, 30), (200, 250, 300, 200), (100, 700, 600, 200))):
        b = part.box
        assert np.allclose((b.x * 800, b.y * 1130, b.w * 800, b.h * 1130), (x, y, w, h), atol=8), part.type
    grid = page.parts[2].table
    assert grid.widths == pytest.approx([.2, .5, .3], abs=.02) and grid.heights == pytest.approx([.31, .69], abs=.03)


def test_a_table_without_lines_is_not_guessed():
    blank = Image.new("RGB", (800, 1130), (240, 236, 222))
    page = mixed(loose(table(["a", "b"], ["1", "2"]), 100, 700, 600, 200), sheets=[(800, 1130)])
    before = page.parts[0].box
    measure(page, blank)
    assert page.parts[0].box == before and page.parts[0].table.widths == [] == page.parts[0].table.heights


def test_an_added_column_is_not_squeezed_into_the_measured_ones():
    t = table(["a", "b"], ["1", "2"]).table
    t.widths = [.2, .8]
    assert paper.column_shares(t) == [.2, .8]
    for row in t.rows:
        row.append(row[0].model_copy())
    assert paper.column_shares(t) == pytest.approx([1 / 3] * 3)


def test_shapes_keep_their_size_and_the_letters_fit():
    def drawing(w):
        return Diagram(width=400, height=300, nodes=[Node(id="a", text="web Development", shape="ellipse", x=0, y=0, w=w, h=92),
                                                      Node(id="b", text="AI", shape="ellipse", x=250, y=0, w=114, h=93)])
    assert drawing(126).tidy().nodes[0].w == 126, "not stretched to fit its words"
    assert SMALL < font_size(drawing(126)) < font_size(drawing(200)) <= LARGE
    assert drawing(30).tidy().nodes[0].w > 60, "but never too small to read"


def test_shapes_take_the_size_of_their_outline():
    page = Image.new("RGB", (1000, 600), (240, 236, 222))
    pen = ImageDraw.Draw(page)
    pen.ellipse((100, 100, 300, 280), outline=BLUE, width=4)
    pen.text((180, 180), "Data", fill=BLUE)
    pen.rectangle((600, 120, 860, 260), outline=BLUE, width=4)
    pen.line((300, 190, 600, 190), fill=BLUE, width=4)
    pen.arc((400, 400, 600, 560), 0, 250, fill=BLUE, width=4)  # drawn in a hurry: not closed
    read = Diagram(width=1000, height=600, nodes=[
        Node(id="a", text="Data", shape="ellipse", x=110, y=140, w=180, h=90), Node(id="b", text="B", x=620, y=100, w=200, h=150),
        Node(id="c", text="C", shape="ellipse", x=390, y=410, w=200, h=120)], edges=[Edge(source="a", target="b")])
    a, b, c = shapes(read, page).nodes
    assert np.allclose((a.x, a.w, a.h, b.x, b.w, b.h), (100, 200, 180, 600, 260, 140), atol=8)
    assert np.allclose((c.w, c.h), (200, 160), atol=10)
    blank = Image.new("RGB", (1000, 600), (240, 236, 222))
    assert shapes(read.model_copy(deep=True), blank) == read, "nothing to measure"


def test_overlapping_circles_stay_as_they_were_read():
    page = Image.new("RGB", (600, 400), "white")
    pen = ImageDraw.Draw(page)
    pen.ellipse((100, 100, 320, 300), outline=BLUE, width=4)
    pen.ellipse((240, 100, 460, 300), outline=BLUE, width=4)
    venn = Diagram(width=600, height=400, nodes=[Node(id=i, shape="ellipse", x=x, y=100, w=220, h=200) for i, x in (("a", 100), ("b", 240))])
    assert [(n.x, n.w) for n in shapes(venn, page).nodes] == [(100, 220), (240, 220)]


def test_a_label_or_loop_outside_the_shapes_is_inside_the_picture():
    d = Diagram(width=300, height=200, nodes=[Node(id="a", text="A", x=0, y=50, w=80, h=50)],
                edges=[Edge(source="a", target="a", label="again and again")])
    x0, y0, x1, _ = bounds(d, 0)
    assert x1 >= 110 and y0 <= 36


def test_code_is_as_tall_as_it_was_written():
    page = mixed(CODE.model_copy(update={"box": Box(x=.1, y=.2, w=.8, h=.2)}), text(("paragraph", "x")), sheets=[(1000, 1414)])
    item = paper.sheets(page)[0].lines[0].columns[0].items[0]
    assert item.height == pytest.approx(.2 * 297, abs=2) and item.filled == pytest.approx(item.height, abs=1) and item.size > 14


@pytest.mark.skipif(not find_browser(), reason="No browser installed: PDF NOT tested")
def test_long_code_lines_do_not_wrap_in_the_pdf(tmp_path):
    from pypdf import PdfReader

    page = mixed(CODE.model_copy(update={"box": Box(x=.1, y=.2, w=.5, h=.3)}), text(("paragraph", "x")), sheets=[(1000, 1414)])
    lines = PdfReader(save(page, tmp_path, "pdf")).pages[0].extract_text().splitlines()
    assert any("return" in line and "something" in line for line in lines), lines


def test_measuring_real_samples_never_loses_a_part():
    page = mixed(text(("heading", "x")).model_copy(update={"box": Box(x=.05, y=.05, w=.9, h=.4)}), sheets=[(10, 10)])
    for name in ("mixed/generated-page.jpg", "code/generated-python.jpg", "whiteboard/wb-notes.jpg"):
        again = page.model_copy(deep=True)
        measure(again, Image.open(SAMPLES / name))
        assert again.parts[0].box.w > .3 and again.parts[0].box.h > .1
