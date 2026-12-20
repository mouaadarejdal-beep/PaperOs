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


class Node(BaseModel):
    id: str
    text: str = ""
    shape: Literal["rectangle", "rounded", "ellipse", "diamond", "cylinder", "person", "text"] = "rectangle"
    x: float  # top-left corner
    y: float
    w: float = Field(gt=0)
    h: float = Field(gt=0)
    confidence: float = 1.0

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


class Edge(BaseModel):
    source: str
    target: str
    label: str = ""
    arrow: Literal["forward", "both", "none"] = "forward"
    confidence: float = 1.0


class Diagram(BaseModel):
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    nodes: list[Node]
    edges: list[Edge] = Field(default_factory=list)

    def tidy(self) -> "Diagram":
        """Line up shapes that are almost aligned, and make them wide enough for their longest word."""
        d = self.model_copy(deep=True)
        for n in d.nodes:
            slack = 1.5 if n.shape in ("ellipse", "diamond") else 1.0
            needed = max((len(word) for word in n.text.split()), default=0) * 10.5 * slack + 12
            if n.shape not in ("person", "text") and n.w < needed:
                n.x, n.w = n.cx - needed / 2, needed
        for centre, corner, size, limit in (("cx", "x", "w", d.width * 0.03), ("cy", "y", "h", d.height * 0.03)):
            group: list[Node] = []
            for n in sorted(d.nodes, key=lambda n: getattr(n, centre)) + [None]:
                if n and (not group or getattr(n, centre) - getattr(group[0], centre) <= limit):
                    group.append(n)
                    continue
                mean = sum(getattr(g, centre) for g in group) / len(group) if group else 0
                for g in group:
                    setattr(g, corner, mean - getattr(g, size) / 2)
                group = [n]
        return d


class Equation(BaseModel):
    latex: str
    confidence: float = 1.0


class Math(BaseModel):
    equations: list[Equation]


Kind = Literal["diagram", "math", "chart", "table", "text"]


class Look(BaseModel):
    """First glance at a photo, before reading it."""
    type: Kind
    turns: int = Field(0, description="Quarter turns counter-clockwise that make the writing upright")


class Document(BaseModel):
    """`type` says which one of the other fields is filled."""
    type: Kind
    table: Optional[Table] = None
    diagram: Optional[Diagram] = None
    math: Optional[Math] = None
    warnings: list[str] = Field(default_factory=list)

    def is_empty(self) -> bool:
        return not ((self.table and self.table.rows) or (self.diagram and self.diagram.nodes)
                    or (self.math and self.math.equations))
