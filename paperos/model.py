"""The middle JSON: the only thing readers produce and exporters consume."""
import re
from typing import Annotated, Literal, Optional, Union

from pydantic import AfterValidator, BaseModel, Field, PositiveFloat, field_validator, model_validator

UNSURE_BELOW = 0.8

# Office files cannot contain control characters, so they never enter the middle JSON.
Str = Annotated[str, AfterValidator(lambda s: re.sub(r"[\x00-\x08\x0b-\x1f\x7f\ufffe\uffff]", "", s))]
# Colours chosen in the editor: "#rrggbb" only, so that no exporter has to escape them.
Color = Optional[Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]]
FONTS = ("serif", "sans", "mono", "hand")


class Cell(BaseModel):
    text: Str = Field("", description="Exactly what is written, including currency signs. Empty if blank.")
    colspan: int = Field(1, ge=1, le=100)
    rowspan: int = Field(1, ge=1, le=1000)
    confidence: float = Field(1.0, description="0 to 1: how sure you are of every character")


class Table(BaseModel):
    """Rows hold only the cells that start there, like HTML: cells covered by a span are left out."""
    rows: list[list[Cell]]
    widths: list[PositiveFloat] = Field(default_factory=list, description="Shares of the columns, measured on the photo")
    heights: list[PositiveFloat] = Field(default_factory=list, description="Shares of the rows, measured on the photo")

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

    def without_blank_rows(self) -> "Table":
        """The gap between two ruled lines is sometimes read as a row. Rows that share a merged cell with another row stay."""
        placed = self.placed()
        tied = {r + i for r, _, cell in placed if cell.rowspan > 1 for i in range(cell.rowspan)}
        written = {r for r, _, cell in placed if cell.text.strip()}
        keep = [r for r in range(len(self.rows)) if r in written or r in tied]
        if not written or len(keep) == len(self.rows):
            return self
        heights = [self.heights[r] for r in keep] if len(self.heights) == len(self.rows) else []
        return self.model_copy(update={"rows": [self.rows[r] for r in keep], "heights": heights})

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
    text: Str = ""
    shape: Literal["rectangle", "rounded", "ellipse", "diamond", "cylinder", "person", "text"] = "rectangle"
    x: float  # top-left corner
    y: float
    w: float = Field(gt=0)
    h: float = Field(gt=0)
    confidence: float = 1.0
    fill: Color = None  # None: white, or see-through for an empty circle
    stroke: Color = None  # outline and label; None: ink

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


class Edge(BaseModel):
    source: str
    target: str
    label: Str = ""
    arrow: Literal["forward", "both", "none"] = "forward"
    confidence: float = 1.0
    color: Color = None
    dashed: bool = False
    via: list[tuple[float, float]] = Field(default_factory=list, max_length=8, description="Points a curved line goes through")


class Diagram(BaseModel):
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    nodes: list[Node]
    edges: list[Edge] = Field(default_factory=list)

    def tidy(self) -> "Diagram":
        """Line up shapes that are almost aligned. They keep the size they have on paper, except when their longest word would
        not even fit in small letters."""
        d = self.model_copy(deep=True)
        lines, d.edges = d.edges, []
        for e in lines:  # a plain line is sometimes listed twice, once from each of its ends
            if e.arrow != "none" or not any(o.arrow == "none" and (o.source, o.target, o.label) == (e.target, e.source, e.label)
                                            for o in d.edges):
                d.edges.append(e)
        for n in d.nodes:
            slack = 1.6 if n.shape == "diamond" else 1.3 if n.shape == "ellipse" else 1.0
            needed = max((len(word) for word in n.text.split()), default=0) * 5.6 * slack + 8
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
    latex: Str
    confidence: float = 1.0


class Math(BaseModel):
    equations: list[Equation]


class Point(BaseModel):
    value: Optional[float] = Field(None, allow_inf_nan=False)
    confidence: float = 1.0


class Series(BaseModel):
    name: Str = ""
    points: list[Point]


class Chart(BaseModel):
    """Every series has one point per category."""
    kind: Literal["bar", "line"]
    title: Str = ""
    x_label: Str = ""
    y_label: Str = ""
    categories: list[Str]
    series: list[Series]


class Run(BaseModel):
    """A piece of a block with one look, set in the editor."""
    text: Str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    color: Color = None
    font: Optional[Literal[FONTS]] = None
    size: Optional[int] = Field(None, ge=8, le=48, description="Points")

    @property
    def plain(self) -> bool:
        return self == Run(text=self.text)


class Block(BaseModel):
    """`runs` is empty until the user styles the text; then `text` is always their text put together."""
    kind: Literal["heading", "paragraph", "bullet", "number"] = "paragraph"
    text: Str = ""
    confidence: float = 1.0
    runs: list[Run] = Field(default_factory=list)

    @model_validator(mode="after")
    def _same_text(self):
        if self.runs:
            self.text = "".join(r.text for r in self.runs)
        return self

    def pieces(self) -> list[Run]:
        """The block as runs, also when it has no styles."""
        return self.runs or [Run(text=self.text)]


class Text(BaseModel):
    blocks: list[Block]


# Programming languages: id -> (name shown to people, file extension).
LANGUAGES = {
    "python": ("Python", "py"), "java": ("Java", "java"), "c": ("C", "c"), "cpp": ("C++", "cpp"), "csharp": ("C#", "cs"),
    "javascript": ("JavaScript", "js"), "typescript": ("TypeScript", "ts"), "html": ("HTML", "html"), "css": ("CSS", "css"),
    "sql": ("SQL", "sql"), "php": ("PHP", "php"), "ruby": ("Ruby", "rb"), "go": ("Go", "go"), "rust": ("Rust", "rs"),
    "kotlin": ("Kotlin", "kt"), "swift": ("Swift", "swift"), "r": ("R", "r"), "matlab": ("MATLAB", "m"),
    "bash": ("Shell", "sh"), "pascal": ("Pascal", "pas"), "other": ("Other or pseudo-code", "txt"),
}
Language = Literal[tuple(LANGUAGES)]


class CodeLine(BaseModel):
    text: Str = Field("", description="The line as written, with the spaces that indent it")
    confidence: float = 1.0


class Code(BaseModel):
    """A program, line by line, exactly as written: never corrected."""
    language: Language = "other"
    lines: list[CodeLine]

    @property
    def source(self) -> str:
        return "\n".join(line.text for line in self.lines) + "\n"


Kind = Literal["diagram", "math", "chart", "table", "text", "code", "mixed"]


class Look(BaseModel):
    """First glance at a photo, before reading it."""
    type: Kind
    whiteboard: bool = Field(False, description="A whiteboard photo: glare and marker colours need their own cleanup")
    turns: int = Field(0, description="Quarter turns counter-clockwise that make the writing upright")


class Box(BaseModel):
    """A place on the photo, as fractions of its width and height."""
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class Document(BaseModel):
    """`type` says which one of the other fields is filled. A mixed page has parts, in reading order.
    A part of type "image" is a sketch the reader found but cannot write down: it never reaches the finished document."""
    type: Union[Kind, Literal["image"]]
    table: Optional[Table] = None
    diagram: Optional[Diagram] = None
    math: Optional[Math] = None
    chart: Optional[Chart] = None
    text: Optional[Text] = None
    code: Optional[Code] = None
    parts: list["Document"] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    sheets: list[tuple[PositiveFloat, PositiveFloat]] = Field(default_factory=list, max_length=100, description="Width and height of each photo")
    arrange: Literal["paper", "clean"] = Field("paper", description="Sizes and places as on paper, or one part after the other")
    # Only for the parts of a mixed page:
    box: Optional[Box] = None
    color: Optional[Str] = Field(None, description="Colour of the ink, when it was recognised")
    beside: bool = Field(True, description="Off once the user moved the part: it no longer sits next to others")
    page: int = Field(0, ge=0, le=99, description="The photo this part comes from, when several photos make one document")

    @field_validator("parts")
    @classmethod
    def _one_level(cls, parts):
        if any(p.type == "mixed" for p in parts):
            raise ValueError("a part of a mixed page cannot be mixed itself")
        return parts

    def is_empty(self) -> bool:
        return not ((self.table and self.table.rows) or (self.diagram and self.diagram.nodes)
                    or (self.math and self.math.equations) or (self.text and self.text.blocks)
                    or (self.code and any(line.text.strip() for line in self.code.lines))
                    or (self.chart and self.chart.categories and self.chart.series)
                    or any(not p.is_empty() for p in self.parts))
