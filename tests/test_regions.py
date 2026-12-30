"""Mixed pages region by region, with recorded-style AI answers instead of the network: nothing may get lost."""
import base64
import io
import json
import re
import threading
import zipfile
from types import SimpleNamespace

import docx
import pytest
from fastapi.testclient import TestClient
from google.genai import errors
from PIL import Image, ImageDraw
from pypdf import PdfReader

from conftest import SAMPLES
from paperos.checks import CheckedReader
from paperos.exporters import FORMATS, ExportError
from paperos.exporters.browser import find_browser
from paperos.layout import layout
from paperos.model import UNSURE_BELOW, Block, Box, Document, Text
from paperos.pipeline import read_photo
from paperos.reader import AnswerCache, GeminiReader
from paperos.regions import MAX_ZOOMS
from paperos.server import app

CHART_PAGE = SAMPLES / "diagrams" / "WhatsApp Image 2026-12-20 at 3.12.42 AM.jpeg"
FORMULA = r"e = -\frac{d\Phi}{dt}"
FLUX = r"\Phi = \iint_S \vec{B}(M) \cdot d\vec{S}"


def region(kind, box, color=None, **content):
    return {"type": kind, "box_2d": box, "color": color, **content}


def words(*blocks):
    return {"blocks": [{"kind": k, "text": t} for k, t in blocks]}


def shapes(nodes, edges=()):
    return {"nodes": [{"id": i, "text": t, "shape": s, "box_2d": b} for i, t, s, b in nodes],
            "edges": [{"source": a, "target": b, "label": l, "arrow": "forward"} for a, b, l in edges]}


# [ymin, xmin, ymax, xmax], as on the real page: text on the left, two sketches on the right.
FARADAY = [
    region("text", [360, 110, 560, 590], color="black", text=words(("heading", "Loi de Faraday"),
           ("paragraph", "soit e fem induit par le phénomène d'induction en convention générateur"))),
    region("image", [370, 600, 515, 790]),
    region("math", [490, 740, 545, 920], math={"equations": [FORMULA]}),
    region("diagram", [530, 670, 640, 900], diagram=shapes([("c", "", "rectangle", [535, 675, 635, 895])])),
    region("math", [545, 200, 740, 730], color="blue", math={"equations": [FORMULA, FLUX]}),
]
BARS = {"kind": "bar", "title": "", "x_label": "", "y_label": "no scale on paper", "categories": ["", "", "", "", ""],
        "series": [{"name": "", "values": [30, 50, 35, 60, 100]}]}
FLOW = shapes([("s", "Start", "rectangle", [10, 10, 220, 500]), ("k", "OK?", "diamond", [330, 10, 560, 450]),
               ("f", "fail", "rectangle", [330, 650, 560, 990]), ("e", "End", "rectangle", [740, 10, 990, 450])],
              [("s", "k", ""), ("k", "f", "No"), ("k", "e", "yes")])
VENN = shapes([("a", "", "ellipse", [10, 10, 650, 600]), ("b", "", "ellipse", [10, 400, 650, 990]), ("c", "", "ellipse", [350, 200, 990, 800])])


def on_page(drawing, box):
    """The same drawing with its shapes placed inside `box` of the whole page."""
    top, left, bottom, right = box
    put = lambda b: [round(top + b[0] * (bottom - top) / 1000), round(left + b[1] * (right - left) / 1000),
                     round(top + b[2] * (bottom - top) / 1000), round(left + b[3] * (right - left) / 1000)]
    return {**drawing, "nodes": [{**n, "box_2d": put(n["box_2d"])} for n in drawing["nodes"]]}


CHART_BOX, FLOW_BOX, VENN_BOX = [160, 20, 550, 430], [30, 540, 530, 920], [535, 280, 885, 580]
DRAWINGS = [region("chart", CHART_BOX, chart=BARS), region("diagram", FLOW_BOX, diagram=on_page(FLOW, FLOW_BOX)),
            region("diagram", VENN_BOX, diagram=on_page(VENN, VENN_BOX))]


def busy():
    return errors.ServerError(429, {"error": {"code": 429, "message": "slow down"}})


class FakeGemini:
    """Answers like Gemini's client: the page prompt gets the regions, a zoomed crop gets `zooms(kind, image)`."""

    def __init__(self, page, zooms, found):
        self.found = [{"type": r["type"], "label": "", "box_2d": r["box_2d"]} for r in found]
        self.bars = True  # although the model calls the page a diagram
        self.page, self.zooms, self.calls, self.lock = page, zooms, [], threading.Lock()
        self.models = self

    def generate_content(self, model, contents, config):
        image, prompt = contents
        size = Image.open(io.BytesIO(image.inline_data.data)).size
        schema = config.response_json_schema["properties"]
        kind = ("look" if "upright" in schema else "page" if "parts" in schema else "find" if "regions" in schema else "chart" if "series" in schema
                else "diagram" if "nodes" in schema else "table")
        with self.lock:
            self.calls.append((kind, size))
        answer = {"upright": "A", "has_bars_on_axes": self.bars, "type": "diagram"} if kind == "look" else {"parts": self.page} if kind == "page" else {"regions": self.found} if kind == "find" else self.zooms(kind, size)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(text=json.dumps(answer))

    def count(self, kind=None):
        return len([c for c in self.calls if kind in (None, c[0])])


@pytest.fixture
def gemini(monkeypatch):
    """Both readers on fake clients; returns them so that calls can be counted."""
    def use(page, zooms, second=None, cache=None, found=None):
        found = page if found is None else found
        fakes = [FakeGemini(page, zooms, found), FakeGemini(page if second is None else second, zooms, found)]
        readers = []
        for fake, models in zip(fakes, (["gemini-2.5-flash"], ["gemini-3.5-flash-lite"])):
            r = GeminiReader("fake-key", models, cache)
            r.client, r.wait = fake, 0
            readers.append(r)
        monkeypatch.setattr("paperos.pipeline.get_reader", lambda: CheckedReader(*readers))
        return fakes
    return use


def zoom_drawings(kind, size):
    return BARS if kind == "chart" else FLOW if size[1] > size[0] * 0.8 else VENN


def faraday_photo():
    page = Image.new("RGB", (846, 1504), "white")
    pen = ImageDraw.Draw(page)
    pen.ellipse((520, 620, 640, 740), outline="red", width=6)
    pen.rectangle((580, 830, 740, 950), outline="green", width=6)
    return page


def save(doc, folder, fmt):
    path = folder / f"page.{fmt}"
    return FORMATS["mixed"][fmt].write(doc, path) or path


def in_order(text, *pieces):
    places = [text.find(p) for p in pieces]
    assert -1 not in places and places == sorted(places), dict(zip(pieces, places))


# ---------------------------------------------------------------- the two sample pages


def test_faraday_page_keeps_every_region(gemini, tmp_path):
    fakes = gemini(FARADAY, lambda kind, size: shapes([("c", "", "rectangle", [20, 20, 980, 980])]))
    _, doc = read_photo(faraday_photo())
    assert [p.type for p in doc.parts] == ["text", "image", "math", "image", "math"]  # the empty box is worth less than the photo
    assert [p.color for p in doc.parts] == ["black", None, None, None, "blue"]
    assert doc.parts[0].box.x == pytest.approx(0.11) and all(p.box for p in doc.parts)
    sketches = [Image.open(io.BytesIO(base64.b64decode(p.picture))) for p in doc.parts if p.type == "image"]
    reddest = [max(s.convert("RGB").get_flattened_data(), key=lambda c: abs(c[0] - c[1])) for s in sketches]
    assert reddest[0][0] > reddest[0][1] and reddest[1][1] > reddest[1][0]  # each crop shows its own sketch
    assert all(p.note for p in doc.parts if p.type == "image")
    assert fakes[0].count("diagram") + fakes[1].count("diagram") == 1

    word = docx.Document(save(doc, tmp_path, "docx"))
    xml = word.element.xml
    assert xml.count("</pic:pic>") == 2 and xml.count("<m:oMathPara>") == 3 and "could not read" in xml
    in_order(xml, "Loi de Faraday", "phénomène", "<m:oMathPara>")
    md = save(doc, tmp_path, "md").read_text("utf-8")
    assert md.count("data:image/jpeg;base64,") == 2
    in_order(md, "# Loi de Faraday", "phénomène", "data:image", FORMULA, "could not read", FLUX)
    packed = save(doc, tmp_path, "tex")
    assert packed.suffix == ".zip"
    with zipfile.ZipFile(packed) as z:
        tex = z.read("page.tex").decode("utf-8")
        assert len([n for n in z.namelist() if n.endswith(".jpg")]) == 2
    assert tex.count(r"\includegraphics") == 2 and tex.count(FORMULA) == 2 and FLUX in tex and "Loi de Faraday" in tex


@pytest.mark.skipif(not find_browser(), reason="No browser installed: PDF NOT tested")
def test_faraday_pdf(gemini, tmp_path):
    gemini(FARADAY, lambda kind, size: shapes([("c", "", "rectangle", [20, 20, 980, 980])]))
    _, doc = read_photo(faraday_photo())
    pdf = PdfReader(save(doc, tmp_path, "pdf"))
    text = " ".join(" ".join(p.extract_text() for p in pdf.pages).split())
    assert "Loi de Faraday" in text and "could not read" in text and sum(len(p.images) for p in pdf.pages) == 2
    assert len(pdf.pages) == 1  # side by side, like on paper


def test_chart_flowchart_and_venn_page(gemini, tmp_path):
    fakes = gemini(DRAWINGS, zoom_drawings)
    _, doc = read_photo(CHART_PAGE)
    assert [p.type for p in doc.parts] == ["chart", "diagram", "diagram"]
    assert [[n.text for n in p.diagram.nodes] for p in doc.parts[1:]] == [["Start", "OK?", "fail", "End"], ["", "", ""]]
    assert len(doc.parts[1].diagram.edges) == 3
    assert [p.show for p in doc.parts] == ["reading"] * 3 and doc.warnings == []  # both reads agree everywhere
    assert sum(f.count("look") for f in fakes) == sum(f.count("find") for f in fakes) == 1 and [f.count("page") for f in fakes] == [1, 1]
    assert sum(f.count("chart") + f.count("diagram") for f in fakes) == 3
    xml = docx.Document(save(doc, tmp_path, "docx")).element.xml
    assert xml.count("</pic:pic>") == 3
    md = save(doc, tmp_path, "md").read_text("utf-8")
    in_order(md, "no scale on paper", "| 100 |", "Start", "n2((")
    tex = save(doc, tmp_path, "tex").read_text("utf-8")
    in_order(tex, r"\begin{axis}", "Start", "ellipse")


def test_drawings_that_cannot_be_read_become_photos(gemini, tmp_path):
    page = [{k: v for k, v in r.items() if k not in ("chart", "diagram")} for r in DRAWINGS]
    gemini(page, lambda kind, size: busy())
    _, doc = read_photo(CHART_PAGE)
    assert [p.type for p in doc.parts] == ["image"] * 3 and all(p.picture and p.note for p in doc.parts)
    assert docx.Document(save(doc, tmp_path, "docx")).element.xml.count("</pic:pic>") == 3


# ---------------------------------------------------------------- re-reading


def table(*rows):
    return {"rows": [[{"text": t, "colspan": 1, "rowspan": 1, "confidence": 1} for t in row] for row in rows]}


def test_zoom_wins_and_the_other_model_checks_it(gemini):
    first = [region("text", [0, 0, 200, 900], text=words(("paragraph", "Prices"))),
             region("table", [300, 0, 900, 900], table=table(["Pen", "280"], ["Cup", "3"]))]
    second = [first[0], region("table", [310, 5, 905, 890], table=table(["Pen", "250"], ["Cup", "3"]))]
    gemini(first, lambda kind, size: table(["Pen", "250"], ["Cup", "8"]), second)
    _, doc = read_photo(faraday_photo())
    cells = [(c.text, c.confidence < UNSURE_BELOW) for _, _, c in doc.parts[1].table.placed()]
    assert cells == [("Pen", False), ("250", False), ("Cup", False), ("8", True)]


def test_region_only_the_second_read_saw_is_added(gemini):
    second = [DRAWINGS[0], region("text", [570, 20, 700, 250], text=words(("paragraph", "lonely note"))), *DRAWINGS[1:]]
    gemini(DRAWINGS, zoom_drawings, second)
    _, doc = read_photo(CHART_PAGE)
    assert [p.type for p in doc.parts] == ["chart", "text", "diagram", "diagram"]
    assert doc.parts[1].show == "reading" and doc.parts[1].picture and doc.parts[1].note


def test_missing_words_keep_the_photo(gemini):
    long = region("text", [0, 0, 400, 900], text=words(("paragraph", "one two three four"), ("paragraph", "five six seven")))
    short = region("text", [0, 0, 400, 900], text=words(("paragraph", "one two three four")))
    gemini([short, DRAWINGS[2]], zoom_drawings, [long, DRAWINGS[2]])
    _, doc = read_photo(CHART_PAGE)
    assert doc.parts[0].show == "reading" and doc.parts[0].picture and doc.parts[0].note


def test_failed_zoom_keeps_the_first_reading(gemini):
    gemini(DRAWINGS, lambda kind, size: busy())
    _, doc = read_photo(CHART_PAGE)
    assert [p.type for p in doc.parts] == ["chart", "diagram", "diagram"]


def test_at_most_six_regions_are_read_again(gemini):
    many = [region("diagram", [i * 100, 0, i * 100 + 90, 900], diagram=on_page(FLOW, [i * 100, 0, i * 100 + 90, 900])) for i in range(9)]
    fakes = gemini(many, lambda kind, size: FLOW)
    _, doc = read_photo(CHART_PAGE)
    assert MAX_ZOOMS == 6 and sum(f.count("diagram") for f in fakes) == 6 and len(doc.parts) == 9


def test_crops_come_from_the_full_photo(gemini):
    big = Image.new("RGB", (4000, 3000), "white")
    fakes = gemini([FARADAY[0], region("diagram", [0, 0, 500, 500], diagram=FLOW)], lambda kind, size: FLOW)
    read_photo(big)
    calls = dict(c for f in fakes for c in f.calls)
    assert max(calls["page"]) <= 2048 and max(calls["diagram"]) > 1900  # half the page at nearly its full detail


def test_region_that_nobody_transcribed_is_kept_as_a_photo(gemini):
    gemini(DRAWINGS[1:], zoom_drawings, found=DRAWINGS)
    _, doc = read_photo(CHART_PAGE)
    assert [p.type for p in doc.parts] == ["image", "diagram", "diagram"] and "could not read" in doc.parts[0].note


def test_the_first_pass_decides_where_a_region_is(gemini):
    """Gemini misplaces boxes while it transcribes: a sketch was once cut out of the page header."""
    wrong = [{**r, "region": i, "box_2d": [0, 0, 60, 60]} for i, r in enumerate(FARADAY, 1)]
    gemini(wrong, lambda kind, size: shapes([("c", "", "rectangle", [20, 20, 980, 980])]), found=FARADAY)
    _, doc = read_photo(faraday_photo())
    assert len(doc.parts) == 5 and doc.parts[1].box.x == pytest.approx(0.6) and doc.parts[1].box.y == pytest.approx(0.37)


def test_failed_first_pass_is_not_fatal(gemini):
    fakes = gemini(DRAWINGS, zoom_drawings)
    for f in fakes:
        f.found = None  # an answer that does not fit
    _, doc = read_photo(CHART_PAGE)
    assert [p.type for p in doc.parts] == ["chart", "diagram", "diagram"]


def test_bad_boxes_do_not_lose_the_region(gemini):
    page = [region("image", [900, 900, 100, 100]), region("image", []), region("image", [50, 50, 50, 50]), FARADAY[0]]
    gemini(page, zoom_drawings)
    _, doc = read_photo(CHART_PAGE)
    assert [p.type for p in doc.parts].count("image") >= 1 and all(p.picture for p in doc.parts if p.type == "image")


def test_a_plain_diagram_is_not_a_mixed_page():
    reader = GeminiReader("fake-key", ["m"])
    reader.client = FakeGemini([], zoom_drawings, [])
    reader.client.bars = False
    assert reader.look(faraday_photo()).type == "diagram"


# ---------------------------------------------------------------- fewer calls


def test_same_photo_is_not_paid_twice(gemini):
    cache = AnswerCache()
    fakes = gemini(DRAWINGS, zoom_drawings, cache=cache)
    first = read_photo(CHART_PAGE)[1]
    spent = sum(f.count() for f in fakes)
    assert read_photo(CHART_PAGE)[1] == first and sum(f.count() for f in fakes) == spent == 7
    read_photo(faraday_photo())
    assert sum(f.count() for f in fakes) > spent


def test_cache_forgets_the_oldest():
    cache = AnswerCache(size=2)
    for key in "abc":
        cache.put(key, (key, "model"))
    assert cache.get("a") is None and cache.get("c") == ("c", "model")


def test_rate_limit_waits_longer_each_time(monkeypatch):
    naps = []
    monkeypatch.setattr("paperos.reader.time.sleep", naps.append)
    r = GeminiReader("fake-key", ["m"])
    r.wait, replies = 8, [busy(), busy(), busy(), SimpleNamespace(text=json.dumps(BARS))]
    def answer(**kwargs):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    r.client = SimpleNamespace(models=SimpleNamespace(generate_content=answer))
    assert r.zoom(Image.new("RGB", (50, 50)), "chart").chart.series
    assert naps == [8, 16]


def test_waits_as_long_as_gemini_asks():
    from paperos.reader import _asked_delay
    error = errors.ClientError(429, {"error": {"code": 429, "message": "x", "details": [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "21.5s"}]}})
    assert _asked_delay(error) == 21.5 and _asked_delay(busy()) == 0


# ---------------------------------------------------------------- layout and export


def part(name, x, y, w, h, **more):
    return Document(type="text", text=Text(blocks=[Block(text=name)]), box=Box(x=x, y=y, w=w, h=h), **more)


def names(rows):
    return [[[p.text.blocks[0].text for p in column] for _, column in row] for row in rows]


def test_layout():
    title, left, right, end = part("title", .1, 0, .8, .1), part("left", .1, .2, .3, .3), part("right", .5, .2, .4, .3), part("end", .1, .6, .8, .1)
    assert names(layout([title, left, right, end])) == [[["title"]], [["left"], ["right"]], [["end"]]]
    assert names(layout([title, right, left, end]))[1] == [["left"], ["right"]]
    low = part("low", .5, .52, .4, .06)
    tall = part("tall", .1, .2, .3, .38)
    assert names(layout([title, tall, right, low, end]))[1] == [["tall"], ["right", "low"]]
    moved = right.model_copy(update={"beside": False})  # the user moved it: their order counts
    assert names(layout([title, moved, left])) == [[["title"]], [["right"]], [["left"]]]
    assert names(layout([p.model_copy(update={"box": None}) for p in (title, left)])) == [[["title"]], [["left"]]]


def test_side_by_side_in_word_and_latex(tmp_path):
    doc = Document(type="mixed", parts=[part("title", .1, 0, .8, .1), part("left", .1, .2, .3, .3), part("right", .5, .2, .4, .3)])
    (grid,) = docx.Document(save(doc, tmp_path, "docx")).tables
    assert [c.text.strip() for c in grid.rows[0].cells] == ["left", "right"]
    assert save(doc, tmp_path, "tex").read_text("utf-8").count(r"\begin{minipage}") == 2


def photo_part(**more):
    out = io.BytesIO()
    Image.new("RGB", (80, 40), "red").save(out, "JPEG")
    return Document(type="image", picture=base64.b64encode(out.getvalue()).decode(), **more)


def test_photo_or_reading_is_the_users_choice(tmp_path):
    for show, text, picture in (("reading", True, False), ("photo", False, True), ("both", True, True)):
        p = part("words", 0, 0, 1, 1, show=show, picture=photo_part().picture)
        md = save(Document(type="mixed", parts=[p]), tmp_path, "md").read_text("utf-8")
        assert ("words" in md, "data:image" in md) == (text, picture)


@pytest.mark.parametrize("picture", ['"><script>', "AAAA"])
def test_a_bad_picture_is_refused(picture):
    body = Document(type="mixed", parts=[photo_part()]).model_dump()
    body["parts"][0]["picture"] = picture
    assert TestClient(app).post("/api/export/docx", json=body).status_code == 422


def test_latex_with_photos_downloads_as_zip(gemini):
    body = Document(type="mixed", parts=[photo_part()]).model_dump()
    answer = TestClient(app).post("/api/export/tex", json=body)
    assert 'filename="mixed.zip"' in answer.headers["content-disposition"] and answer.content[:2] == b"PK"


def test_browser_shows_the_photo_and_lets_the_user_choose(page, gemini, tmp_path):
    gemini(FARADAY, lambda kind, size: shapes([("c", "", "rectangle", [20, 20, 980, 980])]))
    page.set_input_files("#drop input", CHART_PAGE)
    page.wait_for_selector("#review .part .kept img")
    assert page.locator("#review .kept img").count() == 2 and page.locator("#review .note.unsure").count() == 2
    page.locator("#review .part").nth(0).locator("select[aria-label='Keep']").select_option("photo")
    assert page.locator("#review .kept img").count() == 3
    with page.expect_download() as d:
        page.click("#exports button[data-format=md]")
    d.value.save_as(tmp_path / "p.md")
    md = (tmp_path / "p.md").read_text("utf-8")
    assert md.count("data:image/jpeg;base64,") == 3 and "Loi de Faraday" not in md and FLUX in md
    with page.expect_download() as d:
        page.click("#exports button[data-format=tex]")
    assert re.fullmatch(r".*\.zip", d.value.suggested_filename)
