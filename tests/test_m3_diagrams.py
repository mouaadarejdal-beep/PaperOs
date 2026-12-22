"""Milestone 3: diagrams -> draw.io, SVG, PDF."""
import io
import json
import re
import xml.etree.ElementTree as ET

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from conftest import SAMPLES, expected
from paperos.checks import CheckedReader
from paperos.exporters.diagram import svg_text, to_drawio, to_pdf, to_svg
from paperos.model import UNSURE_BELOW, Diagram, Document, Edge, Node
from paperos.pipeline import read_photo
from paperos.server import app

client = TestClient(app)
DIAGRAMS = {k: v for k, v in expected("diagrams").items() if not k.startswith("_")}


def node(id, text, x=0, y=0, shape="rectangle"):
    return Node(id=id, text=text, shape=shape, x=x, y=y, w=120, h=60)


FLOW = Diagram(width=800, height=600, nodes=[
    node("a", "Start", 100, 20), node("b", "ok?", 100, 150, "diamond"),
    node("c", 'Fail <b> & "é"', 400, 150), node("d", "DB", 100, 300, "cylinder"), node("e", "User", 400, 300, "person"),
    node("f", "", 600, 300, "ellipse"),
], edges=[Edge(source="a", target="b"), Edge(source="b", target="c", label="no"),
          Edge(source="b", target="d", label="yes", arrow="both"), Edge(source="d", target="e", arrow="none")])


def cells(path):
    return {c.get("id"): c for c in ET.parse(path).iter("mxCell")}


def test_drawio_is_editable_and_connected(tmp_path):
    out = tmp_path / "d.drawio"
    to_drawio(FLOW, out)
    c = cells(out)
    shapes = [x for x in c.values() if x.get("vertex") == "1"]
    arrows = [x for x in c.values() if x.get("edge") == "1"]
    assert sorted(x.get("value") for x in shapes) == sorted(n.text for n in FLOW.nodes)
    assert [(c[a.get("source")].get("value"), c[a.get("target")].get("value"), a.get("value")) for a in arrows] == [
        ("Start", "ok?", ""), ("ok?", 'Fail <b> & "é"', "no"), ("ok?", "DB", "yes"), ("DB", "User", "")]
    assert "html=1" not in out.read_text("utf-8"), "labels are plain text"
    styles = [a.get("style") for a in arrows]
    assert "endArrow=classic" in styles[0] and "startArrow=classic" in styles[2] and "endArrow=none" in styles[3]


def test_svg_has_every_label_and_no_injected_markup(tmp_path):
    out = tmp_path / "d.svg"
    to_svg(FLOW, out)
    root = ET.parse(out).getroot()
    text = " ".join("".join(t.itertext()) for t in root.iter("{http://www.w3.org/2000/svg}text"))
    for word in ("Start", "ok?", "Fail", "<b>", '"é"', "DB", "User", "no", "yes"):
        assert word in text


def test_pdf_has_selectable_labels(tmp_path):
    out = tmp_path / "d.pdf"
    to_pdf(FLOW, out)
    pages = PdfReader(out).pages
    assert len(pages) == 1
    text = pages[0].extract_text()
    for word in ("Start", "ok?", "é", "DB", "yes"):
        assert word in text


def test_arrow_to_a_missing_shape_is_dropped_not_crashing(tmp_path):
    d = Diagram(width=100, height=100, nodes=[node("a", "A")], edges=[Edge(source="a", target="zzz")])
    for write, ext in ((to_drawio, "drawio"), (to_svg, "svg"), (to_pdf, "pdf")):
        write(d, tmp_path / f"d.{ext}")
    assert not [c for c in cells(tmp_path / "d.drawio").values() if c.get("edge")]


def test_almost_aligned_shapes_are_aligned():
    d = Diagram(width=1000, height=1000, nodes=[node("a", "A", 100, 100), node("b", "B", 108, 400), node("c", "C", 500, 395)])
    t = d.tidy()
    a, b, c = t.nodes
    assert a.x + a.w / 2 == pytest.approx(b.x + b.w / 2)
    assert b.y + b.h / 2 == pytest.approx(c.y + c.h / 2)
    assert abs(c.x - 500) < 10


def test_two_reads_that_disagree_on_an_arrow_flag_it():
    one = Document(type="diagram", diagram=Diagram(width=800, height=600, nodes=FLOW.nodes, edges=[Edge(source="a", target="b"), Edge(source="b", target="c")]))
    two = one.model_copy(deep=True)
    two.diagram.edges[1] = Edge(source="c", target="b")
    for n in two.diagram.nodes:  # the second model uses other ids
        n.id = "n" + n.id
    for e in two.diagram.edges:
        e.source, e.target = "n" + e.source, "n" + e.target
    fake = lambda d: type("R", (), {"read": lambda s, i, k: d})()
    got = CheckedReader(fake(one), fake(two)).read(None, "diagram")
    assert [e.confidence < UNSURE_BELOW for e in got.diagram.edges] == [False, True]
    assert any("ok?" in w for w in got.warnings), "the arrow only the second read saw is mentioned"


def test_arrow_only_one_read_saw_is_added_and_flagged():
    one = Document(type="diagram", diagram=FLOW.model_copy(update={"edges": FLOW.edges[:3]}))
    fake = lambda d: type("R", (), {"read": lambda s, i, k: d.model_copy(deep=True)})()
    d = CheckedReader(fake(one), fake(Document(type="diagram", diagram=FLOW))).read(None, "diagram").diagram
    assert [(e.source, e.target) for e in d.edges if e.confidence < UNSURE_BELOW] == [("d", "e")]


def test_shape_only_one_read_saw_is_added_and_flagged():
    one = Document(type="diagram", diagram=FLOW.model_copy(update={"nodes": FLOW.nodes[:3], "edges": FLOW.edges[:2]}))
    two = Document(type="diagram", diagram=FLOW)
    fake = lambda d: type("R", (), {"read": lambda s, i, k: d.model_copy(deep=True)})()
    d = CheckedReader(fake(one), fake(two)).read(None, "diagram").diagram
    assert [n.text for n in d.nodes if n.confidence < UNSURE_BELOW] == ["DB", "User", ""]
    assert len(d.edges) == 4 and [e.confidence < UNSURE_BELOW for e in d.edges] == [False, False, True, True]


def test_browser_edit_diagram(page, fake_reader, tmp_path):
    fake_reader(Document(type="diagram", diagram=FLOW))
    page.set_input_files("input[type=file]", SAMPLES / "diagrams" / next(iter(DIAGRAMS)))
    page.wait_for_selector("#review .board .joint-element")
    start = page.locator(".joint-element[model-id='n:a']")
    start.dblclick()  # rename in place
    page.fill(".board .label-editor", "Begin")
    page.keyboard.press("Enter")
    page.wait_for_function("document.querySelector(\"[model-id='n:a']\").textContent.includes('Begin')")
    start.click()  # colour it and move it
    page.locator(".board .context .swatch").nth(1).click()
    box = start.bounding_box()
    page.mouse.move(box["x"] + 10, box["y"] + 10)
    page.mouse.down()
    page.mouse.move(box["x"] + 70, box["y"] + 10, steps=6)
    page.mouse.up()
    page.locator(".joint-link[model-id='e:0'] [joint-selector=wrapper]").click(force=True)
    page.click(".board .context button[title=Reverse]")
    page.click(".board .context button[title='Dashed line']")
    with page.expect_download() as d:
        page.click("button[data-format=drawio]")
    d.value.save_as(tmp_path / "d.drawio")
    c = cells(tmp_path / "d.drawio")
    first = next(x for x in c.values() if x.get("edge"))
    assert (c[first.get("source")].get("value"), c[first.get("target")].get("value")) == ("ok?", "Begin")
    assert "dashed=1" in first.get("style")
    begin = next(x for x in c.values() if x.get("value") == "Begin")
    assert "fillColor=#fde3c6" in begin.get("style") and float(begin[0].get("x")) > 100 + 30


def test_browser_diagram_add_connect_undo(page, fake_reader, tmp_path):
    fake_reader(Document(type="diagram", diagram=FLOW))
    page.set_input_files("input[type=file]", SAMPLES / "diagrams" / next(iter(DIAGRAMS)))
    page.wait_for_selector("#review .board .joint-element")
    assert page.locator("#doubts").text_content() == ""
    page.click(".board .shapes button[data-shape=ellipse]")
    area = page.locator(".board .canvas").bounding_box()
    page.mouse.click(area["x"] + 40, area["y"] + area["height"] - 60)
    assert page.locator(".board .joint-element").count() == 7
    handle = page.locator(".board .joint-tool[data-tool-name=connect]").first.bounding_box()  # the connect handle
    target = page.locator(".joint-element[model-id='n:c']").bounding_box()
    page.mouse.move(handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2)
    page.mouse.down()
    page.mouse.move(target["x"] + target["width"] / 2, target["y"] + target["height"] / 2, steps=8)
    page.mouse.up()
    page.wait_for_function("document.querySelectorAll('.board .joint-link').length === 5")
    page.locator(".board").press("Control+z")
    page.wait_for_function("document.querySelectorAll('.board .joint-link').length === 4")
    page.locator(".board").press("Control+y")
    page.wait_for_function("document.querySelectorAll('.board .joint-link').length === 5")
    with page.expect_download() as d:
        page.click("button[data-format=svg]")
    d.value.save_as(tmp_path / "d.svg")
    assert (tmp_path / "d.svg").read_text("utf-8").count("<ellipse") >= 2


def test_colours_reach_every_format(tmp_path):
    d = FLOW.model_copy(deep=True)
    d.nodes[0].fill, d.nodes[0].stroke, d.nodes[5].fill = "#ffd6d6", "#e5484d", "#d9e6ff"
    d.edges[0].color, d.edges[0].dashed = "#2563eb", True
    svg = svg_text(d)
    assert 'fill="#ffd6d6"' in svg and 'stroke="#e5484d"' in svg and 'fill="#d9e6ff" fill-opacity="0.35"' in svg and "#2563eb" in svg
    to_drawio(d, tmp_path / "d.drawio")
    styles = " ".join(c.get("style") or "" for c in cells(tmp_path / "d.drawio").values())
    assert "fillColor=#ffd6d6" in styles and "strokeColor=#2563eb" in styles and "dashed=1" in styles and "opacity=35" in styles
    to_pdf(d, tmp_path / "d.pdf")
    from paperos.exporters import diagram as drawing, tikz
    png, _, _ = drawing.png(d)
    assert png.startswith(b"\x89PNG")
    assert "{rgb,255:red,255;green,214;blue,214}" in tikz.diagram(d) and "fill opacity=0.35" in tikz.diagram(d)


def test_export_formats():
    doc = Document(type="diagram", diagram=FLOW).model_dump()
    for fmt, start in (("drawio", b"<mxfile"), ("svg", b"<svg"), ("pdf", b"%PDF")):
        assert client.post(f"/api/export/{fmt}", json=doc).content.startswith(start)


def clean(text):
    return re.sub(r"\s+", "", text).casefold()


def match_all(got, patterns):
    """Pair every item with one pattern; returns what is left over on both sides."""
    got, missing = list(got), []
    for p in patterns:
        hit = next((g for g in got if all(re.fullmatch(a, b) for a, b in zip(p, g))), None)
        got.remove(hit) if hit else missing.append(p)
    return {"missing": missing, "extra": got}


def typos(a, b):
    """Number of letters to add, drop or change to turn `a` into `b`."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def label(node, patterns):
    """Agreed with the user: long labels may be up to two letters off. Short ones (DB1, yes) must be exact."""
    text = clean(node.text)
    if any(re.fullmatch(p, text) for p in patterns):
        return text
    return next((p for p in patterns if p.isalnum() and len(p) >= 6 and typos(text, p) <= 2), text)


def not_highlighted(extra, flagged):
    """Agreed with the user: an arrow too many is accepted if it is highlighted, since it takes one click to delete."""
    flagged = list(flagged)
    return [e for e in extra if e not in flagged or flagged.remove(e)]


def test_only_highlighted_extra_arrows_are_accepted():
    a, b = ("x", "y", ""), ("y", "x", "")
    assert not_highlighted([a], [a]) == []
    assert not_highlighted([a, a], [a]) == [a] and not_highlighted([b], [a]) == [b]


def test_label_tolerance():
    d = lambda t: label(node("x", t), ["backendservice", "db1", "fail"])
    assert d("Backerd service") == "backendservice"
    assert d("DB2") == "db2" and d("fall") == "fall" and d("back service") == "backservice"


@pytest.mark.live
@pytest.mark.parametrize("name", DIAGRAMS)
def test_sample_diagram(name, tmp_path):
    _, doc = read_photo(SAMPLES / "diagrams" / name, "diagram")  # some pages also hold a chart
    d, want = doc.diagram, DIAGRAMS[name]
    by_id = {n.id: label(n, want["nodes"]) for n in d.nodes}
    nodes = match_all([(t,) for t in by_id.values()], [(p,) for p in want["nodes"]])
    named = [((by_id[e.source], by_id[e.target], clean(e.label)), e.confidence < UNSURE_BELOW) for e in d.edges]
    edges = match_all([key for key, _ in named], want["edges"])
    edges["extra"] = not_highlighted(edges["extra"], [key for key, flagged in named if flagged])
    unsure = [(by_id[e.source], by_id[e.target]) for e in d.edges if e.confidence < UNSURE_BELOW]
    print("unsure:", unsure, "warnings:", doc.warnings)
    none = {"missing": [], "extra": []}
    assert (nodes, edges) == (none, none), f"unsure: {unsure}"
    out = tmp_path / "d.drawio"
    to_drawio(d, out)
    assert len([c for c in cells(out).values() if c.get("edge")]) == len(d.edges)
