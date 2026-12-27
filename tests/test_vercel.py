"""What the hosted web app needs: small uploads, streamed answers and PDF without a browser on the server."""
import io

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

import app as entry
from paperos.model import Document, Equation, Math

DOC = Document(type="math", math=Math(equations=[Equation(latex=r"\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}")]))
client = TestClient(entry.app)


def no_browser(monkeypatch):
    monkeypatch.setattr("paperos.exporters.browser.find_browser", lambda: None)


def test_pdf_without_a_browser_is_a_page_to_print(monkeypatch):
    no_browser(monkeypatch)
    answer = client.post("/api/export/pdf", json=DOC.model_dump())
    assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/html")
    assert "<math" in answer.text and "default-src 'none'" in answer.text


def test_user_browser_prints_the_pdf(page, fake_reader, monkeypatch):
    fake_reader(DOC)
    buffer = io.BytesIO()
    Image.new("RGB", (60, 30), "white").save(buffer, "PNG")
    page.set_input_files("input[type=file]", {"name": "a.png", "mimeType": "image/png", "buffer": buffer.getvalue()})
    page.wait_for_selector("button[data-format=pdf]")
    no_browser(monkeypatch)
    page.click("button[data-format=pdf]")
    page.wait_for_selector("iframe.print", state="attached")
    assert page.frame_locator("iframe.print").locator("math").count() == 1
    assert page.locator("#error").is_hidden()


def test_big_photos_are_made_smaller_before_upload(page):
    buffer = io.BytesIO()
    noise = np.random.default_rng(0).integers(0, 255, (1500, 2000, 3), dtype="uint8")
    Image.fromarray(noise).save(buffer, "PNG")
    source = client.get("/app.js").text
    shrink = source[source.index("async function shrink"):source.index("// One photo, or several")]
    size = page.evaluate("""async ([code, bytes]) => {
        const shrink = new Function(code + "; return shrink;")();
        const small = await shrink(new File([new Uint8Array(bytes)], "a.png", { type: "image/png" }), 400_000);
        return [small.size, small.type];
    }""", [shrink, list(buffer.getvalue())])
    assert len(buffer.getvalue()) > 4_000_000 and size[0] <= 400_000 and size[1] == "image/jpeg"
