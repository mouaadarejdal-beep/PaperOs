"""Several photos -> one document: every photo's parts, photo after photo, never mixed with each other."""
import io

import docx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from conftest import SAMPLES
from paperos import pipeline
from paperos.cli import main
from paperos.layout import layout
from paperos.model import Block, Box, Cell, Code, CodeLine, Document, Table, Text
from paperos.reader import ReaderError
from paperos.server import app

client = TestClient(app)
TABLE = Document(type="table", table=Table(rows=[[Cell(text="A"), Cell(text="B")], [Cell(text="1"), Cell(text="2")]]),
                 warnings=["Check row 2."])
NOTES = Document(type="mixed", parts=[
    Document(type="text", text=Text(blocks=[Block(text="Left")]), box=Box(x=0.05, y=0.1, w=0.4, h=0.3)),
    Document(type="text", text=Text(blocks=[Block(text="Right")]), box=Box(x=0.55, y=0.1, w=0.4, h=0.3))])
CODE = Document(type="code", code=Code(language="python", lines=[CodeLine(text="print(1)")]))


def png(color="white") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def photos(monkeypatch):
    """read_photo answers in turn with the given documents; an exception is raised instead of being returned."""
    def use(*answers):
        queue = list(answers)

        def fake(source, kind=None):
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return Image.new("RGB", (40, 30)), answer.model_copy(deep=True)
        monkeypatch.setattr(pipeline, "read_photo", fake)
    return use


def test_parts_of_every_photo_in_order(photos):
    photos(TABLE, NOTES, CODE)
    images, doc = pipeline.read_photos(["a", "b", "c"])
    assert len(images) == 3 and doc.type == "mixed"
    assert [(p.type, p.page) for p in doc.parts] == [("table", 0), ("text", 1), ("text", 1), ("code", 2)]
    assert doc.warnings == ["Photo 1: Check row 2."]
    assert doc.parts[0].warnings == []


def test_one_photo_stays_as_it_was(photos):
    photos(TABLE)
    images, doc = pipeline.read_photos(["a"])
    assert len(images) == 1 and doc.type == "table"


def test_a_photo_that_cannot_be_read_is_reported_and_the_others_kept(photos):
    photos(TABLE, ReaderError("No content found."), CODE)
    images, doc = pipeline.read_photos(["a", "b", "c"])
    assert len(images) == 2
    assert [(p.type, p.page) for p in doc.parts] == [("table", 0), ("code", 1)]
    assert "Photo 2 could not be read: No content found." in doc.warnings


def test_no_readable_photo_is_an_error(photos):
    photos(ReaderError("busy"), ReaderError("busy"))
    with pytest.raises(ReaderError, match="busy"):
        pipeline.read_photos(["a", "b"])


def test_parts_of_different_photos_are_never_side_by_side():
    left = NOTES.parts[0]
    other = NOTES.parts[1].model_copy(update={"page": 1})
    assert [len(row) for row in layout([left, NOTES.parts[1]])] == [2]
    assert [len(row) for row in layout([left, other])] == [1, 1]


def test_cli_turns_several_photos_into_one_word_file(fake_reader, tmp_path):
    fake_reader(TABLE)
    sample = SAMPLES / "code" / "generated-python.jpg"
    assert main([str(sample), str(sample), "-o", str(tmp_path / "both.docx")]) == 0
    assert len(docx.Document(str(tmp_path / "both.docx")).tables) == 2


def test_browser_several_photos(page, fake_reader, tmp_path):
    fake_reader(NOTES)
    page.set_input_files("#drop input", [SAMPLES / "code" / "generated-python.jpg", SAMPLES / "code" / "generated-java.jpg"])
    page.wait_for_selector("#review .part")
    assert page.locator("#work figure img").count() == 2
    titles = page.locator("#review .part h2").all_inner_texts()
    assert titles == ["1. Text \u00b7 photo 1", "2. Text \u00b7 photo 1", "3. Text \u00b7 photo 2", "4. Text \u00b7 photo 2"]
    page.locator("#review .part").nth(2).locator("select[aria-label=Keep]").select_option("photo")  # cut from the second photo
    kept = page.locator("#review .part").nth(2).locator(".kept img")
    size = kept.evaluate("i => new Promise(done => i.complete ? done([i.naturalWidth, i.naturalHeight]) : "
                         "i.onload = () => done([i.naturalWidth, i.naturalHeight]))")
    second = page.locator("#work figure img").nth(1).evaluate("i => [i.naturalWidth, i.naturalHeight]")
    assert abs(size[0] / second[0] - 0.44) < 0.05, "the region is cut out of the second photo"
    with page.expect_download() as d:
        page.click("#exports button[data-format=docx]")
    assert d.value.suggested_filename == "generated-python.docx"
    d.value.save_as(tmp_path / "both.docx")
    body = docx.Document(str(tmp_path / "both.docx")).element.body
    texts = [x.text for x in body.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")]
    assert (texts.count("Left"), texts.count("Right")) == (1, 2), "photo 2's left part is kept as its photo only"
    assert len(docx.Document(str(tmp_path / "both.docx")).inline_shapes) == 1


@pytest.mark.live
def test_two_real_photos_make_one_document(tmp_path):
    images, doc = pipeline.read_photos([SAMPLES / "code" / "generated-python.jpg", SAMPLES / "charts" / "generated-bar.jpg"])
    print("got:", [(p.type, p.page) for p in doc.parts], doc.warnings)
    assert [(p.type, p.page) for p in doc.parts] == [("code", 0), ("chart", 1)]
    assert doc.parts[1].chart.categories == ["Mon", "Tue", "Wed", "Thu", "Fri"]
    from paperos.exporters.page import to_md
    to_md(doc, tmp_path / "both.md")
    text = (tmp_path / "both.md").read_text("utf-8")
    assert text.index("def average") < text.index("Mon")


CHAPTERS = [Document(type="text", text=Text(blocks=[Block(kind="heading", text=t), Block(text="Some words about it. " * 90)]))
            for t in ("Limits & more", "Derivatives", "Derivatives", "Integrals", "S\u00e9rie")]


def test_a_notebook_is_a_clean_document_with_contents(photos, tmp_path):
    from pypdf import PdfReader

    from paperos.exporters.page import contents, to_docx, to_md, to_pdf, to_tex
    photos(*CHAPTERS)
    _, doc = pipeline.read_photos(list("abcde"))
    assert doc.arrange == "clean"
    titles = ["Limits & more", "Derivatives", "Integrals", "S\u00e9rie"]
    assert list(contents(doc).values()) == titles, "a title repeated on the next page is listed once"
    to_docx(doc, tmp_path / "n.docx")
    word = docx.Document(str(tmp_path / "n.docx"))
    assert [p.text for p in word.paragraphs][:5] == ["Contents", *titles]
    assert r'TOC \o "1-3"' in word.element.xml and any(p.style.name.startswith("Heading") for p in word.paragraphs)
    to_md(doc, tmp_path / "n.md")
    assert "- [Limits & more](#limits--more)" in (tmp_path / "n.md").read_text("utf-8")
    to_tex(doc, tmp_path / "n.tex")
    tex = (tmp_path / "n.tex").read_text("utf-8")
    assert "\\tableofcontents" in tex and tex.count("\\addcontentsline") == 4
    to_pdf(doc, tmp_path / "n.pdf")
    pages = [" ".join(p.extract_text().split()) for p in PdfReader(tmp_path / "n.pdf").pages]
    real = next(i for i, text in enumerate(pages, 1) if i > 1 and "Integrals" in text)
    assert f"Integrals {real}" in pages[0], pages[0]


def test_no_contents_for_one_photo_or_the_paper_look():
    from paperos.exporters.page import contents
    assert contents(Document(type="mixed", parts=CHAPTERS[:2], arrange="clean")) == {}
    two = [NOTES.parts[0], CHAPTERS[1].model_copy(update={"page": 1, "box": NOTES.parts[0].box})]
    assert contents(Document(type="mixed", parts=two, sheets=[(3, 4), (3, 4)])) == {}


def test_browser_a_photo_that_fails_gets_a_second_chance(page, monkeypatch):
    calls = []

    def flaky(image, kind=None):
        calls.append(image.size)
        if len(calls) == 2:
            raise ReaderError("Gemini is busy.")
        return image.convert("RGB"), NOTES.model_copy(deep=True)
    monkeypatch.setattr("paperos.server.read_photo", flaky)
    page.set_input_files("#drop input", [{"name": f"{i}.png", "mimeType": "image/png", "buffer": png()} for i in range(6)])
    page.wait_for_selector("#review .part")
    assert len(calls) == 7 and page.locator("#work figure img").count() == 6
    assert page.locator("#review .part").count() == 12 and "could not be read" not in page.locator("#warnings").inner_text()
    assert page.locator("select[aria-label='Page layout']").input_value() == "clean"
