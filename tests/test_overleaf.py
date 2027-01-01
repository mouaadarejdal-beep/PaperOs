"""'Open in Overleaf': the LaTeX export is posted to Overleaf as a data URL. The tests catch the request: nothing leaves."""
import base64
from urllib.parse import parse_qs

from conftest import SAMPLES
from paperos.model import Document, Equation, Math, Text, Block

PHOTO = SAMPLES / "equations" / "generated-sum.jpg"
OVERLEAF = "https://www.overleaf.com/docs"


def posted(page, document, fake_reader) -> dict:
    fake_reader(document)
    sent = []

    def catch(route):
        sent.append(parse_qs(route.request.post_data))
        route.fulfill(status=200, content_type="text/html", body="<p>Overleaf</p>")

    page.context.route(OVERLEAF, catch)
    page.set_input_files("#drop input", PHOTO)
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


def test_no_overleaf_button_without_latex(page, fake_reader):
    fake_reader(Document(type="text", text=Text(blocks=[Block(text="Hello")])))
    page.set_input_files("#drop input", PHOTO)
    page.wait_for_selector("#exports button")
    assert page.locator("button[data-format=overleaf]").count() == 0
