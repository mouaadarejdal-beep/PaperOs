"""The middle JSON: the only thing readers produce and exporters consume."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

UNSURE_BELOW = 0.8


class Cell(BaseModel):
    text: str = Field("", description="Exactly what is written, including currency signs. Empty if blank.")
    colspan: int = Field(1, ge=1, le=100)
    rowspan: int = Field(1, ge=1, le=1000)
    confidence: float = Field(1.0, description="0 to 1: how sure you are of every character")


class Table(BaseModel):
    """Rows hold only the cells that start there, like HTML: cells covered by a span are left out."""
    rows: list[list[Cell]]

    def placed(self) -> list[tuple[int, int, Cell]]:
        """(row, column, cell) with spans taken into account."""
        taken: set[tuple[int, int]] = set()
        out = []
        for r, row in enumerate(self.rows):
            c = 0
            for cell in row:
                while (r, c) in taken:
                    c += 1
                out.append((r, c, cell))
                for dr in range(cell.rowspan):
                    for dc in range(cell.colspan):
                        taken.add((r + dr, c + dc))
                c += cell.colspan
        return out

    def grid(self) -> list[list[str]]:
        """Plain rectangle of text; a merged cell keeps its text in the top-left corner."""
        placed = self.placed()
        if not placed:
            return []
        height = max(r + c.rowspan for r, _, c in placed)
        width = max(k + c.colspan for _, k, c in placed)
        out = [[""] * width for _ in range(height)]
        for r, k, cell in placed:
            out[r][k] = cell.text
        return out


Kind = Literal["diagram", "math", "chart", "table", "text"]


class Look(BaseModel):
    """First glance at a photo, before reading it."""
    type: Kind
    turns: int = Field(0, description="Quarter turns counter-clockwise that make the writing upright")


class Document(BaseModel):
    """`type` says which one of the other fields is filled."""
    type: Kind
    table: Optional[Table] = None
    warnings: list[str] = Field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.table and self.table.rows)
