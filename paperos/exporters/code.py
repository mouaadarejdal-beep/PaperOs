"""Code -> source file, Jupyter notebook, Markdown, Word and PDF (with colours from Pygments)."""
import json
import re
from html import escape
from pathlib import Path

from paperos.model import LANGUAGES, Code

INK = "#1b2040"


def extension(code: Code) -> str:
    return LANGUAGES[code.language][1]


def to_source(code: Code, path: Path) -> Path:
    """A file with the language's own extension, such as .py or .java."""
    path = path.with_suffix("." + extension(code))
    path.write_text(code.source, "utf-8", newline="\n")
    return path


def cells(code: Code) -> list[str]:
    """Notebook cells: a new one where a blank line is followed by a line that is not indented, such as a new function."""
    out, current = [], []
    for i, line in enumerate(code.lines):
        after_blank = i and not code.lines[i - 1].text.strip()
        if after_blank and line.text.strip() and not line.text[:1].isspace() and any(x.strip() for x in current):
            out.append(current)
            current = []
        current.append(line.text)
    out.append(current)
    return ["\n".join(cell).strip("\n") for cell in out if any(x.strip() for x in cell)]


def to_ipynb(code: Code, path: Path) -> None:
    def cell(i: int, source: str) -> dict:
        lines = source.split("\n")
        return {"cell_type": "code", "execution_count": None, "id": f"paperos-{i}", "metadata": {}, "outputs": [],
                "source": [x + "\n" for x in lines[:-1]] + lines[-1:]}

    metadata = {"language_info": {"name": code.language if code.language != "other" else "text"}}
    if code.language == "python":
        metadata["kernelspec"] = {"display_name": "Python 3", "language": "python", "name": "python3"}
    notebook = {"cells": [cell(i, s) for i, s in enumerate(cells(code), 1)], "metadata": metadata, "nbformat": 4, "nbformat_minor": 5}
    path.write_text(json.dumps(notebook, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")


def markdown(code: Code) -> str:
    fence = "```"
    while fence in code.source:  # a fence inside the code would end the block early
        fence += "`"
    language = "" if code.language == "other" else code.language
    return f"{fence}{language}\n{code.source}{fence}"


def to_md(code: Code, path: Path) -> None:
    path.write_text(markdown(code) + "\n", "utf-8", newline="\n")

# ---------------------------------------------------------------- colours


def _lexer(code: Code):
    from pygments.lexers import get_lexer_by_name
    from pygments.util import ClassNotFound

    name = {"other": "text", "matlab": "matlab"}.get(code.language, code.language)
    try:
        return get_lexer_by_name(name, stripnl=False, ensurenl=False, **({"startinline": True} if name == "php" else {}))
    except ClassNotFound:
        return get_lexer_by_name("text", stripnl=False, ensurenl=False)


def tokens(code: Code) -> list[list[tuple[str, dict]]]:
    """Each line as pieces of (text, look): look has color ('#rrggbb' or None), bold and italic."""
    from pygments import lex
    from pygments.styles import get_style_by_name

    style = get_style_by_name("default")
    lines: list[list[tuple[str, dict]]] = [[]]
    for kind, value in lex(code.source, _lexer(code)):
        look = style.style_for_token(kind)
        look = {"color": f"#{look['color']}" if look["color"] else None, "bold": look["bold"], "italic": look["italic"]}
        for i, piece in enumerate(value.split("\n")):
            if i:
                lines.append([])
            if piece:
                lines[-1].append((piece, look))
    return lines[:len(code.lines)]


def html(code: Code, size: float = 10, pitch: float = 0) -> str:
    """`size` and `pitch` (from line to line) in points."""
    out = []
    for line in tokens(code):
        pieces = []
        for text, look in line:
            style = ";".join(filter(None, [f"color:{look['color']}" if look["color"] else "",
                                           "font-weight:bold" if look["bold"] else "", "font-style:italic" if look["italic"] else ""]))
            pieces.append(f'<span style="{style}">{escape(text)}</span>' if style else escape(text))
        out.append("".join(pieces))
    return (f'<pre style="font: {size:.1f}pt/{pitch or size * 1.3:.1f}pt Consolas, \'Courier New\', monospace; white-space: pre-wrap; background: #f6f7f9; '
            f'border: 1px solid #dde1e6; border-radius: 4pt; padding: 8pt 10pt; color: {INK}; text-align: left">'
            + "\n".join(out) + "</pre>")


def to_pdf(code: Code, path: Path) -> None:
    from paperos.exporters.browser import write_pdf

    write_pdf(html(code), path, title=f"{LANGUAGES[code.language][0]} code")


def add_to(doc, code: Code, size: float = 10, pitch: float = 0) -> None:
    """Word: one paragraph per line, in a monospaced font, with the colours of the editor."""
    from docx.shared import Pt, RGBColor

    for line in tokens(code) or [[]]:
        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(0)
        paragraph.paragraph_format.space_before = Pt(0)
        if pitch:
            paragraph.paragraph_format.line_spacing = Pt(pitch)
        for text, look in line or [("", {})]:
            run = paragraph.add_run(text)
            run.font.name, run.font.size = "Consolas", Pt(round(size * 2) / 2)
            run.bold, run.italic = look.get("bold") or None, look.get("italic") or None
            if look.get("color"):
                run.font.color.rgb = RGBColor.from_string(look["color"][1:].upper())
    if not pitch:
        doc.add_paragraph()


def to_docx(code: Code, path: Path) -> None:
    from docx import Document

    doc = Document()
    add_to(doc, code)
    doc.save(str(path))

# ---------------------------------------------------------------- LaTeX

_LISTINGS = {"python": "Python", "java": "Java", "c": "C", "cpp": "C++", "csharp": "[Sharp]C", "html": "HTML", "sql": "SQL",
             "php": "PHP", "ruby": "Ruby", "r": "R", "matlab": "Matlab", "bash": "bash", "pascal": "Pascal"}


def latex(code: Code) -> str:
    """listings colours keywords, but reads bytes: code with accents or symbols goes in a plain verbatim block."""
    source = code.source.replace("\t", "    ")
    end = re.compile(r"\\end\s*\{(lstlisting|verbatim)\}")
    if end.search(source):
        source = end.sub(lambda m: m.group(0).replace("\\", "\\ "), source)
    if any(ord(c) > 127 for c in source):
        return f"\\begin{{verbatim}}\n{source}\\end{{verbatim}}"
    language = f"[language={{{_LISTINGS[code.language]}}}]" if code.language in _LISTINGS else ""
    return f"\\begin{{lstlisting}}{language}\n{source}\\end{{lstlisting}}"


def to_tex(code: Code, path: Path) -> None:
    from paperos.exporters.tikz import document

    path.write_text(document(latex(code)), "utf-8", newline="\n")
