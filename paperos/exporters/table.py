"""Table -> Excel, CSV."""
import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from paperos.direction import table_is_rtl
from paperos.model import UNSURE_BELOW, Table
from paperos.values import parse_value


def to_xlsx(table: Table, path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Table"
    ws.sheet_view.rightToLeft = table_is_rtl(table) or None
    widths: dict[int, int] = {}
    for r, c, cell in table.placed():
        target = ws.cell(r + 1, c + 1)
        value, number_format = parse_value(cell.text)
        target.value = value
        if isinstance(value, str):
            target.data_type = "s"  # "=1+1" on paper is text, not a formula
        if number_format:
            target.number_format = number_format
        if r == 0:
            target.font = Font(bold=True)
        if cell.confidence < UNSURE_BELOW:
            target.fill = PatternFill("solid", fgColor="FFF2CC")
            target.comment = Comment("PaperOS was not sure about this cell. Check it against the photo.", "PaperOS")
        if cell.colspan > 1 or cell.rowspan > 1:
            target.alignment = Alignment(horizontal="center", vertical="center")
            ws.merge_cells(start_row=r + 1, start_column=c + 1,
                           end_row=r + cell.rowspan, end_column=c + cell.colspan)
        else:
            widths[c] = max(widths.get(c, 0), len(cell.text))
    for c, width in widths.items():
        ws.column_dimensions[get_column_letter(c + 1)].width = min(60, max(10, width + 3))
    wb.save(path)


def to_csv(table: Table, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # the BOM makes Excel read accents
        csv.writer(f).writerows([parse_value(t).value for t in row] for row in table.grid())
