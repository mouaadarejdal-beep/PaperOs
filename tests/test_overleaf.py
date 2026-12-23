"""'Open in Overleaf': the LaTeX export is posted to Overleaf as a data URL. The tests catch the request: nothing leaves."""
import base64
import io
import zipfile
from urllib.parse import parse_qs

from conftest import SAMPLES
from paperos.model import Box, Document, Equation, Math, Text, Block

PHOTO = SAMPLES / "equations" / "generated-sum.jpg"
OVERLEAF = "https://www.overleaf.com/docs"


def posted(page, document, fake_reader) -> dict:
    fake_reader(document)
    sent = []

    def catch(route):
        sent.append(parse_qs(route.request.post_data))
        route.fulfill(status=200, content_type="text/html", body="<p>Overleaf</p>")

    page.context.route(OVERLEAF, catch)
    page.set_input_files("input[type=file]", PHOTO)
    page.wait_for_selector("button[data-format=overleaf]")
    with page.context.expect_page() as tab:
        page.click("button[data-format=overleaf]")
    tab.value.wait_for_load_state()
    assert len(sent) == 1
    return {k: v[0] for k, v in sent[0].items()}


def test_equations_open_in_overleaf_as_one_tex_file(page, fake_reader):
    form = posted(page, Document(type="math", math=Math(equations=[Equation(latex=r"\sum_{k=1}^{n} k")])), fake_reader)
    head, data = form["snip_uri"].split(",", 1)
    assert head == "data:application/x-tex;base64" and form["snip_name"] == "main.tex"
    tex = base64.b64decode(data).decode()
    assert r"\sum_{k=1}^{n} k" in tex and r"\begin{document}" in tex


def test_page_with_photos_opens_as_a_zip(page, fake_reader):
    picture = base64.b64encode(PHOTO.read_bytes()).decode()
    doc = Document(type="mixed", parts=[
        Document(type="text", text=Text(blocks=[Block(text="Notes")]), box=Box(x=0, y=0, w=1, h=0.2)),
        Document(type="image", picture=picture, show="photo", box=Box(x=0, y=0.3, w=1, h=0.5))])
    form = posted(page, doc, fake_reader)
    head, data = form["snip_uri"].split(",", 1)
    assert head == "data:application/zip;base64" and form["main_document"] == "page.tex"
    names = zipfile.ZipFile(io.BytesIO(base64.b64decode(data))).namelist()
    assert set(names) == {"page.tex", "photo-1.jpg"}


def test_no_overleaf_button_without_latex(page, fake_reader):
    fake_reader(Document(type="text", text=Text(blocks=[Block(text="Hello")])))
    page.set_input_files("input[type=file]", PHOTO)
    page.wait_for_selector("#exports button")
    assert page.locator("button[data-format=overleaf]").count() == 0
