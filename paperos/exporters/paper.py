"""The page as it was on paper: every part gets the place, size and letter size it had on the photo, in millimetres.

The parts still flow from top to bottom (typed text is never cut off or covered), with the gaps they had on paper."""
import math
import re
from dataclasses import dataclass, field
from statistics import median
from typing import Optional

from paperos.exporters.diagram import bounds
from paperos.exporters.text import HEADING
from paperos.layout import layout
from paperos.model import Document, Table, Text

A4 = (210.0, 297.0)
MARGIN = 5.0  # the least white space around the page: what most printers can reach
MONO = 0.605  # the width of a letter of code, for each point of its size: Courier, the widest one a computer may use
FRAME = 7.0  # the frame around code, in mm: both sides together
PT = 25.4 / 72  # one point in mm
BETWEEN = 4.0  # gap for parts whose place is not known
LETTER = 0.5  # the width of an average letter, for each point of its size
LINE = 1.3  # the height of a line, for each point of its size


@dataclass
class Item:
    number: int  # on the review page
    part: Document
    gap: float  # white space above
    width: float
    height: float  # on paper; 0 when unknown
    size: float  # letters, in points
    filled: float = 0.0  # what the typed version is expected to need

    @property
    def rest(self) -> float:
        return max(0.0, self.height - self.filled)


@dataclass
class Column:
    left: float  # from the left margin
    width: float
    items: list[Item] = field(default_factory=list)


@dataclass
class Line:
    gap: float
    height: float
    columns: list[Column]

    @property
    def rest(self) -> float:
        """White space left under a line with one column."""
        return self.columns[0].items[-1].rest if len(self.columns) == 1 else 0.0


@dataclass
class Sheet:
    width: float
    height: float
    across: float  # mm for the full width and height of the photo, for the editor
    down: float
    lines: list[Line]

    @property
    def wide(self) -> bool:
        return self.width > self.height


def sheets(document: Document) -> Optional[list[Sheet]]:
    """None when the sizes on paper are not known or not wanted: then the parts simply follow each other."""
    parts = [(i, p) for i, p in enumerate(document.parts, 1) if not p.is_empty()]
    pages = list(dict.fromkeys(p.page for _, p in parts))
    if document.arrange != "paper" or not any(p.box for _, p in parts) or any(page >= len(document.sheets) for page in pages):
        return None
    out = [_sheet([(i, p) for i, p in parts if p.page == page], *document.sheets[page]) for page in pages]
    _same_letters([item for s in out for line in s.lines for c in line.columns for item in c.items if item.part.type == "text"])
    for s in out:
        for line in s.lines:
            for column in line.columns:
                for item in column.items:
                    item.filled = _filled(item)
        _fit(s)
    return out


def _fit(sheet: Sheet) -> None:
    """Typed parts that need more height than the written ones take it from the white space, so that one sheet stays one page."""
    def height(column: Column) -> float:
        return sum(i.gap + max(i.height, i.filled) for i in column.items)

    needed = sum(max(line.height, *map(height, line.columns)) for line in sheet.lines)
    gaps = sum(line.gap for line in sheet.lines)
    room = (sheet.height - 2 * MARGIN) * 0.985
    if gaps and needed + gaps > room:
        share = max(0.15, (room - needed) / gaps)
        for line in sheet.lines:
            line.gap *= share
        shrink = (room - share * gaps) / needed
    else:
        shrink = room / needed if needed else 1.0
    if shrink < 1:  # still too much: everything becomes a little smaller together
        for line in sheet.lines:
            line.height *= shrink
            for item in (i for c in line.columns for i in c.items):
                item.gap, item.height, item.filled = item.gap * shrink, item.height * shrink, item.filled * shrink
                item.size = max(6.0, item.size * shrink)


def _sheet(parts: list[tuple[int, Document]], photo_width: float, photo_height: float) -> Sheet:
    width, height = A4 if photo_height >= photo_width else A4[::-1]
    across = min(width, height * photo_width / photo_height)
    down = across * photo_height / photo_width
    boxes = [p.box for _, p in parts if p.box]
    left, top = min((b.x for b in boxes), default=0), min((b.y for b in boxes), default=0)
    wide = (max((b.x + b.w for b in boxes), default=1) - left) * across
    tall = (max((b.y + b.h for b in boxes), default=1) - top) * down
    room, room_down = width - 2 * MARGIN, height - 2 * MARGIN
    shrink = min(1.0, room / wide, 0.97 * room_down / tall)
    across, down = across * shrink, down * shrink
    start = min(max(left * across + (width - across) / 2 - MARGIN, 0), room - wide * shrink)  # from the margin
    first = min(max(top * down - MARGIN, 0), room_down * 0.97 - tall * shrink)

    numbers = {id(p): i for i, p in parts}
    lines, bottom = [], None
    for row in layout([p for _, p in parts]):
        members = [p for _, column in row for p in column]
        placed = [p.box for p in members if p.box]
        y0 = min((b.y for b in placed), default=None)
        y1 = max((b.y + b.h for b in placed), default=None)
        if y0 is None:
            gap = BETWEEN if lines else 0.0
        elif bottom is None:
            gap = max(0.0, first) if not lines else BETWEEN
        else:
            gap = (y0 - bottom) * down if y0 > bottom and all(p.beside for p in members) else BETWEEN
        columns = []
        for _, column in row:
            known = [p.box for p in column if p.box]
            x0 = min((b.x for b in known), default=left)
            x1 = max((b.x + b.w for b in known), default=left + wide / across)
            columns.append(Column(start + (x0 - left) * across, (x1 - x0) * across))
            above = y0  # the first part of a column may start lower than the line does
            for p in column:
                space = max(0.0, (p.box.y - above) * down) if p.box else 0.0
                columns[-1].items.append(Item(numbers[id(p)], p, space, 0.0, p.box.h * down if p.box else 0.0, 11.0))
                above = p.box.y + p.box.h if p.box else above
        _room(columns, room)
        for column in columns:
            for item in column.items:
                item.width = min(column.width, item.part.box.w * across) if item.part.box and item.part.type != "text" else column.width
                item.size = _letters(item)
        lines.append(Line(gap, (y1 - y0) * down if y0 is not None else 0.0, columns))
        bottom = y1 if y1 is not None else bottom
    return Sheet(width, height, across, down, lines)


def _room(columns: list[Column], room: float) -> None:
    """Typed text may need a little more width than handwriting: use free space on the right. Columns never overlap."""
    columns.sort(key=lambda c: c.left)
    for column, after in zip(columns, [*columns[1:], None]):
        end = after.left - 3 if after else room
        if any(i.part.type in ("text", "math", "code") for i in column.items):
            column.width *= 1.08
        column.width = max(12.0, min(column.width, end - column.left))
    for column, after in zip(columns, columns[1:]):
        after.left = max(after.left, column.left + column.width + 2)
        after.width = max(12.0, min(after.width, room - after.left))


def text_height(text: Text, width: float, size: float) -> float:
    total = 0.0
    for block in text.blocks:
        scale = HEADING if block.kind == "heading" else 1.0
        room = width - (6 if block.kind in ("bullet", "number") else 0)
        letters = [(len(r.text), r.size or size * scale) for r in block.pieces()]
        long = sum(n * s for n, s in letters) * LETTER * PT
        total += (max(1, math.ceil(long / max(room, 5))) * LINE + 0.3) * max(s for _, s in letters) * PT
    return total


def _letters(item: Item) -> float:
    """The letter size that makes the typed part as large as the written one."""
    p, width, height = item.part, item.width, item.height
    if p.text and height:
        return next((s / 2 for s in range(60, 16, -1) if text_height(p.text, width, s / 2) - 0.6 * s / 2 * PT <= height * 1.05), 8.0)  # the box on the photo ends at the ink
    if p.math and height:
        n = max(1, len(p.math.equations))
        longest = max((len(re.sub(r"\\[a-zA-Z]+|[{}^_\s]", "x", e.latex).replace("xx", "x")) for e in p.math.equations), default=1)
        return min(32.0, max(9.0, min(height / n / 2.4, width / longest / 0.6) / PT))
    if p.code and height:
        longest = max((len(x.text) for x in p.code.lines), default=1)
        return min(28.0, max(6.5, min((height - FRAME) / max(1, len(p.code.lines)) / 1.2, (width - FRAME) / max(1, longest) / MONO) / PT))
    if p.table and height:
        grid = p.table.grid()
        # Every column must hold its longest word; a cell has a little white space on both sides.
        across = min(width * share / (max((len(word) for row in grid for word in row[c].split()), default=1) + 1.5)
                     for c, share in enumerate(column_shares(p.table)))
        return min(24.0, max(7.0, min(height * min(row_shares(p.table)) * 0.55, across / 0.58) / PT))
    return 11.0


def column_shares(table: Table) -> list[float]:
    """As measured on the photo. Otherwise columns are equal, but one with much longer text gets more room."""
    grid = table.grid()
    if len(table.widths) == len(grid[0]):
        return [w / sum(table.widths) for w in table.widths]
    longest = [min(30, max(6, *(len(row[c]) for row in grid))) for c in range(len(grid[0]))]
    return [n / sum(longest) for n in longest]


def row_shares(table: Table) -> list[float]:
    rows = len(table.grid())
    return [h / sum(table.heights) for h in table.heights] if len(table.heights) == rows else [1 / rows] * rows


def pitch(item: Item) -> float:
    """From one line of code to the next, in mm: as on paper, within what reads well."""
    letters = item.size * PT
    lines = max(1, len(item.part.code.lines))
    return min(2.4 * letters, max(1.2 * letters, (item.height - FRAME) / lines)) if item.height else 1.3 * letters


def _same_letters(items: list[Item]) -> None:
    """Handwriting changes its size a little all the time; a typed page should not."""
    known = [i for i in items if i.height]
    if known:
        usual = round(2 * median(i.size for i in known)) / 2
        for i in items:
            if not i.height or abs(i.size - usual) <= 0.35 * usual:
                i.size = usual


def drawn(item: Item) -> tuple[float, float]:
    """Width and height of a diagram or a chart, in mm."""
    if item.part.diagram:
        x0, y0, x1, y1 = bounds(item.part.diagram, 2)
        shape = (y1 - y0) / (x1 - x0)
    else:
        shape = item.height / item.width if item.height else 0.6
    if not item.height:
        width = min(item.width, 250 / shape)
        return width, width * shape
    width = min(item.width, item.height / shape)
    return width, width * shape


def _filled(item: Item) -> float:
    p = item.part
    if p.type in ("diagram", "chart"):
        return drawn(item)[1]
    if p.text:
        return text_height(p.text, item.width, item.size)
    if p.math:
        return len(p.math.equations) * item.size * PT * 2.6
    if p.code:
        return len(p.code.lines) * pitch(item) + FRAME
    return item.height
