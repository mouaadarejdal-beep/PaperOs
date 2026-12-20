"""A mixed page -> one Word, PDF, LaTeX or Markdown file with every part in its place."""
import io
import re
from html import escape
from itertools import groupby
from pathlib import Path

from paperos.exporters import chart, diagram, math, text, tikz
from paperos.exporters.browser import write_pdf
from paperos.exporters.errors import ExportError
from paperos.latex import to_mathml
from paperos.model import Chart, Diagram, Document, Table, Text


def _parts(page: Document, convert: dict) -> list:
    """Apply the converter of each part's type, in order. Empty parts are left out."""
    out = []
    for i, part in enumerate(page.parts, 1):
        if part.is_empty():
            continue
        try:
            out.append(convert[part.type](getattr(part, part.type)))
        except ExportError as e:
            raise ExportError(f"Part {i}: {e}") from e
    return out

# ---------------------------------------------------------------- Word


def to_docx(page: Document, path: Path) -> None:
    from docx import Document as Word
    from docx.shared import Inches

    doc = Word()

    def picture(png: bytes, inches: float) -> None:
        doc.add_picture(io.BytesIO(png), width=Inches(min(6, inches)))

    def drawing(d: Diagram) -> None:
        png, width, height = diagram.png(d)
        picture(png, min(width / 110, 8 * width / height))  # at most 8 inches high

    _parts(page, {
        "text": lambda t: text.add_to(doc, t),
        "math": lambda m: math.add_to(doc, m),
        "table": lambda t: _word_table(doc, t),
        "diagram": drawing,
        "chart": lambda c: picture(chart.picture(c, "png"), 6),
    })
    doc.save(str(path))


def _word_table(doc, table: Table) -> None:
    grid = table.grid()
    target = doc.add_table(len(grid), len(grid[0]), style="Table Grid")
    for r, c, cell in table.placed():
        spot = target.cell(r, c)
        if cell.rowspan > 1 or cell.colspan > 1:
            spot = spot.merge(target.cell(r + cell.rowspan - 1, c + cell.colspan - 1))
        spot.text = cell.text
        if r == 0:
            for run in spot.paragraphs[0].runs:
                run.bold = True
    doc.add_paragraph()  # otherwise two tables in a row melt together

# ---------------------------------------------------------------- PDF


def to_pdf(page: Document, path: Path) -> None:
    write_pdf("".join(_parts(page, {
        "text": _html_text,
        "math": lambda m: "".join(map(to_mathml, math.formulas(m))),
        "table": _html_table,
        "diagram": lambda d: f"<figure>{diagram.svg_text(d)}</figure>",
        "chart": lambda c: f"<figure>{chart.to_svg_text(c)}</figure>",
    })), path)


def _html_text(t: Text) -> str:
    out = []
    for kind, blocks in groupby(t.blocks, lambda b: b.kind):
        tag = {"heading": "h1", "paragraph": "p"}.get(kind, "li")
        items = "".join(f"<{tag}>{escape(b.text)}</{tag}>" for b in blocks)
        out.append({"bullet": f"<ul>{items}</ul>", "number": f"<ol>{items}</ol>"}.get(kind, items))
    return "".join(out)


def _html_table(t: Table) -> str:
    rows = []
    for r, row in enumerate(t.rows):
        tag = "td" if r else "th"
        rows.append("<tr>" + "".join(f'<{tag} colspan="{c.colspan}" rowspan="{c.rowspan}">{escape(c.text)}</{tag}>' for c in row) + "</tr>")
    return f"<table>{''.join(rows)}</table>"

# ---------------------------------------------------------------- LaTeX


def to_tex(page: Document, path: Path) -> None:
    body = "\n\n".join(_parts(page, {
        "text": tikz.text, "math": lambda m: "\n".join(f"\\[\n{x}\n\\]" for x in math.formulas(m)),
        "table": tikz.table, "diagram": tikz.diagram, "chart": tikz.chart}))
    path.write_text(tikz.document(body), "utf-8")

# ---------------------------------------------------------------- Markdown


def to_md(page: Document, path: Path) -> None:
    path.write_text("\n\n".join(_parts(page, {
        "text": _md_text,
        "math": lambda m: "\n\n".join(f"$$\n{x}\n$$" for x in math.formulas(m)),
        "table": lambda t: _md_table(t.grid()),
        "diagram": _mermaid,
        "chart": _md_chart,
    })) + "\n", "utf-8")


def _md(s: str) -> str:
    s = re.sub(r"([\\`*_\[\]<$|~])", r"\\\1", " ".join(s.split()))
    return re.sub(r"^(#+|[-+>]|\d+(?=[.)]\s))", lambda m: m[1] + "\\" if m[1].isdigit() else "\\" + m[1], s)


def _md_text(t: Text) -> str:
    out = []
    for kind, blocks in groupby(t.blocks, lambda b: b.kind):
        mark = {"heading": "# ", "bullet": "- ", "number": "1. "}.get(kind, "")
        lines = [(f"{i}. " if kind == "number" else mark) + _md(b.text) for i, b in enumerate(blocks, 1)]
        out.append(("\n" if kind in ("bullet", "number") else "\n\n").join(lines))
    return "\n\n".join(out)


def _md_table(rows: list[list]) -> str:
    lines = ["| " + " | ".join(_md("" if v is None else str(v)) for v in row) + " |" for row in rows]
    return "\n".join([lines[0], "|" + " --- |" * len(rows[0]), *lines[1:]])


def _md_chart(c: Chart) -> str:
    head = [f"**{_md(c.title)}**"] if c.title else []
    unit = [_md(c.y_label)] if c.y_label else []
    return "\n\n".join([*head, *unit, _md_table(chart.rows(c))])


_MERMAID = {"rectangle": "[{}]", "rounded": "({})", "ellipse": "(({}))", "diamond": "{{{}}}", "cylinder": "[({})]",
            "person": "([{}])", "text": "[{}]"}


def _mermaid(d: Diagram) -> str:
    """GitHub, Notion and Obsidian draw this block."""
    def quote(s: str) -> str:
        s = " ".join(s.split()).replace("#", "#35;").replace('"', "#quot;").replace("<", "#lt;").replace("`", "#96;")
        return f'"{s or " "}"'

    ids = {n.id: f"n{i}" for i, n in enumerate(d.nodes)}
    lines = [f"    {ids[n.id]}{_MERMAID[n.shape].format(quote(n.text))}" for n in d.nodes]
    for e in diagram.connected(d):
        arrow = {"forward": "-->", "both": "<-->", "none": "---"}[e.arrow]
        lines.append(f"    {ids[e.source]} {arrow}{f'|{quote(e.label)}|' if e.label else ''} {ids[e.target]}")
    return "```mermaid\nflowchart TD\n" + "\n".join(lines) + "\n```"
