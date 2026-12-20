"""Text -> Word, TXT."""
from pathlib import Path

from paperos.model import Text

_STYLES = {"heading": "Heading 1", "paragraph": "Normal", "bullet": "List Bullet", "number": "List Number"}


def to_docx(text: Text, path: Path) -> None:
    from docx import Document

    doc = Document()
    for block in text.blocks:
        doc.add_paragraph(block.text, style=_STYLES[block.kind])
    doc.save(str(path))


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
