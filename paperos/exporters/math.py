"""Equations -> LaTeX, Word, PowerPoint, Markdown, PDF, and the preview of the review page."""
import io
from html import escape
from pathlib import Path

from lxml import etree

from paperos.exporters.browser import write_pdf
from paperos.exporters.errors import ExportError
from paperos.exporters.omml import M, to_omml
from paperos.latex import clean_latex, problem_with, to_mathml
from paperos.model import Math


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def formulas(math: Math) -> list[str]:
    out = []
    for i, equation in enumerate(math.equations, 1):
        latex = clean_latex(equation.latex)
        if not latex:
            continue
        problem = problem_with(latex)
        if problem:
            raise ExportError(f"Equation {i} cannot be exported: {problem}.")
        out.append(latex)
    if not out:
        raise ExportError("There is no equation to export.")
    return out


def to_tex(math: Math, path: Path) -> None:
    body = "\n".join(f"\\[\n{latex}\n\\]" for latex in formulas(math))
    path.write_text("\\documentclass{article}\n\\usepackage{amsmath,amssymb}\n\\begin{document}\n"
                    f"{body}\n\\end{{document}}\n", "utf-8")


def to_md(math: Math, path: Path) -> None:
    path.write_text("\n\n".join(f"$$\n{latex}\n$$" for latex in formulas(math)) + "\n", "utf-8")


def to_docx(math: Math, path: Path) -> None:
    from docx import Document

    doc = Document()
    add_to(doc, math)
    doc.save(str(path))


def add_to(doc, math: Math, size: float = 0) -> None:
    for latex in formulas(math):
        block = etree.SubElement(doc.add_paragraph()._p, f"{{{M}}}oMathPara", nsmap={"m": M})
        block.append(to_omml(latex))
        if size:
            for run in block.iter(f"{{{M}}}r"):
                look = etree.Element(f"{{{W}}}rPr", nsmap={"w": W})
                etree.SubElement(look, f"{{{W}}}rFonts", {f"{{{W}}}ascii": "Cambria Math", f"{{{W}}}hAnsi": "Cambria Math"})
                etree.SubElement(look, f"{{{W}}}sz", {f"{{{W}}}val": str(round(size * 2))})
                run.insert(len(run) - 1, look)  # after m:rPr, before the text


_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_SLIDE_EQUATION = f"""<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
    xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="{_A}"
    xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main">
  <mc:Choice Requires="a14">{{shape}}</mc:Choice>
  <mc:Fallback>{{fallback}}</mc:Fallback>
</mc:AlternateContent>"""
_SLIDE_SHAPE = """<p:sp><p:nvSpPr><p:cNvPr id="2" name="Equation"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
<p:spPr><a:xfrm><a:off x="609600" y="2400000"/><a:ext cx="10972800" cy="2000000"/></a:xfrm>
<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>
<p:txBody><a:bodyPr wrap="square" anchor="ctr"><a:normAutofit/></a:bodyPr><a:lstStyle/><a:p>{content}</a:p></p:txBody></p:sp>"""
_SLIDE_FONT = f'<a:rPr xmlns:a="{_A}" lang="en-US" sz="3600"><a:latin typeface="Cambria Math"/></a:rPr>'


def to_pptx(math: Math, path: Path) -> None:
    """One slide per equation. Old versions without equation support show the LaTeX text."""
    from pptx import Presentation
    from pptx.util import Emu

    deck = Presentation()
    deck.slide_width, deck.slide_height = Emu(12192000), Emu(6858000)
    for latex in formulas(math):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        equation = to_omml(latex)
        for run in equation.iter(f"{{{M}}}r"):  # PowerPoint keeps the text size inside each run
            run.insert(len(run) - 1, etree.fromstring(_SLIDE_FONT))
        formula = (f'<a14:m><m:oMathPara xmlns:m="{M}">{etree.tostring(equation, encoding="unicode")}'
                   '</m:oMathPara></a14:m>')
        slide.shapes._spTree.append(etree.fromstring(_SLIDE_EQUATION.format(
            shape=_SLIDE_SHAPE.format(content=formula),
            fallback=_SLIDE_SHAPE.format(content=f"<a:r><a:t>{escape(latex)}</a:t></a:r>"))))
    deck.save(str(path))


def to_pdf(math: Math, path: Path) -> None:
    from matplotlib import mathtext
    from matplotlib.font_manager import FontProperties
    from pypdf import PdfReader, PdfWriter, Transformation

    pages = []
    for latex in formulas(math):
        buffer = io.BytesIO()
        try:
            mathtext.math_to_image(f"${' '.join(latex.split())}$", buffer, prop=FontProperties(size=20), format="pdf")
        except (ValueError, RuntimeError):  # matrices and systems are beyond it, but not beyond a browser
            return write_pdf("".join(map(to_mathml, formulas(math))), path, "Equations")
        pages.append(PdfReader(buffer).pages[0])
    width = max(595.0, *(float(p.mediabox.width) + 100 for p in pages))
    height = max(842.0, 120 + sum(float(p.mediabox.height) + 36 for p in pages))
    writer = PdfWriter()
    sheet = writer.add_blank_page(width, height)
    y = height - 60
    for page in pages:
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        y -= h
        sheet.merge_transformed_page(page, Transformation().translate((width - w) / 2, y))
        y -= 36
    writer.write(str(path))


def preview(math: Math) -> str:
    """Browsers draw MathML themselves."""
    parts = []
    for i, equation in enumerate(math.equations, 1):
        latex = clean_latex(equation.latex)
        problem = problem_with(latex) if latex else "it is empty"
        parts.append(f"<p>Equation {i}: {escape(problem)}.</p>" if problem else to_mathml(latex))
    return f'<div xmlns="http://www.w3.org/1999/xhtml" class="formulas">{"".join(parts)}</div>'
