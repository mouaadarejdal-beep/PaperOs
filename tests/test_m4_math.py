"""Milestone 4: equations -> LaTeX, Word, PowerPoint, Markdown, PDF."""
import os
import shutil
import subprocess
import zipfile

import pytest
from fastapi.testclient import TestClient
from lxml import etree
from pypdf import PdfReader

import office
from conftest import SAMPLES, expected
from paperos.checks import CheckedReader
from paperos.exporters import ExportError
from paperos.exporters.math import to_docx, to_md, to_pdf, to_pptx, to_tex
from paperos.exporters.omml import M, to_omml
from paperos.latex import canonical, clean_latex
from paperos.model import UNSURE_BELOW, Document, Equation, Math
from paperos.pipeline import read_photo
from paperos.server import app

client = TestClient(app)
EQUATIONS = {k: v for k, v in expected("equations").items() if not k.startswith("_")}
QUADRATIC = r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}"
MATH = Math(equations=[Equation(latex=QUADRATIC), Equation(latex=r"\sum_{k=1}^{n} k = \frac{n(n+1)}{2}")])


def shape(latex):
    """OMML as nested tag names and text, easy to compare."""
    def walk(e):
        tag = etree.QName(e).localname
        if tag == "r":
            return "".join(e.itertext())
        kids = [walk(c) for c in e if not etree.QName(c).localname.endswith("Pr")]
        return f"{tag}({' '.join(kids)})"
    return walk(to_omml(latex))


@pytest.mark.parametrize("latex, want", [
    (r"\frac{a}{b}", "oMath(f(num(a) den(b)))"),
    ("x^2", "oMath(sSup(e(x) sup(2)))"),
    ("x_1^2", "oMath(sSubSup(e(x) sub(1) sup(2)))"),
    (r"\sqrt{x}", "oMath(rad(deg() e(x)))"),
    (r"\sqrt[3]{x}", "oMath(rad(deg(3) e(x)))"),
    (r"\sum_{k=1}^{n} k = 3", "oMath(nary(sub(k = 1) sup(n) e(k)) = 3)"),
    (r"\int_0^1 x dx", "oMath(nary(sub(0) sup(1) e(x d x)))"),
    (r"\left( \frac{a}{b} \right)", "oMath(d(e(f(num(a) den(b)))))"),
    (r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}", "oMath(d(e(m(mr(e(a) e(b)) mr(e(c) e(d))))))"),
    (r"\hat{x}", "oMath(acc(e(x)))"),
    (r"\overline{ab}", "oMath(bar(e(a b)))"),
    (r"\lim_{x \to 0} x", "oMath(limLow(e(lim) lim(x → 0)) x)"),
])
def test_word_equation_structure(latex, want):
    assert shape(latex) == want


def test_canonical_ignores_spelling_but_not_meaning():
    assert canonical(r"e^{i \pi}+1=0") == canonical(r"$$ e^{i\pi} + 1 = 0 $$")
    assert canonical(r"\left|\psi(t)\right\rangle") == canonical(r"|\psi(t)\rangle")
    assert canonical(r"\left|\psi(t)\right> = \left<a\right|") == canonical(r"|\psi(t)\rangle = \langle a|")
    assert canonical(r"\dfrac{1}{3}x^{2}") == canonical(r"\frac{1}{3} x^2")
    assert canonical("x^2") != canonical("x_2") and canonical("x+1") != canonical("x-1")


@pytest.mark.parametrize("raw", [r"$x^2$", r"$$x^2$$", r"\[x^2\]", r"\(x^2\)", r"\begin{equation}x^2\end{equation}"])
def test_wrappers_are_removed(raw):
    assert clean_latex(raw) == "x^2"


def test_tex_and_markdown(tmp_path):
    to_tex(MATH, tmp_path / "m.tex")
    to_md(MATH, tmp_path / "m.md")
    tex = (tmp_path / "m.tex").read_text("utf-8")
    assert tex.startswith(r"\documentclass") and QUADRATIC in tex and r"\end{document}" in tex
    assert (tmp_path / "m.md").read_text("utf-8").count("$$") == 4


def test_dangerous_latex_is_refused(tmp_path):
    for latex in (r"\input{secret}", r"\write18{calc}", r"\href{javascript:alert(1)}{x}"):
        with pytest.raises(ExportError):
            to_tex(Math(equations=[Equation(latex=latex)]), tmp_path / "m.tex")


def test_docx_and_pptx_hold_real_equations(tmp_path):
    to_docx(MATH, tmp_path / "m.docx")
    to_pptx(MATH, tmp_path / "m.pptx")
    doc = etree.fromstring(zipfile.ZipFile(tmp_path / "m.docx").read("word/document.xml"))
    assert len(doc.findall(f".//{{{M}}}oMath")) == 2
    slide = etree.fromstring(zipfile.ZipFile(tmp_path / "m.pptx").read("ppt/slides/slide1.xml"))
    assert len(slide.findall(f".//{{{M}}}oMath")) == 1


def test_pdf(tmp_path):
    to_pdf(MATH, tmp_path / "m.pdf")
    assert len(PdfReader(tmp_path / "m.pdf").pages) == 1


def test_broken_latex_gives_a_readable_error():
    doc = Document(type="math", math=Math(equations=[Equation(latex=r"\frac{a}{")])).model_dump()
    for fmt in ("docx", "pptx", "pdf"):
        answer = client.post(f"/api/export/{fmt}", json=doc)
        assert answer.status_code == 422 and "Equation 1" in answer.json()["detail"], fmt
    assert client.post("/api/preview", json=doc).status_code == 200


def test_reads_that_disagree_are_flagged():
    def doc(*formulas):
        return Document(type="math", math=Math(equations=[Equation(latex=x) for x in formulas]))
    fake = lambda d: type("R", (), {"read": lambda s, i, k: d})()
    got = CheckedReader(fake(doc("x^2", "a+1")), fake(doc("x^{2}", "a-1"))).read(None, "math")
    assert [e.confidence < UNSURE_BELOW for e in got.math.equations] == [False, True]


def test_browser_edit_equation(page, fake_reader, tmp_path):
    fake_reader(Document(type="math", math=MATH))
    page.set_input_files("input[type=file]", SAMPLES / "equations" / "generated-sum.jpg")
    page.wait_for_selector("#review math-field")
    field = page.locator("#review math-field").first
    field.click()
    page.wait_for_function("document.activeElement.tagName === 'MATH-FIELD'")
    page.keyboard.press("Control+a")
    page.keyboard.type("y=1/2")
    page.keyboard.press("ArrowRight")
    page.keyboard.type("dx")
    first = page.locator("#review .equations > div").first
    first.get_by_role("button", name="LaTeX").click()
    assert canonical(first.locator("textarea").input_value()) == canonical(r"y=\frac12dx")
    first.locator("textarea").fill("y = 2")
    assert field.evaluate("f => f.value").replace(" ", "") == "y=2"
    with page.expect_download() as d:
        page.click("button[data-format=md]")
    d.value.save_as(tmp_path / "m.md")
    assert "y = 2" in (tmp_path / "m.md").read_text("utf-8")


@pytest.mark.skipif(not office.installed("Word"), reason="Word is not installed")
def test_opens_in_word(tmp_path):
    to_docx(MATH, tmp_path / "m.docx")
    seen = office.open_in("Word", tmp_path / "m.docx")
    assert seen["equations"] == 2, seen


@pytest.mark.skipif(not office.installed("PowerPoint"), reason="PowerPoint is not installed")
def test_opens_in_powerpoint(tmp_path):
    to_pptx(MATH, tmp_path / "m.pptx")
    seen = office.open_in("PowerPoint", tmp_path / "m.pptx")
    assert seen["slides"] == 2 and "±" in seen["text"] and "\\frac" not in seen["text"], seen


PDFLATEX = shutil.which("pdflatex") or shutil.which(
    "pdflatex", path=os.path.expandvars(r"%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64"))


def compile_tex(math, tmp_path):
    to_tex(math, tmp_path / "m.tex")
    run = subprocess.run([PDFLATEX, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", "m.tex"],
                         cwd=tmp_path, capture_output=True, timeout=55)
    assert run.returncode == 0, run.stdout.decode("utf-8", "replace")[-800:]


@pytest.mark.skipif(not PDFLATEX, reason="No LaTeX engine installed: compilation NOT tested")
def test_latex_compiles(tmp_path):
    compile_tex(Math(equations=[Equation(latex=x) for many in EQUATIONS.values() for x in many]), tmp_path)


@pytest.mark.live
@pytest.mark.parametrize("name", EQUATIONS)
def test_sample_equation(name, tmp_path):
    _, doc = read_photo(SAMPLES / "equations" / name)
    got = [e.latex for e in doc.math.equations]
    print("got:", got, "unsure:", [e.confidence < UNSURE_BELOW for e in doc.math.equations])
    assert len(got) == 1 and canonical(got[0]) in [canonical(x) for x in EQUATIONS[name]], got
    for write, ext in ((to_docx, "docx"), (to_pptx, "pptx"), (to_md, "md"), (to_pdf, "pdf"), (to_tex, "tex")):
        write(doc.math, tmp_path / f"m.{ext}")
    if PDFLATEX:
        compile_tex(doc.math, tmp_path)
