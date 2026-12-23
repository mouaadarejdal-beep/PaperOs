"""A mixed page -> one Word, PDF, LaTeX or Markdown file with every part in its place."""
import base64
import io
import re
import zipfile
from html import escape
from itertools import groupby
from pathlib import Path
from typing import Optional

from paperos.exporters import chart, code, diagram, math, text, tikz
from paperos.exporters.browser import write_pdf
from paperos.exporters.errors import ExportError
from paperos.exporters.fonts import CSS
from paperos.latex import to_mathml
from paperos.layout import layout
from paperos.model import Block, Chart, Diagram, Document, Table, Text


def _rows(page: Document) -> list:
    """The layout, with each part as (its number on the review page, part)."""
    numbers = {id(p): i for i, p in enumerate(page.parts, 1)}
    return [[(share, [(numbers[id(p)], p) for p in column]) for share, column in row]
            for row in layout([p for p in page.parts if not p.is_empty()])]


def _render(number: int, part: Document, convert: dict) -> list:
    """Apply the converter of the part's type, then "photo" when the photo is wanted too."""
    out = []
    content = getattr(part, part.type, None)
    try:
        if content and part.show != "photo" and not part.model_copy(update={"picture": ""}).is_empty():
            out.append(convert[part.type](content))
        if part.picture and (part.show != "reading" or not out):
            out.append(convert["photo"](_photo(part), part))
    except ExportError as e:
        raise ExportError(f"Part {number}: {e}") from e
    return out


def _photo(part: Document) -> bytes:
    from PIL import Image

    try:
        data = base64.b64decode(part.picture)
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "JPEG":
                raise ValueError("not a JPEG")
            image.load()
        return data
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as e:
        raise ExportError("its photo is damaged. Read the page again.") from e


def _share(part: Document, column: float) -> float:
    """Width of the photo inside its column, close to its size on paper."""
    return min(1.0, max(0.35, part.box.w / column)) if part.box else 1.0

# ---------------------------------------------------------------- Word


def to_docx(page: Document, path: Path) -> None:
    from docx import Document as Word
    from docx.shared import Inches

    doc = Word()
    for row in _rows(page):
        if len(row) == 1:
            _fill(doc, row[0][1], 6)
            continue
        grid = doc.add_table(1, len(row))
        grid.autofit = False
        for cell, (share, parts) in zip(grid.rows[0].cells, row):
            cell.width = Inches(6 * share)
            empty = cell.paragraphs[0]._p  # Word starts every cell with an empty line
            _fill(cell, parts, 6 * share - 0.2)
            if empty.getnext() is not None:
                cell._tc.remove(empty)
        doc.add_paragraph()
    doc.save(str(path))


def _fill(box, parts: list, width: float) -> None:
    """Add parts to the document or to one cell; `width` is in inches."""
    from docx.shared import Inches, RGBColor

    def picture(data: bytes, inches: float) -> None:
        box.add_paragraph().add_run().add_picture(io.BytesIO(data), width=Inches(min(width, inches)))

    def drawing(d: Diagram) -> None:
        png, w, h = diagram.png(d)
        picture(png, min(w / 110, 8 * w / h))  # at most 8 inches high

    def photo(data: bytes, part: Document) -> None:
        if part.note:
            run = box.add_paragraph().add_run(part.note)
            run.italic, run.font.color.rgb = True, RGBColor(0xB4, 0x53, 0x09)
        picture(data, width * _share(part, width / 6))

    for number, part in parts:
        _render(number, part, {
            "text": lambda t: text.add_to(box, t),
            "math": lambda m: math.add_to(box, m),
            "table": lambda t: _word_table(box, t),
            "diagram": drawing,
            "chart": lambda c: picture(chart.picture(c, "png"), 6),
            "code": lambda c: code.add_to(box, c),
            "photo": photo,
        })


def _word_table(doc, table: Table) -> None:
    grid = table.grid()
    target = doc.add_table(len(grid), len(grid[0]))
    target.style = "Table Grid"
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
    def column(parts: list, share: float) -> str:
        return "".join(piece for number, part in parts for piece in _render(number, part, {
            "text": _html_text,
            "math": lambda m: "".join(map(to_mathml, math.formulas(m))),
            "table": _html_table,
            "diagram": lambda d: f"<figure>{diagram.svg_text(d)}</figure>",
            "chart": lambda c: f"<figure>{chart.to_svg_text(c)}</figure>",
            "code": code.html,
            "photo": lambda data, p: _html_photo(data, p, share),
        }))

    out = []
    for row in _rows(page):
        if len(row) == 1:
            out.append(column(row[0][1], 1))
        else:
            widths = " ".join(f"minmax(min-content, {share:.3f}fr)" for share, _ in row)
            cells = "".join(f"<div>{column(parts, share)}</div>" for share, parts in row)
            out.append(f'<div class="row" style="grid-template-columns: {widths}">{cells}</div>')
    write_pdf("".join(out), path)


def _html_photo(data: bytes, part: Document, column: float) -> str:
    note = f"<figcaption>{escape(part.note)}</figcaption>" if part.note else ""
    return (f'<figure>{note}<img style="width: {_share(part, column):.0%}" '
            f'src="data:image/jpeg;base64,{base64.b64encode(data).decode()}"></figure>')


def _html_text(t: Text) -> str:
    out = []
    for kind, blocks in groupby(t.blocks, lambda b: b.kind):
        tag = {"heading": "h1", "paragraph": "p"}.get(kind, "li")
        items = "".join(f"<{tag}>{_html_runs(b)}</{tag}>" for b in blocks)
        out.append({"bullet": f"<ul>{items}</ul>", "number": f"<ol>{items}</ol>"}.get(kind, items))
    return "".join(out)


def _html_runs(block: Block) -> str:
    out = []
    for r in block.pieces():
        html = escape(r.text)
        for on, tag in ((r.bold, "b"), (r.italic, "i"), (r.underline, "u")):
            if on:
                html = f"<{tag}>{html}</{tag}>"
        style = ";".join(filter(None, [f"color:{r.color}" if r.color else "", f"font-family:{CSS[r.font]}" if r.font else "",
                                       f"font-size:{r.size}pt" if r.size else ""]))
        out.append(f'<span style="{style}">{html}</span>' if style else html)
    return "".join(out)


def _html_table(t: Table) -> str:
    rows = []
    for r, row in enumerate(t.rows):
        tag = "td" if r else "th"
        rows.append("<tr>" + "".join(f'<{tag} colspan="{c.colspan}" rowspan="{c.rowspan}">{escape(c.text)}</{tag}>' for c in row) + "</tr>")
    return f"<table>{''.join(rows)}</table>"

# ---------------------------------------------------------------- LaTeX


def to_tex(page: Document, path: Path) -> Optional[Path]:
    """One .tex file, or a .zip with the photos next to it: LaTeX cannot hold pictures itself."""
    photos: dict[str, bytes] = {}

    def photo(data: bytes, part: Document, share: float) -> str:
        name = f"photo-{len(photos) + 1}.jpg"
        photos[name] = data
        return tikz.picture(name, _share(part, share), part.note)

    def column(parts: list, share: float) -> str:
        return "\n\n".join(piece for number, part in parts for piece in _render(number, part, {
            "text": tikz.text,
            "math": lambda m: "\n".join(f"\\[\n{x}\n\\]" for x in math.formulas(m)),
            "table": tikz.table,
            "diagram": lambda d: tikz.diagram(d, 450 * share * 0.95),
            "chart": tikz.chart,
            "code": code.latex,
            "photo": lambda data, p: photo(data, p, share),
        }))

    rows = [[(share, column(parts, share)) for share, parts in row] for row in _rows(page)]
    source = tikz.document("\n\n".join(row[0][1] if len(row) == 1 else tikz.side_by_side(row) for row in rows))
    if not photos:
        path.write_text(source, "utf-8")
        return None
    path = path.with_suffix(".zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("page.tex", source)
        for name, data in photos.items():
            z.writestr(name, data)
    return path

# ---------------------------------------------------------------- Markdown


def to_md(page: Document, path: Path) -> None:
    def photo(data: bytes, part: Document) -> str:
        note = f"> {_md(part.note)}\n\n" if part.note else ""
        return f"{note}![Photo of this part](data:image/jpeg;base64,{base64.b64encode(data).decode()})"

    convert = {
        "text": _md_text,
        "math": lambda m: "\n\n".join(f"$$\n{x}\n$$" for x in math.formulas(m)),
        "table": lambda t: _md_table(t.grid()),
        "diagram": _mermaid,
        "chart": _md_chart,
        "code": code.markdown,
        "photo": photo,
    }
    pieces = [piece for i, p in enumerate(page.parts, 1) if not p.is_empty() for piece in _render(i, p, convert)]
    path.write_text("\n\n".join(pieces) + "\n", "utf-8")


def _md(s: str) -> str:
    s = re.sub(r"([\\`*_\[\]<$|~])", r"\\\1", " ".join(s.split()))
    return re.sub(r"^(#+|[-+>]|\d+(?=[.)]\s))", lambda m: m[1] + "\\" if m[1].isdigit() else "\\" + m[1], s)


def _md_text(t: Text) -> str:
    out = []
    for kind, blocks in groupby(t.blocks, lambda b: b.kind):
        mark = {"heading": "# ", "bullet": "- ", "number": "1. "}.get(kind, "")
        lines = [(f"{i}. " if kind == "number" else mark) + _md_runs(b) for i, b in enumerate(blocks, 1)]
        out.append(("\n" if kind in ("bullet", "number") else "\n\n").join(lines))
    return "\n\n".join(out)


def _md_runs(block: Block) -> str:
    """Bold and italic survive in Markdown; colours, fonts and sizes do not."""
    if not block.runs:
        return _md(block.text)
    out = []
    for r in block.pieces():
        core = re.sub(r"([\\`*_\[\]<$|~])", r"\\\1", " ".join(r.text.split()))
        mark = ("**" if r.bold else "") + ("*" if r.italic else "")
        if mark and core:
            core = f"{mark}{core}{mark[::-1]}"
        lead, tail = (" " if r.text[:1].isspace() else ""), (" " if r.text[-1:].isspace() and r.text.strip() else "")
        out.append(lead + core + tail)
    text = re.sub(r" {2,}", " ", "".join(out)).strip()
    return re.sub(r"^(#+|[-+>]|\d+(?=[.)]\s))", lambda m: m[1] + "\\" if m[1].isdigit() else "\\" + m[1], text)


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
