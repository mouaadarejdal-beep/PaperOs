"""A mixed page -> one Word, PDF, LaTeX or Markdown file with every part in its place."""
import base64
import io
import re
import zipfile
from html import escape
from itertools import groupby
from pathlib import Path
from typing import Optional, Sequence

from paperos.exporters import chart, code, diagram, math, paper, text, tikz
from paperos.direction import is_rtl, table_is_rtl
from paperos.exporters.browser import as_page, write_pdf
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


def contents(page: Document) -> dict[int, str]:
    """The headings of a document made from several photos, by the identity of their block. A title repeated at the top of
    the next page is listed once. Empty when a table of contents would not help."""
    if len({p.page for p in page.parts}) < 2 or paper.sheets(page):
        return {}
    out, last = {}, None
    for part in page.parts:
        for block in part.text.blocks if part.text and part.show != "photo" else []:
            title = " ".join(block.text.split())
            if block.kind == "heading" and title and title.casefold() != last:
                out[id(block)], last = title, title.casefold()
    return out if len(out) > 1 else {}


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
    sheets = paper.sheets(page)
    if sheets:
        _word_sheets(doc, sheets)
        doc.save(str(path))
        return
    _word_contents(doc, contents(page))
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


def _word_contents(doc, titles: dict[int, str]) -> None:
    """Word's own table of contents, already filled in; Word adds the page numbers when it updates the table."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    if not titles:
        return

    def mark(run, kind: str) -> None:
        part = OxmlElement("w:fldChar")
        part.set(qn("w:fldCharType"), kind)
        if kind == "begin":
            part.set(qn("w:dirty"), "true")
        run._r.append(part)

    doc.add_paragraph().add_run("Contents").bold = True
    for i, title in enumerate(titles.values()):
        p = doc.add_paragraph()
        if not i:
            mark(p.add_run(), "begin")
            code = OxmlElement("w:instrText")
            code.set(qn("xml:space"), "preserve")
            code.text = ' TOC \\o "1-3" \\h \\z \\u '
            p.add_run()._r.append(code)
            mark(p.add_run(), "separate")
        p.add_run(title)
        if i == len(titles) - 1:
            mark(p.add_run(), "end")
    doc.add_page_break()


def _word_sheets(doc, sheets: list[paper.Sheet]) -> None:
    """The sizes and places of the paper: one section per photo, and a table without borders where parts stand side by side."""
    from docx.enum.section import WD_ORIENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt

    def space(box, mm: float) -> None:
        """An empty line of exactly this height."""
        look = box.add_paragraph().paragraph_format
        look.space_before = look.space_after = Pt(0)
        look.line_spacing = Pt(max(1.0, min(1500.0, mm / paper.PT)))

    def item(box, i: paper.Item, left: float, right: float = 0.0) -> None:
        body = box._tc if hasattr(box, "_tc") else box.element.body
        before = len(body)
        convert = {
            "text": lambda t: text.add_to(box, t, i.size),
            "math": lambda m: math.add_to(box, m, i.size),
            "table": lambda t: _word_table(box, t, i.width - 1, i.height, i.size),
            "diagram": lambda d: picture(box, diagram.png(d)[0], i),
            "chart": lambda c: picture(box, chart.picture(c, "png", _inches(i)), i),
            "code": lambda c: code.add_to(box, c, i.size),
            "photo": lambda data, part: (part.note and note(box, part.note), picture(box, data, i))[0],
        }
        _render(i.number, i.part, convert)
        for element in body.iterchildren():  # what was added just now moves to its place
            if body.index(element) < before - (0 if hasattr(box, "_tc") else 1) or not (left or right):
                continue
            if element.tag == qn("w:p"):
                properties = element.get_or_add_pPr()
                own = properties.find(qn("w:numPr")) is not None or "List" in (properties.style or "")
                indent = properties.get_or_add_ind()
                indent.left = Mm(left + (6 if own else 0))
                if right > 1:
                    indent.right = Mm(right)
            elif element.tag == qn("w:tbl"):
                shift = OxmlElement("w:tblInd")
                shift.set(qn("w:w"), str(round(left * 1440 / 25.4)))
                shift.set(qn("w:type"), "dxa")
                element.tblPr.append(shift)

    def picture(box, data: bytes, i: paper.Item) -> None:
        p = box.add_paragraph()
        p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(0)
        p.add_run().add_picture(io.BytesIO(data), width=Mm(paper.drawn(i)[0]))

    def note(box, words: str) -> None:
        _word_note(box, words)

    for n, sheet in enumerate(sheets):
        section = doc.add_section() if n else doc.sections[0]
        section.page_width, section.page_height = Mm(sheet.width), Mm(sheet.height)
        section.orientation = WD_ORIENT.LANDSCAPE if sheet.wide else WD_ORIENT.PORTRAIT
        for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
            setattr(section, side, Mm(paper.MARGIN))
        section.header_distance = section.footer_distance = Mm(5)
        rest = 0.0
        for line in sheet.lines:
            if line.gap + rest > 0.3:
                space(doc, line.gap + rest)
            rest = line.rest
            if len(line.columns) == 1:
                for k, i in enumerate(line.columns[0].items):
                    if k and i.gap + line.columns[0].items[k - 1].rest > 0.3:
                        space(doc, i.gap + line.columns[0].items[k - 1].rest)
                    left = line.columns[0].left
                    item(doc, i, left, sheet.width - 2 * paper.MARGIN - left - i.width)
                continue
            _word_columns(doc, line, lambda box, i: item(box, i, 0.0), space)
            space(doc, 0.3)  # Word joins two tables that touch


def _word_columns(doc, line: paper.Line, item, space) -> None:
    from docx.enum.table import WD_ROW_HEIGHT_RULE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm

    widths, at = [], 0.0
    for column in line.columns:  # a narrow empty cell before every column keeps the white space of the paper
        widths += [max(0.5, column.left - at), column.width]
        at = column.left + column.width
    grid = doc.add_table(1, len(widths))
    grid.autofit = False
    margins = OxmlElement("w:tblCellMar")
    for side in ("left", "right"):
        edge = OxmlElement(f"w:{side}")
        edge.set(qn("w:w"), "0")
        edge.set(qn("w:type"), "dxa")
        margins.append(edge)
    grid._tbl.tblPr.append(margins)
    grid.rows[0].height, grid.rows[0].height_rule = Mm(max(1.0, line.height)), WD_ROW_HEIGHT_RULE.AT_LEAST
    for k, (cell, width) in enumerate(zip(grid.rows[0].cells, widths)):
        grid.columns[k].width = cell.width = Mm(width)
        if k % 2 == 0:
            continue
        empty, rest = cell.paragraphs[0]._p, 0.0
        for i in line.columns[k // 2].items:
            if i.gap + rest > 0.3:
                space(cell, i.gap + rest)
            item(cell, i)
            rest = i.rest
        if empty.getnext() is not None:
            cell._tc.remove(empty)


def _inches(i: paper.Item) -> tuple[float, float]:
    width, height = paper.drawn(i)
    return width / 25.4, height / 25.4


def _word_note(box, words: str) -> None:
    from docx.shared import RGBColor

    run = box.add_paragraph().add_run(words)
    run.italic, run.font.color.rgb = True, RGBColor(0xB4, 0x53, 0x09)


def _fill(box, parts: list, width: float) -> None:
    """Add parts to the document or to one cell; `width` is in inches."""
    from docx.shared import Inches

    def picture(data: bytes, inches: float) -> None:
        box.add_paragraph().add_run().add_picture(io.BytesIO(data), width=Inches(min(width, inches)))

    def drawing(d: Diagram) -> None:
        png, w, h = diagram.png(d)
        picture(png, min(w / 110, 8 * w / h))  # at most 8 inches high

    def photo(data: bytes, part: Document) -> None:
        if part.note:
            _word_note(box, part.note)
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


def _word_table(doc, table: Table, width: float = 0, height: float = 0, size: float = 0) -> None:
    """`width` and `height` in mm and `size` in points, when the size on paper is known."""
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt

    grid = table.grid()
    target = doc.add_table(len(grid), len(grid[0]))
    target.style = "Table Grid"
    rtl = table_is_rtl(table)
    if rtl:
        target._tbl.tblPr.insert_element_before(OxmlElement("w:bidiVisual"), "w:tblStyleRowBandSize", "w:tblStyleColBandSize",
                                                "w:tblW", "w:jc", "w:tblInd", "w:tblBorders", "w:tblLayout", "w:tblLook")
    for r, c, cell in table.placed():
        spot = target.cell(r, c)
        if cell.rowspan > 1 or cell.colspan > 1:
            spot = spot.merge(target.cell(r + cell.rowspan - 1, c + cell.colspan - 1))
        text.add_words(spot.paragraphs[0], cell.text)
        if rtl and not is_rtl(cell.text):
            spot.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        if r == 0:
            for run in spot.paragraphs[0].runs:
                run.bold = True
                run.font.cs_bold = run.font.rtl
    if not size:
        doc.add_paragraph()  # otherwise two tables in a row melt together
        return
    target.autofit = False
    for column, share in zip(target.columns, column_shares(table)):
        column.width = Mm(width * share)
        for cell in column.cells:
            cell.width = Mm(width * share)
    for row in target.rows:
        if height:
            row.height, row.height_rule = Mm(height / len(grid)), WD_ROW_HEIGHT_RULE.AT_LEAST
        for cell in row.cells:
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(0)
                for run in paragraph.runs:
                    run.font.size = Pt(round(size * 2) / 2)
                    if run.font.rtl:
                        letters = OxmlElement("w:szCs")
                        letters.set(qn("w:val"), str(round(size * 2)))
                        run._r.rPr.find(qn("w:sz")).addnext(letters)
    end = doc.add_paragraph().paragraph_format  # two tables that touch would melt together
    end.space_after, end.line_spacing = Pt(0), Pt(1)


def column_shares(table: Table) -> list[float]:
    """Columns are equal, but one with much longer text gets more room."""
    grid = table.grid()
    longest = [min(30, max(6, *(len(row[c]) for row in grid))) for c in range(len(grid[0]))]
    return [n / sum(longest) for n in longest]

# ---------------------------------------------------------------- PDF


def to_pdf(page: Document, path: Path) -> None:
    write_pdf(html(page), path)
    titles = contents(page)
    if titles:  # the browser cannot print page numbers in a list, but the finished file knows them
        from pypdf import PdfReader

        with open(path, "rb") as f:
            pdf = PdfReader(f)
            places = {name.lstrip("/"): pdf.get_destination_page_number(at) + 1 for name, at in pdf.named_destinations.items()}
        numbers = [places.get(f"heading-{i}") for i in range(len(titles))]
        if any(numbers):
            write_pdf(html(page, numbers), path)


def preview(page: Document) -> str:
    """The page of the PDF, for the editor."""
    return as_page(html(page))


def html(page: Document, numbers: Sequence[Optional[int]] = ()) -> str:
    sheets = paper.sheets(page)
    if sheets:
        return "".join(map(_html_sheet, sheets))

    titles = contents(page)
    anchors = {block: f"heading-{i}" for i, block in enumerate(titles)}

    def column(parts: list, share: float) -> str:
        return "".join(piece for number, part in parts for piece in _render(number, part, {
            "text": lambda t: _html_text(t, anchors),
            "math": lambda m: "".join(map(to_mathml, math.formulas(m))),
            "table": _html_table,
            "diagram": lambda d: f"<figure>{diagram.svg_text(d)}</figure>",
            "chart": lambda c: f"<figure>{chart.to_svg_text(c)}</figure>",
            "code": code.html,
            "photo": lambda data, p: _html_photo(data, p, share),
        }))

    out = []
    if titles:
        lines = zip(titles.values(), anchors.values(), [*numbers, *[None] * len(titles)])
        out.append('<nav class="contents"><h2>Contents</h2>' + "".join(
            f'<a href="#{to}"{' dir="rtl"' if is_rtl(title) else ""}><span>{escape(title)}</span><b>{n or ""}</b></a>' for title, to, n in lines) + "</nav>")
    for row in _rows(page):
        if len(row) == 1:
            out.append(column(row[0][1], 1))
        else:
            widths = " ".join(f"minmax(min-content, {share:.3f}fr)" for share, _ in row)
            cells = "".join(f"<div>{column(parts, share)}</div>" for share, parts in row)
            out.append(f'<div class="row" style="grid-template-columns: {widths}">{cells}</div>')
    return "".join(out)


def _html_sheet(sheet: paper.Sheet) -> str:
    """data-part, data-across and data-down let the editor move and resize parts on the preview."""
    def item(i: paper.Item) -> str:
        width, height = paper.drawn(i) if i.part.diagram or i.part.chart or i.part.picture else (i.width, i.height)
        drawing = f'<figure class="drawn" style="width:{width:.1f}mm;height:{height:.1f}mm">'
        pieces = _render(i.number, i.part, {
            "text": _html_text,
            "math": lambda m: "".join(map(to_mathml, math.formulas(m))),
            "table": lambda t: _html_table(t, i.height),
            "diagram": lambda d: f"{drawing}{diagram.svg_text(d)}</figure>",
            "chart": lambda c: f"{drawing}{chart.to_svg_text(c, _inches(i))}</figure>",
            "code": lambda c: code.html(c, i.size),
            "photo": lambda data, part: (f'{f"<figcaption>{escape(part.note)}</figcaption>" if part.note else ""}<img style="width:'
                                         f'{width:.1f}mm" src="data:image/jpeg;base64,{base64.b64encode(data).decode()}">'),
        })
        return (f'<div class="item" data-part="{i.number}" style="margin-top:{i.gap:.1f}mm;min-height:{i.height:.1f}mm;'
                f'width:{i.width:.1f}mm;font-size:{i.size:.1f}pt">{"".join(pieces)}</div>')

    lines = []
    for line in sheet.lines:
        columns, at = [], 0.0
        for c in line.columns:
            columns.append(f'<div style="margin-left:{c.left - at:.1f}mm;width:{c.width:.1f}mm">{"".join(map(item, c.items))}</div>')
            at = c.left + c.width
        lines.append(f'<div class="line" style="margin-top:{line.gap:.1f}mm;min-height:{line.height:.1f}mm">{"".join(columns)}</div>')
    return (f'<section class="sheet {"wide" if sheet.wide else "tall"}" data-across="{sheet.across:.2f}" data-down="{sheet.down:.2f}">'
            f'{"".join(lines)}</section>')


def _html_photo(data: bytes, part: Document, column: float) -> str:
    note = f"<figcaption>{escape(part.note)}</figcaption>" if part.note else ""
    return (f'<figure>{note}<img style="width: {_share(part, column):.0%}" '
            f'src="data:image/jpeg;base64,{base64.b64encode(data).decode()}"></figure>')


def _html_text(t: Text, anchors: Optional[dict[int, str]] = None) -> str:
    out = []
    for (kind, rtl), blocks in groupby(t.blocks, lambda b: (b.kind, is_rtl(b.text))):
        tag, way = {"heading": "h1", "paragraph": "p"}.get(kind, "li"), ' dir="rtl"' if rtl else ""
        names = [(f' id="{anchors[id(b)]}"' if anchors and id(b) in anchors else "", b) for b in blocks]
        items = "".join(f"<{tag}{name}{way}>{_html_runs(b)}</{tag}>" for name, b in names)
        out.append({"bullet": f"<ul{way}>{items}</ul>", "number": f"<ol{way}>{items}</ol>"}.get(kind, items))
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


def _html_table(t: Table, height: float = 0) -> str:
    rows = []
    tall = f' style="height:{height / len(t.rows):.1f}mm"' if height else ""
    for r, row in enumerate(t.rows):
        tag = "td" if r else "th"
        rows.append(f"<tr{tall}>" + "".join(f'<{tag} colspan="{c.colspan}" rowspan="{c.rowspan}" dir="auto">{escape(c.text)}</{tag}>' for c in row) + "</tr>")
    return f"<table{' dir="rtl"' if table_is_rtl(t) else ''}>{''.join(rows)}</table>"

# ---------------------------------------------------------------- LaTeX


def to_tex(page: Document, path: Path) -> Optional[Path]:
    """One .tex file, or a .zip with the photos next to it: LaTeX cannot hold pictures itself."""
    photos: dict[str, bytes] = {}
    titles = contents(page)

    def photo(data: bytes, part: Document, share: float) -> str:
        name = f"photo-{len(photos) + 1}.jpg"
        photos[name] = data
        return tikz.picture(name, _share(part, share), part.note)

    def column(parts: list, share: float) -> str:
        return "\n\n".join(piece for number, part in parts for piece in _render(number, part, {
            "text": lambda t: tikz.text(t, listed=titles),
            "math": lambda m: "\n".join(f"\\[\n{x}\n\\]" for x in math.formulas(m)),
            "table": tikz.table,
            "diagram": lambda d: tikz.diagram(d, 450 * share * 0.95),
            "chart": tikz.chart,
            "code": code.latex,
            "photo": lambda data, p: photo(data, p, share),
        }))

    def item(i: paper.Item) -> str:
        width, height = (x / paper.PT for x in paper.drawn(i)) if i.part.diagram or i.part.chart or i.part.picture else (0, 0)
        pieces = _render(i.number, i.part, {
            "text": lambda t: tikz.text(t, i.size),
            "math": lambda m: "\n".join(f"\\[\n{x}\n\\]" for x in math.formulas(m)),
            "table": lambda t: tikz.table(t, i.width / paper.PT, i.height / paper.PT, i.size, column_shares(t)),
            "diagram": lambda d: tikz.diagram(d, width, exact=True),
            "chart": lambda c: tikz.chart(c, width, height),
            "code": code.latex,
            "photo": lambda data, p: photo(data, p, width / (i.width / paper.PT) * (0.999 if p.box is None else p.box.w)),
        })
        return tikz.sized("\n\n".join(pieces), i.width, min(i.size, 9) if i.part.chart else i.size)

    def line(l: paper.Line) -> str:
        columns, at = [], 0.0
        for c in l.columns:
            body, rest = [], 0.0
            for i in c.items:
                body.append((f"\\vspace*{{{i.gap + rest:.1f}mm}}\n" if i.gap + rest > 0.3 else "") + item(i))
                rest = i.rest
            columns.append(tikz.column(c.left - at, c.width, "\n".join(body)))
            at = c.left + c.width
        return "%\n".join(columns)

    sheets = paper.sheets(page)
    if sheets:
        pages = []
        for sheet in sheets:
            out, rest = [], 0.0
            for l in sheet.lines:
                out.append(f"\\vspace*{{{l.gap + rest:.1f}mm}}\n" + line(l))
                rest = l.rest
            body = "\n\n".join(out)
            pages.append(body if sheet.wide == sheets[0].wide else f"\\begin{{landscape}}\n{body}\n\\end{{landscape}}")
        source = tikz.document("\n\n\\newpage\n".join(pages), "landscape,margin=1cm" if sheets[0].wide else "margin=1cm", exact=True)
    else:
        rows = [[(share, column(parts, share)) for share, parts in row] for row in _rows(page)]
        source = tikz.document(("\\tableofcontents\n\\newpage\n\n" if titles else "")
                               + "\n\n".join(row[0][1] if len(row) == 1 else tikz.side_by_side(row) for row in rows))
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
        "table": lambda t: _md_rtl(_md_table(t.grid())) if table_is_rtl(t) else _md_table(t.grid()),
        "diagram": _mermaid,
        "chart": _md_chart,
        "code": code.markdown,
        "photo": photo,
    }
    titles = contents(page).values()
    pieces = ["\n".join(["**Contents**\n", *(f"- [{_md(t)}](#{_slug(t)})" for t in titles)])] if titles else []
    pieces += [piece for i, p in enumerate(page.parts, 1) if not p.is_empty() for piece in _render(i, p, convert)]
    path.write_text("\n\n".join(pieces) + "\n", "utf-8")


def _slug(title: str) -> str:
    """The anchor GitHub, GitLab and VS Code give a heading."""
    return re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")


def _md(s: str) -> str:
    s = re.sub(r"([\\`*_\[\]<$|~])", r"\\\1", " ".join(s.split()))
    return re.sub(r"^(#+|[-+>]|\d+(?=[.)]\s))", lambda m: m[1] + "\\" if m[1].isdigit() else "\\" + m[1], s)


def _md_text(t: Text) -> str:
    out = []
    for (kind, rtl), blocks in groupby(t.blocks, lambda b: (b.kind, is_rtl(b.text))):
        mark = {"heading": "# ", "bullet": "- ", "number": "1. "}.get(kind, "")
        lines = [(f"{i}. " if kind == "number" else mark) + _md_runs(b) for i, b in enumerate(blocks, 1)]
        body = ("\n" if kind in ("bullet", "number") else "\n\n").join(lines)
        out.append(_md_rtl(body) if rtl else body)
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


def _md_rtl(body: str) -> str:
    """Markdown has no word for the direction of the text, but takes this piece of HTML."""
    return f'<div dir="rtl">\n\n{body}\n\n</div>'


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
