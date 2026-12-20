"""AI readers: image in, middle JSON out. Nothing outside this file knows about Gemini."""
import io
import logging
import os
import time
from pathlib import Path
from typing import Literal, Protocol, Sequence, TypeVar

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

from pydantic import BaseModel, Field

from paperos.latex import clean_latex
from paperos.model import Diagram, Document, Edge, Equation, Kind, Look, Math, Node, Table

# Tried in order: when a model is overloaded or slow, the next one takes over.
DEFAULT_MODELS = "gemini-2.5-flash,gemini-3.1-flash-lite"
# A different model for the second read, so that both rarely make the same mistake.
SECOND_MODELS = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
TIMEOUT_MS = 25_000
# Tokens a model may spend on reasoning first. Following arrows needs it; tables are read well without.
THINKING = {"diagram": 4096}

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

LOOK_PROMPT = """The same page of paper is shown four times, turned differently, labelled A, B, C, D in red.
Answer in JSON.

upright: the copy in which a person can read the writing normally, from left to right.

type:
- diagram: boxes or circles joined by arrows or lines, flowcharts, graphs of nodes, architecture sketches, Venn diagrams
- math: equations or formulas
- chart: bars or lines plotted on axes, showing data
- table: rows and columns of cells
- text: sentences, notes or lists
If the page mixes types, choose diagram when there is a flowchart or a node graph, otherwise the largest one.
"""


class _LookAnswer(BaseModel):
    upright: Literal["A", "B", "C", "D"]
    type: Kind


_COPY = "You transcribe a photo of paper into JSON. Copy what is there; never correct, complete or compute.\n"


class _Shape(BaseModel):
    id: str
    text: str = Field(description="The label exactly as written, or empty if the shape has none")
    shape: Literal["rectangle", "rounded", "ellipse", "diamond", "cylinder", "person", "text"]
    box_2d: list[int] = Field(min_length=4, max_length=4, description="[ymin, xmin, ymax, xmax], 0 to 1000")


class _Arrow(BaseModel):
    source: str = Field(description="id of the shape where the line starts")
    target: str = Field(description="id of the shape the arrowhead touches or points at")
    label: str = Field(description="Text written next to the line, or empty")
    arrow: Literal["forward", "both", "none"] = Field(description="none: plain line without any head")


class _DiagramAnswer(BaseModel):
    nodes: list[_Shape]
    edges: list[_Arrow]


class _MathAnswer(BaseModel):
    equations: list[str] = Field(description="LaTeX of each equation, without $ signs")


def _to_diagram(answer: _DiagramAnswer, image: Image.Image) -> Diagram:
    scale = 1000 / max(image.size)
    width, height = image.width * scale, image.height * scale
    nodes = []
    for n in answer.nodes:
        top, left, bottom, right = n.box_2d
        nodes.append(Node(id=n.id, text=n.text, shape=n.shape, x=left * width / 1000, y=top * height / 1000,
                          w=max(20, (right - left) * width / 1000), h=max(20, (bottom - top) * height / 1000)))
    ids = {n.id for n in nodes}
    edges = [Edge(**e.model_dump()) for e in answer.edges if e.source in ids and e.target in ids]
    return Diagram(width=width, height=height, nodes=nodes, edges=edges).tidy()


# For each type: what to ask, the shape of the answer, and how to turn it into the middle JSON.
PROMPTS = {
    "table": (_COPY + """
List every row of the table from top to bottom, including the header and total rows.
- Keep blank cells as empty text so that columns stay aligned. Skip rows that are entirely blank.
- Keep currency signs, percent signs and separators as written.
- Handwritten digits are easily confused (1/7, 5/r, 0/6, 8/1). Compare with the writer's other digits.
- If a character is unclear, give your best reading and a confidence below 0.8 for that cell.
""", Table, lambda answer, image: answer),
    "diagram": (_COPY + """
List every shape on the page, then every line that joins two shapes.
- A page can hold several separate drawings. Include them all: a Venn diagram next to a flowchart counts too.
- Give each shape its own id, even when several have the same label.
- person: a stick figure. cylinder: a database drum. text: a label on its own, outside any shape.
- A label that belongs to a shape (for example the name written next to a stick figure) goes in that shape's text.
- Labels are quick handwriting. When the strokes of a letter are ambiguous, choose the reading that makes a real word or
  a known technical term.
- In a Venn diagram each circle is an ellipse, with empty text when nothing is written in it.
- The lines of ruled paper, writing that shows through from the back, and data charts (bars on axes) are not part of the diagram.
- Follow each line from end to end. Hand-drawn arrowheads can be triangles, small circles or loops, and may stop
  short of the shape they point at. The end with the head is the target. Do not assume a direction from the layout.
- One line joins two shapes. If two lines leave the same shape, list both.
- Before answering, go around every shape once more and check that each line touching it is in the list, also the lines
  that cross another line.
""", _DiagramAnswer, _to_diagram),
    "math": (_COPY + """
Write each equation on the page as LaTeX, from top to bottom. One entry per equation or per line of a derivation.
- Use standard LaTeX and amsmath commands only, without $ signs or an equation environment.
- Copy the symbols that are written, even if the equation looks wrong. Do not solve or simplify it.
- The lines of ruled paper are not fraction bars or minus signs.
- Watch for pairs that look alike: \\psi and \\varphi, v and \\nu, x and \\times, 1 and l, z and 2, h and \\hbar.
- In quantum notation such as |\\psi\\rangle or \\langle a|b\\rangle, write the brackets as \\langle and \\rangle, not < and >.
""", _MathAnswer, lambda answer, image: Math(equations=[Equation(latex=clean_latex(x)) for x in answer.equations])),
}


class ReaderError(Exception):
    """A problem worth showing to the user as it is."""


class Reader(Protocol):
    def look(self, image: Image.Image) -> Look: ...
    def read(self, image: Image.Image, kind: str) -> Document: ...


class GeminiReader:
    def __init__(self, api_key: str, models: Sequence[str]):
        from google import genai
        from google.genai import types

        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)))
        self.models = models
        self.wait = float(os.environ.get("GEMINI_WAIT") or 8)  # seconds, when every model is at its limit

    def look(self, image: Image.Image) -> Look:
        answer = self._ask(_four_turns(image), LOOK_PROMPT, _LookAnswer)
        return Look(type=answer.type, turns="ABCD".index(answer.upright))

    def read(self, image: Image.Image, kind: str) -> Document:
        if kind not in PROMPTS:
            raise ReaderError(f"This looks like a {kind}, which PaperOS cannot read yet. Pick another type if that is wrong.")
        prompt, shape, convert = PROMPTS[kind]
        return Document(type=kind, **{kind: convert(self._ask(image, prompt, shape, THINKING.get(kind, 0)), image)})

    def _ask(self, image: Image.Image, prompt: str, shape: type[T], thinking: int = 0) -> T:
        import httpx2
        from google.genai import errors, types

        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=90)
        config = types.GenerateContentConfig(
            temperature=0,
            thinking_config=types.ThinkingConfig(thinking_budget=thinking) if thinking else None,
            response_mime_type="application/json",
            response_json_schema=shape.model_json_schema(),
        )
        for round_ in range(2):
            if round_:
                time.sleep(self.wait)
            problem, at_limit = "", False
            for model in self.models:
                try:
                    answer = self.client.models.generate_content(
                        model=model,
                        contents=[types.Part.from_bytes(data=buffer.getvalue(), mime_type="image/jpeg"), prompt],
                        config=config,
                    )
                    return shape.model_validate_json(answer.text or "")
                except errors.APIError as e:
                    if e.code not in (404, 429, 500, 503, 504):
                        raise ReaderError(f"Gemini refused the request: {e.message}") from e
                    at_limit = at_limit or e.code == 429
                    problem = f"Gemini is busy or over its limit ({e.code}). Try again in a minute."
                except httpx2.TransportError:
                    problem = "Gemini was too slow or the connection dropped. Try again."
                except ValueError:
                    problem = "Gemini's answer was incomplete. Try again or use a clearer photo."
                log.warning("%s failed: %s", model, problem)
            if not at_limit:
                break
        raise ReaderError(problem)


def _four_turns(image: Image.Image) -> Image.Image:
    """Models compare four copies far more reliably than they judge the rotation of one."""
    side, label = 680, 50
    sheet = Image.new("RGB", (2 * side + 20, 2 * (side + label)), "white")
    draw = ImageDraw.Draw(sheet)
    turns = (None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270)
    for i, turn in enumerate(turns):
        copy = image.copy() if turn is None else image.transpose(turn)
        copy.thumbnail((side, side))
        x, y = (i % 2) * (side + 20), (i // 2) * (side + label)
        draw.text((x + 8, y + 4), "ABCD"[i], fill="red", font=ImageFont.load_default(36))
        sheet.paste(copy, (x, y + label))
    return sheet


def get_reader() -> Reader:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise ReaderError("GEMINI_API_KEY is not set. Copy .env.example to .env and put your key in it.")
    from paperos.checks import CheckedReader

    first = os.environ.get("GEMINI_MODELS") or DEFAULT_MODELS
    second = os.environ.get("GEMINI_SECOND_MODELS") or SECOND_MODELS
    return CheckedReader(GeminiReader(key, first.split(",")), GeminiReader(key, second.split(",")))
