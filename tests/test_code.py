"""Code: a photo of a program -> the same program, line by line, never corrected; exported as source, notebook, Word, PDF."""
import json
import re
import zipfile

import docx
import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from conftest import SAMPLES, expected
from paperos.checks import CheckedReader, check_code
from paperos.exporters import FORMATS, code as exporter
from paperos.exporters.page import to_docx, to_md, to_tex
from paperos.model import UNSURE_BELOW, Box, Code, CodeLine, Document, Text, Block
from paperos.pipeline import read_photo
from paperos.reader import PROMPTS
from paperos.server import app
from paperos.syntax import find_problem

client = TestClient(app)
PROGRAMS = {k: v for k, v in expected("code").items() if not k.startswith("_")}


def program(language: str, *lines: str) -> Code:
    return Code(language=language, lines=[CodeLine(text=x) for x in lines])


PY = program("python", "def area(r):", "    # pi is close to 3.14", "    return 3.14 * r * r", "", "", "print(area(2))")


def doc(c: Code) -> Document:
    return Document(type="code", code=c)


# ---------------------------------------------------------------- reading


def test_answer_keeps_indentation_and_drops_only_outer_blank_lines():
    _, shape, convert = PROMPTS["code"]
    answer = shape(language="python", lines=["", "if x:", "\ty = 1  ", "", "print(y)", "", ""])
    c = convert(answer, None)
    assert [x.text for x in c.lines] == ["if x:", "    y = 1", "", "print(y)"]


def test_the_prompt_forbids_fixing_code():
    prompt = PROMPTS["code"][0]
    assert "Never fix" in prompt and "4 spaces" in prompt


class Twice:
    def __init__(self, document, rank=0):
        self.document, self.rank, self.used = document, rank, f"model-{rank}"

    def read(self, image, kind, *found):
        return self.document.model_copy(deep=True)


def read_twice(a: Code, b: Code) -> Document:
    return CheckedReader(Twice(doc(a)), Twice(doc(b), 1)).read(None, "code")


def test_lines_the_reads_agree_on_are_not_highlighted():
    spaced = program("python", "def area( r ):", "    # pi is close to 3.14", "    return 3.14*r*r", "", "", "print(area(2))")
    result = read_twice(PY, spaced)
    assert all(x.confidence >= UNSURE_BELOW for x in result.code.lines)
    assert result.warnings == []


def test_a_line_the_reads_disagree_on_is_highlighted():
    other = program("python", "def area(r):", "    # pi is close to 3.14", "    return 3.74 * r * r", "", "", "print(area(2))")
    result = read_twice(PY, other)
    assert [x.confidence < UNSURE_BELOW for x in result.code.lines] == [False, False, True, False, False, False]


def test_different_indentation_is_a_disagreement():
    other = program("python", "def area(r):", "    # pi is close to 3.14", "return 3.14 * r * r", "", "", "print(area(2))")
    assert read_twice(PY, other).code.lines[2].confidence < UNSURE_BELOW


def test_a_different_language_is_reported():
    result = read_twice(PY, program("other", *[x.text for x in PY.lines]))
    assert any("Python or Other" in w for w in result.warnings)


# ---------------------------------------------------------------- syntax, never run, never fixed


def test_python_syntax_error_is_found_on_its_line_and_not_fixed():
    bug = doc(program("python", "def is_even(n)", "    return n % 2 == 0"))
    check_code(bug)
    assert bug.code.lines[0].text == "def is_even(n)"
    assert bug.code.lines[0].confidence < UNSURE_BELOW
    assert bug.warnings and bug.warnings[0].startswith("Line 1:") and "did not change it" in bug.warnings[0]


def test_python_code_is_parsed_but_never_run(tmp_path):
    marker = tmp_path / "ran.txt"
    c = program("python", f"open({str(marker)!r}, 'w').write('x')", "import os", "os.system('echo hi')")
    assert find_problem(c) is None
    assert not marker.exists()


def test_good_python_has_no_problem():
    assert find_problem(PY) is None


@pytest.mark.parametrize("language, lines, line", [
    ("java", ["class A {", "  void f() {", "    g(1;", "  }", "}"], 3),
    ("c", ["int main() {", "  return 0;", "}", "}"], 4),
    ("javascript", ["function f() {", "  return [1, 2;", "}"], 2),
    ("javascript", ["function f() {", "  return 1;"], 1),
])
def test_brackets_that_do_not_match(language, lines, line):
    assert find_problem(program(language, *lines)).line == line


@pytest.mark.parametrize("language, lines", [
    ("java", ['String s = "a ) b";', "// closing } in a comment", "/* { */ int x = (1);"]),
    ("c", ['printf("%d\\n", (n));']),
    ("javascript", ["const s = `}`;", "f({ a: [1, 2] });"]),
    ("other", ["repeat until done )"]),
])
def test_brackets_in_strings_comments_and_pseudo_code_are_fine(language, lines):
    assert find_problem(program(language, *lines)) is None


def test_the_editor_can_ask_for_a_check():
    answer = client.post("/api/check-code", json={"language": "python", "lines": [{"text": "for i in range(3)"}]}).json()
    assert answer["line"] == 1 and "Python" in answer["message"]
    assert client.post("/api/check-code", json=PY.model_dump()).json() == {"line": None, "message": ""}

# ---------------------------------------------------------------- exports


def export(c: Code, format_id: str, tmp_path):
    path = tmp_path / f"code.{format_id}"
    return FORMATS["code"][format_id].write(doc(c), path) or path


@pytest.mark.parametrize("language, suffix", [("python", ".py"), ("java", ".java"), ("cpp", ".cpp"), ("other", ".txt")])
def test_source_file_has_the_language_extension_and_the_exact_text(language, suffix, tmp_path):
    path = export(program(language, *[x.text for x in PY.lines]), "source", tmp_path)
    assert path.suffix == suffix
    assert path.read_text("utf-8") == PY.source


def test_server_names_the_source_file_after_its_language():
    answer = client.post("/api/export/source", json=doc(PY).model_dump())
    assert answer.status_code == 200
    assert 'filename="code.py"' in answer.headers["content-disposition"]
    assert answer.content.decode() == PY.source


def test_notebook_is_valid_and_splits_at_new_top_level_blocks(tmp_path):
    c = program("python", "import math", "", "def area(r):", "    return math.pi * r * r", "", "    # still area", "",
                "print(area(2))")
    notebook = json.loads(export(c, "ipynb", tmp_path).read_text("utf-8"))
    assert notebook["nbformat"] == 4 and notebook["metadata"]["kernelspec"]["language"] == "python"
    sources = ["".join(cell["source"]) for cell in notebook["cells"]]
    assert sources == ["import math", "def area(r):\n    return math.pi * r * r\n\n    # still area", "print(area(2))"]
    assert all(cell["cell_type"] == "code" and cell["outputs"] == [] for cell in notebook["cells"])


def test_markdown_fence_survives_backticks_in_the_code(tmp_path):
    c = program("javascript", "const s = ```;")
    text = export(c, "md", tmp_path).read_text("utf-8")
    assert text.startswith("````javascript\n") and text.rstrip().endswith("````")


def test_word_keeps_every_line_in_a_monospaced_font_with_colours(tmp_path):
    word = docx.Document(str(export(PY, "docx", tmp_path)))
    lines = [p.text for p in word.paragraphs][:len(PY.lines)]
    assert lines == [x.text for x in PY.lines]
    runs = [r for p in word.paragraphs for r in p.runs if r.text]
    assert {r.font.name for r in runs} == {"Consolas"}
    keyword = next(r for r in runs if r.text == "def")
    assert keyword.font.color.rgb is not None and keyword.bold


def test_pdf_holds_the_code(tmp_path):
    from pypdf import PdfReader

    text = PdfReader(export(PY, "pdf", tmp_path)).pages[0].extract_text()
    assert "def area(r):" in text and "print(area(2))" in text


def test_html_escapes_the_code():
    html = exporter.html(program("html", "<script>alert(1)</script>"))
    assert "<script>" not in html and "&lt;" in html


def test_latex_uses_listings_and_falls_back_to_verbatim_for_accents():
    assert exporter.latex(PY).startswith("\\begin{lstlisting}[language={Python}]")
    assert exporter.latex(program("python", "print('café')")).startswith("\\begin{verbatim}")
    assert exporter.latex(program("go", "x := 1")).startswith("\\begin{lstlisting}\n")


def test_latex_compiles(tmp_path):
    import shutil
    import subprocess

    if not shutil.which("pdflatex"):
        pytest.skip("pdflatex is not installed")
    path = export(program("c", '#include <stdio.h>', 'int main() { printf("%d\\n", 5 & 3); return 0; }'), "tex", tmp_path)
    run = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", path.name], cwd=tmp_path,
                         capture_output=True, timeout=180)
    assert run.returncode == 0, run.stdout.decode(errors="replace")[-2000:]

# ---------------------------------------------------------------- code as a part of a mixed page


PAGE = Document(type="mixed", parts=[
    Document(type="text", text=Text(blocks=[Block(text="Area of a circle")]), box=Box(x=0.05, y=0.05, w=0.9, h=0.1)),
    Document(type="code", code=PY, box=Box(x=0.05, y=0.2, w=0.9, h=0.5)),
])


def test_mixed_page_exports_include_the_code(tmp_path):
    to_docx(PAGE, tmp_path / "p.docx")
    assert "    return 3.14 * r * r" in [p.text for p in docx.Document(str(tmp_path / "p.docx")).paragraphs]
    to_md(PAGE, tmp_path / "p.md")
    assert "```python\ndef area(r):" in (tmp_path / "p.md").read_text("utf-8")
    to_tex(PAGE, tmp_path / "p.tex")
    assert "\\begin{lstlisting}" in (tmp_path / "p.tex").read_text("utf-8")


def test_doubtful_code_part_keeps_its_photo():
    from paperos.regions import keep_photos
    from PIL import Image

    page = PAGE.model_copy(deep=True)
    for line in page.parts[1].code.lines:
        line.confidence = 0.5
    keep_photos(page, Image.new("RGB", (400, 400), "white"))
    assert page.parts[1].show == "reading" and page.parts[1].picture and page.parts[1].note  # shown while reviewing, not in the file

# ---------------------------------------------------------------- samples


def _plain(line: str) -> tuple[int, str]:
    return len(line) - len(line.lstrip()), re.sub(r"\s+", "", line)


@pytest.mark.live
@pytest.mark.parametrize("name", [n for n in PROGRAMS if "lines" in PROGRAMS[n]])
def test_sample_program(name):
    _, d = read_photo(SAMPLES / "code" / name)
    want = PROGRAMS[name]
    got = [x.text for x in d.code.lines]
    print("got:", d.code.language, got, d.warnings)
    assert (d.type, d.code.language) == ("code", want["language"])
    written = [x for x in d.code.lines if x.text.strip()]  # blank lines are layout: no language gives them a meaning
    targets = [x for x in want["lines"] if x.strip()]
    assert len(written) == len(targets)
    for line, target in zip(written, targets):
        # A misread line is acceptable only when it is highlighted: silent mistakes are failures.
        assert _plain(line.text) == _plain(target) or line.confidence < UNSURE_BELOW, (line.text, target)
    if name == "generated-python-bug.jpg":
        assert d.code.lines[0].text.rstrip() == "def is_even(n)"  # not fixed
        assert any(w.startswith("Line 1:") for w in d.warnings)


@pytest.mark.live
def test_sample_notes_with_code():
    _, d = read_photo(SAMPLES / "code" / "generated-notes-with-code.jpg")
    want = PROGRAMS["generated-notes-with-code.jpg"]
    print("got:", [(p.type, p.code and [x.text for x in p.code.lines]) for p in d.parts])
    assert d.type == "mixed"
    lines = [_plain(x.text) for p in d.parts if p.code for x in p.code.lines if x.text.strip()]
    assert lines == [_plain(x) for block in want["code"] for x in block]
    words = " ".join(b.text for p in d.parts if p.text for b in p.text.blocks)
    assert all(w in words for w in want["text"])
    assert not any(p.text and "print(" in b.text for p in d.parts if p.text for b in p.text.blocks)


@pytest.mark.parametrize("lines, want", [
    (["a:", "", "    b", "", "c"], ["a:", "    b", "c"]),  # written on every other line
    (["a:", "", "    b", "", "", "", "c"], ["a:", "    b", "", "c"]),  # with one real blank line
    (["a:", "    b", "", "c"], ["a:", "    b", "", "c"]),  # single spaced: blank lines are real
])
def test_code_written_on_every_other_line(lines, want):
    _, shape, convert = PROMPTS["code"]
    assert [x.text for x in convert(shape(language="python", lines=lines), None).lines] == want


def test_browser_code_editor(page, fake_reader, tmp_path):
    shown = PY.model_copy(deep=True)
    shown.lines[2].confidence = 0.5
    fake_reader(doc(shown))
    page.set_input_files("#drop input", SAMPLES / "code" / "generated-python.jpg")
    page.wait_for_selector("#review .CodeMirror")
    expect(page.locator(".CodeMirror-linebackground.unsure")).to_have_count(1)  # drawn once the editor is visible
    expect(page.locator("#doubts")).to_have_text("1 to check")
    page.wait_for_selector(".status:not(.bad):text('No syntax problem')")
    page.locator(".CodeMirror-line").nth(2).click()
    page.keyboard.press("End")
    page.keyboard.type(" + 1")
    assert page.locator(".CodeMirror-linebackground.unsure").count() == 0, "a checked line is no longer highlighted"
    page.locator(".CodeMirror-line").nth(0).click()
    page.keyboard.press("End")
    page.keyboard.press("Backspace")  # removes the colon after def area(r)
    page.wait_for_selector(".status.bad:text('Line 1:')")
    assert page.locator(".CodeMirror .problem").count() == 1
    with page.expect_download() as d:
        page.click("button[data-format=source]")
    assert d.value.suggested_filename.endswith(".py")
    d.value.save_as(tmp_path / "a.py")
    assert (tmp_path / "a.py").read_text("utf-8").splitlines()[:3] == ["def area(r)", "    # pi is close to 3.14",
                                                                      "    return 3.14 * r * r + 1"]
    page.select_option("#review .fields select", "java")
    with page.expect_download() as d:
        page.click("button[data-format=source]")
    assert d.value.suggested_filename.endswith(".java")
