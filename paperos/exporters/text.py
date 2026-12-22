"""Text -> Word, TXT."""
from pathlib import Path

from paperos.exporters.fonts import FAMILIES
from paperos.model import Block, Text

_STYLES = {"heading": "Heading 1", "paragraph": "Normal", "bullet": "List Bullet", "number": "List Number"}


def to_docx(text: Text, path: Path) -> None:
    from docx import Document

    doc = Document()
    add_to(doc, text)
    doc.save(str(path))


def add_to(doc, text: Text) -> None:
    last, numbering = None, None
    for block in text.blocks:
        paragraph = doc.add_paragraph(style=_STYLES[block.kind])
        _add_runs(paragraph, block)
        if block.kind == "number":
            if last != "number":
                numbering = _new_numbering(doc)
            properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
            properties.get_or_add_ilvl().val = 0
            properties.get_or_add_numId().val = numbering
        last = block.kind


def _add_runs(paragraph, block: Block) -> None:
    from docx.shared import Pt, RGBColor

    for piece in block.pieces():
        run = paragraph.add_run(piece.text)
        run.bold = piece.bold or None
        run.italic = piece.italic or None
        run.underline = piece.underline or None
        if piece.color:
            run.font.color.rgb = RGBColor.from_string(piece.color[1:].upper())
        if piece.font:
            run.font.name = FAMILIES[piece.font]
        if piece.size:
            run.font.size = Pt(piece.size)


def _new_numbering(doc) -> int:
    """Word continues one numbering through the whole file unless each list gets its own, starting at 1."""
    definitions = doc.part.numbering_part.element
    used = doc.part.document.styles["List Number"].element.pPr.numPr.numId.val
    abstract = definitions.num_having_numId(used).abstractNumId.val
    new = definitions.add_num(abstract)
    new.add_lvlOverride(0).add_startOverride(1)
    return new.numId


def to_txt(text: Text, path: Path) -> None:
    out, number, last = [], 0, None
    for block in text.blocks:
        number = number + 1 if block.kind == "number" else 0
        is_item = block.kind in ("bullet", "number")
        if last and not (is_item and last in ("bullet", "number")):
            out.append("")
        mark = {"bullet": "- ", "number": f"{number}. "}.get(block.kind, "")
        out.append(mark + block.text)
        last = block.kind
    path.write_text("\n".join(out) + "\n", "utf-8")
