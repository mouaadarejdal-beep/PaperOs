"""The photo itself as a witness: OpenCV follows the ink between shapes. Also: curves in every format, and draw.io both ways."""
import base64
import json
import zlib
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from conftest import SAMPLES
from paperos import ink
from paperos.exporters.diagram import DrawioError, drawio_text, from_drawio, svg_text, to_pdf
from paperos.exporters.tikz import diagram as tikz_diagram
from paperos.model import UNSURE_BELOW, Diagram, Document, Edge, Node
from paperos.server import app

client = TestClient(app)
RED, BLUE = "#c02020", "#2040c0"


def photo(ruled=False):
    """Four boxes. A -> B with a head, B - D without, A -> C as a red curve, and nothing between C and D."""
    page = Image.new("RGB", (1000, 800), "#f4f1ea")
    pen = ImageDraw.Draw(page)
    if ruled:
        for y in range(40, 800, 48):
            pen.line((0, y, 1000, y + 6), fill="#8a93a5", width=2)
    for x, y in ((100, 100), (700, 100), (100, 550), (700, 550)):
        pen.rectangle((x, y, x + 180, y + 100), outline=BLUE, width=5)
    pen.line((290, 150, 690, 150), fill="#222222", width=5)
    pen.polygon([(690, 150), (662, 136), (662, 164)], fill="#222222")
    pen.line((790, 210, 790, 540), fill="#222222", width=5)
    pen.arc((30, 175, 330, 575), 100, 260, fill=RED, width=5) if False else pen.line(
        [(190 + 160 * (1 - ((t - 50) / 50) ** 2), 210 + 330 * t / 100) for t in range(101)], fill=RED, width=5)
    return page


def diagram(*edges):
    nodes = [Node(id=i, text=i, x=x, y=y, w=165, h=112) for i, x, y in (("A", 108, 92), ("B", 705, 95), ("C", 95, 545), ("D", 706, 553))]
    return Document(type="diagram", diagram=Diagram(width=1000, height=800, nodes=nodes, edges=[Edge(**e) for e in edges]))


def flagged(doc):
    return [(e.source, e.target) for e in doc.diagram.edges if e.confidence < UNSURE_BELOW]


@pytest.mark.parametrize("ruled", [False, True])
def test_real_lines_pass_and_invented_ones_are_highlighted(ruled):
    doc = diagram(dict(source="A", target="B"), dict(source="B", target="D", arrow="none"), dict(source="A", target="C", arrow="none"),
                  dict(source="C", target="D"))
    ink.check(doc, photo(ruled))
    assert flagged(doc) == [("C", "D")]
    assert len(doc.diagram.edges) == 4, "nothing is ever removed"


def test_arrowheads_that_contradict_the_photo_are_highlighted():
    for wrong in (dict(source="B", target="A"), dict(source="A", target="B", arrow="none"), dict(source="B", target="D")):
        doc = diagram(wrong)
        ink.check(doc, photo())
        assert flagged(doc) == [(wrong["source"], wrong["target"])], wrong


def test_boxes_colours_and_curves_come_from_the_ink():
    doc = diagram(dict(source="A", target="B"), dict(source="A", target="C", arrow="none"))
    ink.check(doc, photo())
    a, (straight, curve) = doc.diagram.nodes[0], doc.diagram.edges
    assert abs(a.x - 100) < 6 and abs(a.w - 180) < 10, "the box follows the drawn outline"
    assert int(a.stroke[5:], 16) > int(a.stroke[1:3], 16) + 60 and straight.color is None and straight.via == []
    assert int(curve.color[1:3], 16) > int(curve.color[5:], 16) + 60
    assert len(curve.via) == 3 and max(x for x, _ in curve.via) > 300


def test_a_photo_that_shows_nothing_says_so_instead_of_highlighting_everything():
    doc = diagram(*(dict(source=a, target=b) for a, b in ("AB", "BD", "AC", "CD")))
    ink.check(doc, Image.new("RGB", (1000, 800), "white"))
    assert flagged(doc) == [] and "too faint" in doc.warnings[0]


CURVED = Diagram(width=600, height=400, nodes=[Node(id="a", text="A <b>", x=30, y=40, w=120, h=60, fill="#ffd6d6", stroke="#e5484d"),
    Node(id="b", text="B", shape="diamond", x=400, y=40, w=120, h=90), Node(id="c", text="DB", shape="cylinder", x=200, y=250, w=90, h=80),
    Node(id="d", text="Me", shape="person", x=420, y=250, w=40, h=80), Node(id="e", shape="ellipse", x=30, y=250, w=90, h=90)],
    edges=[Edge(source="a", target="b", via=[(200, 150), (275, 170), (350, 150)], label="yes", dashed=True, color="#2563eb"),
           Edge(source="b", target="c", arrow="both"), Edge(source="c", target="d", arrow="none")])


def test_curves_are_drawn_in_every_format(tmp_path):
    assert svg_text(CURVED).count("<line") > 20 and tikz_diagram(CURVED).count("\\draw") > 20
    to_pdf(CURVED, tmp_path / "d.pdf")
    xml = drawio_text(CURVED)
    assert "curved=1" in xml and xml.count("<mxPoint") == 3


def test_drawio_and_back():
    got, lost = from_drawio(drawio_text(CURVED))
    assert lost == 0
    assert [(n.text, n.shape, n.fill, n.stroke, n.w, n.h) for n in got.nodes] == [(n.text, n.shape, n.fill, n.stroke, n.w, n.h) for n in CURVED.nodes]
    names = {n.id: i for i, n in enumerate(got.nodes)}
    assert [(names[e.source], names[e.target], e.arrow, e.label, e.dashed, e.color, len(e.via)) for e in got.edges] == [
        (0, 1, "forward", "yes", True, "#2563eb", 3), (1, 2, "both", "", False, None, 0), (2, 3, "none", "", False, None, 0)]


def test_what_drawio_itself_writes_is_understood():
    model = ('<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
             '<mxCell id="g" vertex="1" parent="1" style="group"><mxGeometry x="100" y="50" width="300" height="200" as="geometry"/></mxCell>'
             '<mxCell id="a" value="One&lt;br&gt;two &amp;amp; three" style="rounded=1;html=1;" vertex="1" parent="g"><mxGeometry x="10" y="10" width="80" height="40" as="geometry"/></mxCell>'
             '<mxCell id="b" value="B" style="ellipse;html=1;" vertex="1" parent="1"><mxGeometry x="310" y="60" width="80" height="40" as="geometry"/></mxCell>'
             '<mxCell id="x" style="startArrow=classic;endArrow=none;" edge="1" parent="1" source="a" target="b"><mxGeometry relative="1" as="geometry"/></mxCell>'
             '<mxCell id="l" value="hello" style="edgeLabel;html=1;" vertex="1" connectable="0" parent="x"><mxGeometry as="geometry"/></mxCell>'
             '<mxCell id="y" edge="1" parent="1" source="a"><mxGeometry relative="1" as="geometry"/></mxCell></root></mxGraphModel>')
    pack = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = base64.b64encode(pack.compress(quote(model, safe="").encode()) + pack.flush()).decode()
    for xml in (f"<mxfile><diagram>{model}</diagram></mxfile>", f"<mxfile><diagram>{packed}</diagram></mxfile>"):
        d, lost = from_drawio(xml)
        assert [(n.text, n.shape) for n in d.nodes] == [("One\ntwo & three", "rounded"), ("B", "ellipse")] and lost == 1
        assert d.nodes[1].x - d.nodes[0].x == 200, "places inside a group are relative to it"
        assert [(e.source, e.target, e.arrow, e.label) for e in d.edges] == [("b", "a", "forward", "hello")]


@pytest.mark.parametrize("xml", ["", "<a", "<mxfile/>", "<mxfile><diagram>!!!</diagram></mxfile>", "<!DOCTYPE x [<!ENTITY a 'b'>]><mxfile/>"])
def test_a_bad_drawio_file_is_refused_in_plain_words(xml):
    with pytest.raises(DrawioError):
        from_drawio(xml)
    assert "draw.io" in client.post("/api/from-drawio", json={"xml": xml}).json()["detail"]


def show(page, fake_reader):
    fake_reader(Document(type="diagram", diagram=CURVED))
    page.set_input_files("input[type=file]", SAMPLES / "whiteboard" / "wb-flowchart.jpg")
    page.wait_for_selector("#review .board .joint-link")


def test_browser_curves_and_drawio_link(page, fake_reader):
    show(page, fake_reader)
    path = page.locator("[model-id='e:0'] [joint-selector=line]").get_attribute("d")
    assert "C" in path, "drawn as a curve"
    page.context.route("https://app.diagrams.net/**", lambda r: r.fulfill(body="ok"))
    with page.context.expect_page() as new:
        page.click("#exports button[data-format=open-drawio]")
    new.value.wait_for_url("https://app.diagrams.net/**")
    from urllib.parse import unquote
    value = json.loads(unquote(new.value.url.split("#create=")[1]))
    assert value["type"] == "xml" and len(from_drawio(value["data"])[0].nodes) == 5


def test_browser_edit_in_the_drawio_frame(page, fake_reader):
    """A stand-in for draw.io's page speaks its protocol: init, load, save."""
    show(page, fake_reader)
    page.route("https://embed.diagrams.net/**", lambda r: r.fulfill(content_type="text/html", body="""<script>
      addEventListener("message", (e) => { const m = JSON.parse(e.data);
        if (m.action === "load") parent.postMessage(JSON.stringify({ event: "save", xml: m.xml.replace('value="DB"', 'value="Changed"') }), "*"); });
      parent.postMessage(JSON.stringify({ event: "init" }), "*");</script>"""))
    page.click(".board button[title='Edit in draw.io, here']")
    page.wait_for_function("document.querySelector('.board').textContent.includes('Changed')")
    assert page.locator(".drawio").count() == 0
    page.locator(".board").press("Control+z")
    page.wait_for_function("document.querySelector('.board').textContent.includes('DB')")


def test_two_drawings_read_as_one_are_read_again_apart(monkeypatch):
    from paperos.model import Look
    from paperos.pipeline import read_photo

    confused = diagram(*(dict(source=a, target=b, confidence=0.5) for a, b in ("AB", "BD", "AC", "CD")))
    apart = Document(type="mixed", parts=[diagram(dict(source="A", target="B")), diagram(dict(source="C", target="D"))])

    class Reader:
        asked, found = [], 2
        def look(self, image): return Look(type="diagram")
        def drawings(self, image): return self.found
        def read(self, image, kind, detail=None):
            self.asked.append(kind)
            return (apart if kind == "mixed" else confused).model_copy(deep=True)

    reader = Reader()
    monkeypatch.setattr("paperos.pipeline.get_reader", lambda: reader)
    assert len(read_photo(photo())[1].parts) == 2 and reader.asked == ["diagram", "mixed"]
    assert read_photo(photo(), "diagram")[1].type == "diagram", "the user's own choice is kept"
    reader.found = 1
    assert read_photo(photo())[1].type == "diagram"
