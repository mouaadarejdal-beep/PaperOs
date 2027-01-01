"""AI readers: image in, middle JSON out. Nothing outside this file knows about Gemini."""
import hashlib
import io
import logging
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Literal, Optional, Protocol, Sequence, TypeVar

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

from pydantic import BaseModel, ConfigDict, Field

from paperos.direction import table_is_rtl
from paperos.latex import clean_latex
from paperos.model import (Block, Box, Chart, Code, CodeLine, Diagram, Document, Edge, Equation, Kind, Language, Look, Math, Node,
                           Point, Series, Table, Text)

# Each photo is read by two different models, so that both rarely make the same mistake.
# When a model is busy, the other good one takes over, then both are tried again after a short wait.
DEFAULT_MODELS = "gemini-2.5-flash,gemini-3.5-flash-lite"
SECOND_MODELS = "gemini-3.5-flash-lite,gemini-2.5-flash"
# Clearly worse at drawings, so only used when the others stay busy.
LAST_RESORT = "gemini-3.1-flash-lite"
TIMEOUT_MS = 25_000
MIXED_TIMEOUT_MS = 45_000  # a whole page is a longer answer
# Tokens a model may spend on reasoning first. Following arrows needs it; so does measuring bars. The rest is read well without.
THINKING = {"diagram": 4096, "chart": 4096, "mixed": 4096}

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

LOOK_PROMPT = """The same page of paper is shown four times, turned differently, labelled A, B, C, D in red.
Answer in JSON.

upright: the copy in which a person can read the writing normally, its lines horizontal and its letters not upside down.
Latin letters run from left to right, Arabic letters from right to left.

type:
- diagram: boxes or circles joined by arrows or lines, flowcharts, graphs of nodes, architecture sketches, Venn diagrams
- math: equations or formulas
- chart: bars or lines plotted on axes, showing data
- table: rows and columns of cells
- text: sentences, notes or lists
- code: a computer program or pseudo-code, with indented lines, brackets or keywords such as def, for, if, return
- mixed: at least two of the types above, each a real part of the page. For example notes with equations on their own lines,
  a paragraph followed by a table, an explanation followed by a program, or a flowchart next to a bar chart.

A title, a caption, names next to shapes, a printed page header or a few stray words do not make a page mixed.

has_bars_on_axes: whether bars or a curve plotted on axes are drawn anywhere on the page, even small or without numbers.

has_sentences_beside_code: whether the page has a program and also full sentences explaining it, outside the program
(a title or comments inside the code do not count).

whiteboard: whether the writing is marker on a whiteboard rather than ink on paper or a screen. Signs of a whiteboard:
a large glossy white surface, often in a metal frame on a wall, with bright reflections, coloured markers, thick strokes,
no ruled lines, and faint marks of erased writing.
"""


def _ask_for_all(schema: dict) -> None:
    schema["required"] = list(schema["properties"])


class _LookAnswer(BaseModel):
    """Models skip an answer they may leave out, which would count as "no", so all are asked for. One that is missing anyway
    does not spoil the read."""
    model_config = ConfigDict(json_schema_extra=_ask_for_all)
    upright: Literal["A", "B", "C", "D"]
    type: Kind
    has_bars_on_axes: bool  # after the type: asked first, it makes models call everything mixed
    has_sentences_beside_code: bool = False
    whiteboard: bool = False


_COPY = """You transcribe a photo of paper into JSON. Copy what is there; never correct, complete or compute.
The writing can be in any language, often French, Arabic or English, also mixed in one sentence. Keep every word in its own
language and script: never translate it or spell it in other letters. Keep accents as written (\u00e9 \u00e8 \u00ea \u00e0 \u00e7 \u00f9). Arabic is
read from right to left: give its letters in reading order, mind the dots (\u0628 \u062a \u062b \u0646 \u064a), and add vowel signs only where drawn.
"""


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


class _Line(BaseModel):
    name: str = Field(description="Name in the legend, or empty")
    values: list[Optional[float]] = Field(description="One value per category, read against the axis; null if absent")


class _ChartAnswer(BaseModel):
    kind: Literal["bar", "line"]
    title: str
    x_label: str
    y_label: str
    categories: list[str] = Field(description="Labels along the horizontal axis, from left to right")
    series: list[_Line]


class _CodeAnswer(BaseModel):
    language: Language = Field(description="Judged from the syntax; other for pseudo-code or when unsure")
    lines: list[str] = Field(description="Every line from top to bottom, with its indentation as spaces, blank lines included")


def _to_code(answer: _CodeAnswer, image: Image.Image) -> Code:
    lines = [line.expandtabs(4).rstrip() for line in answer.lines]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    return Code(language=answer.language, lines=[CodeLine(text=line) for line in _single_spaced(lines)])


def _single_spaced(lines: list[str]) -> list[str]:
    """Code written on every other line of the paper is read with a blank line after each line: take those out.
    A wider gap was a real blank line."""
    written = [i for i, line in enumerate(lines) if line]
    if len(written) < 3 or any(b - a == 1 for a, b in zip(written, written[1:])):
        return lines
    out = []
    for a, b in zip(written, written[1:]):
        out.append(lines[a])
        if b - a > 2:
            out.append("")
    return out + [lines[written[-1]]]


class _Piece(BaseModel):
    kind: Literal["heading", "paragraph", "bullet", "number"]
    text: str


class _TextAnswer(BaseModel):
    blocks: list[_Piece]


def _to_chart(answer: _ChartAnswer, image: Image.Image) -> Chart:
    size = len(answer.categories)
    series = [Series(name=s.name, points=[Point(value=v) for v in (s.values + [None] * size)[:size]]) for s in answer.series]
    return Chart(**answer.model_dump(exclude={"series"}), series=series)


def _to_table(answer: Table) -> Table:
    """The first column of an Arabic table is the one on the right. Models that are asked to start there do so only now and then."""
    table = answer.without_blank_rows()
    return Table(rows=[row[::-1] for row in table.rows]) if table_is_rtl(table) else table


def _to_text(answer: _TextAnswer, image: Image.Image) -> Text:
    return Text(blocks=[Block(kind=b.kind, text=b.text.strip()) for b in answer.blocks if b.text.strip()])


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
- List the cells of every row from left to right as you see them on the photo, also when the table is in Arabic.
- Many French writers cross their 7 and give the 1 a long upstroke. A comma can be a decimal mark: 3,5 stays 3,5.
- Handwritten digits are easily confused (1/7, 5/r, 0/6, 8/1). Compare with the writer's other digits.
- If a character is unclear, give your best reading and a confidence below 0.8 for that cell.
""", Table, lambda answer, image: _to_table(answer)),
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
    "chart": (_COPY + """
Read the data of this bar or line chart.
- First find the numbers on the vertical axis and where each one sits. Then, for every bar or point, compare the height of
  its top with the two nearest numbers of the axis and interpolate. The page may be tilted: follow the axis, not the image edge.
- A value written next to a bar or point wins over the estimate.
- Copy title and axis labels as written, or leave them empty. The x axis label is the name of the axis, not a category.
- A straight trend line drawn over bars is not data: leave it out. Use kind "bar" whenever there are bars.
""", _ChartAnswer, _to_chart),
    "text": (_COPY + """
Transcribe all the writing on the page in reading order, word for word, in its own language. Keep spelling mistakes.
- heading: a title, usually larger or underlined. bullet: an item after a dash, dot or star. number: an item after a number.
  paragraph: everything else.
- Leave out the bullet sign or the number itself. Put lines that continue the same sentence in one paragraph.
- Skip words that are crossed out, and writing that shows through from the back of the page.
""", _TextAnswer, _to_text),
    "code": (_COPY + """
Transcribe the program on the page line by line, character for character.
- Never fix anything. Code on paper is often written by students and has mistakes: a missing : after def, if or for,
  a missing bracket or semicolon, a misspelled name, wrong logic. Copy each mistake exactly: the writer must see their
  own code. Before writing a line, look at its last character on the photo and write that one, not the one expected.
- Keep the indentation: count how far each line starts to the right of the leftmost line, and use 4 spaces per level.
  Lines inside a block written by hand are often indented a little unevenly: use the level the writer clearly meant.
- Keep blank lines between blocks. A blank line is an empty row left on purpose, wider than the usual gap between lines:
  code written on every other line of ruled paper has no blank lines.
- Leave out line numbers written in the margin and words that are crossed out.
- Copy quotes, brackets and operators as written: == is not =, and ( is not {.
- Similar characters: 0 and O, 1 and l and I, 5 and S, : and ;. Choose the one that makes sense in this language.
""", _CodeAnswer, _to_code),
}


class _Found(BaseModel):
    type: Literal["text", "math", "diagram", "chart", "table", "code", "image"]
    label: str = Field(description="What it is, in a few words")
    box_2d: list[int]


class _FoundAnswer(BaseModel):
    regions: list[_Found]


# Asked on its own: boxes drawn while transcribing are often wrong, and a wrong box cuts out the wrong photo.
FIND_PROMPT = """Detect every separate region on this page of notes, in reading order. Answer in JSON.
box_2d is [ymin, xmin, ymax, xmax], 0 to 1000, tight but complete: labels that belong to a drawing are inside its box.
type:
- text: a title, sentences or a list
- math: equations on their own line, also when a frame is drawn around them
- diagram: shapes joined by lines or arrows, or a Venn diagram
- chart: bars or lines on axes
- table: rows and columns of cells
- code: a computer program or pseudo-code
- image: any other drawing, such as a circuit, a physics or geometry sketch or a doodle
Separate drawings are separate regions. Ignore what is printed on the notebook: ruled lines, logos, date and memo lines.
"""


class _Part(BaseModel):
    """Only the field named by `type` is filled, none for an image."""
    region: Optional[int] = Field(None, description="Number of the region in the list above, null if it is in none of them")
    type: Literal["text", "math", "diagram", "chart", "table", "code", "image"]
    box_2d: list[int] = Field(description="[ymin, xmin, ymax, xmax] around the whole region, 0 to 1000")
    color: Optional[str] = Field(None, description="Colour of the ink in one word, such as blue or red")
    text: Optional[_TextAnswer] = None
    math: Optional[_MathAnswer] = None
    diagram: Optional[_DiagramAnswer] = None
    chart: Optional[_ChartAnswer] = None
    table: Optional[Table] = None
    code: Optional[_CodeAnswer] = None


class _MixedAnswer(BaseModel):
    parts: list[_Part]


def _to_parts(answer: _MixedAnswer, image: Image.Image, found: Sequence[Document] = ()) -> list[Document]:
    """Regions without content stay in the list: their photo is kept instead."""
    parts: list[Document] = []
    for p in answer.parts:
        content = getattr(p, p.type, None)
        listed = p.region is not None and 1 <= p.region <= len(found)
        part = Document(type=p.type, box=found[p.region - 1].box if listed else _to_box(p.box_2d), color=p.color,
                        **({p.type: PROMPTS[p.type][2](content, image)} if content else {}))
        last = parts[-1] if parts else None
        if last and _continues(last, part):
            if part.text:
                last.text.blocks += part.text.blocks
            else:
                last.math.equations += part.math.equations
            if last.box:
                a, b = last.box, part.box
                x, y = min(a.x, b.x), min(a.y, b.y)
                last.box = Box(x=x, y=y, w=max(a.x + a.w, b.x + b.w) - x, h=max(a.y + a.h, b.y + b.h) - y)
        else:
            parts.append(part)
    return parts


def _to_box(numbers: list[int]) -> Optional[Box]:
    if len(numbers) != 4:
        return None
    top, left, bottom, right = (min(1000, max(0, n)) / 1000 for n in numbers)
    (top, bottom), (left, right) = sorted((top, bottom)), sorted((left, right))
    return Box(x=left, y=top, w=right - left, h=bottom - top) if right > left and bottom > top else None


def _continues(a: Document, b: Document) -> bool:
    """Is `b` more writing of the same type, right below `a`?"""
    if a.type != b.type or a.type not in ("text", "math") or a.is_empty() or b.is_empty():
        return False
    if not (a.box and b.box):
        return not (a.box or b.box)
    if a.box == b.box:
        return True
    shared = min(a.box.x + a.box.w, b.box.x + b.box.w) - max(a.box.x, b.box.x)
    gap = b.box.y - (a.box.y + a.box.h)
    return shared >= 0.5 * min(a.box.w, b.box.w) and -0.5 * b.box.h <= gap <= 0.08


_NO_SCALE = '- A chart without numbers on its axis: measure the heights from 0 to 100 and write "no scale on paper" as y_label.'
_ZOOM = f"""
This photo is one region cut out of a larger page. Ignore anything that is cut off at its edges.
{_NO_SCALE}
"""
_RULES = "\n".join(f"## {kind}\n{PROMPTS[kind][0].removeprefix(_COPY).strip()}\n"
                   for kind in ("text", "math", "diagram", "chart", "table", "code"))
PROMPTS["mixed"] = (_COPY + f"""
This page mixes several kinds of content. Split it into regions, the parts, in reading order, and transcribe every one.
Give each part its type and fill only the field with the same name. box_2d goes around everything that belongs to the part,
with its labels, and the boxes of two parts overlap as little as possible.
- Everything written or drawn on the page belongs to exactly one part. Do not skip a part because it is small or rough.
- Start a new part each time the kind of content changes: text, then an equation, then text again makes three parts.
- math: equations on their own line, also when a frame is drawn around them. A short formula inside a sentence stays in the text.
- A frame, an underline or a bracket around writing is decoration, not a diagram. A label next to a frame is text.
- diagram: only shapes joined by lines or arrows, and Venn diagrams. Bars or lines on axes are a chart, never a diagram.
- code: a program or pseudo-code. It is one part from its first line to its last, blank lines included, never text.
- image: any other drawing, such as a circuit, a physics or geometry sketch, a map or a doodle. Give its box and nothing else.
- Separate drawings are separate parts, also when they are next to each other.
{_NO_SCALE}
- Leave out what is printed on the notebook itself: date, memo number, logos.

How to transcribe each type:
{_RULES}""", _MixedAnswer, _to_parts)


class ReaderError(Exception):
    """A problem worth showing to the user as it is."""


class Reader(Protocol):
    def look(self, image: Image.Image) -> Look: ...
    def read(self, image: Image.Image, kind: str) -> Document: ...


class AnswerCache:
    """Remembers the latest answers in memory, under a hash of the image and the question. Photos are not kept."""

    def __init__(self, size: int = 100):
        self.size, self.answers, self.lock = size, OrderedDict(), threading.Lock()

    def get(self, key: str) -> Optional[tuple]:
        with self.lock:
            if key in self.answers:
                self.answers.move_to_end(key)
            return self.answers.get(key)

    def put(self, key: str, answer: tuple) -> None:
        with self.lock:
            self.answers[key] = answer
            while len(self.answers) > self.size:
                self.answers.popitem(last=False)


_CACHE = AnswerCache()


def _asked_delay(error) -> float:
    """Seconds Gemini asks to wait, or 0."""
    body = error.details if isinstance(error.details, dict) else {}
    for detail in body.get("error", body).get("details") or []:
        if str(detail.get("retryDelay", "")).endswith("s"):
            try:
                return float(detail["retryDelay"][:-1])
            except ValueError:
                pass
    return 0.0


class GeminiReader:
    def __init__(self, api_key: str, models: Sequence[str], cache: Optional[AnswerCache] = None):
        from google import genai
        from google.genai import types

        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)))
        self.models, self.cache = models, cache
        self.wait = float(os.environ.get("GEMINI_WAIT") or 8)  # seconds, when every model is busy
        self.used = None  # the model behind the last answer

    @property
    def rank(self) -> int:
        """0 for the best model, higher for weaker ones."""
        order = [*DEFAULT_MODELS.split(","), LAST_RESORT]
        return order.index(self.used) if self.used in order else 0

    def look(self, image: Image.Image) -> Look:
        answer = self._ask(_four_turns(image), LOOK_PROMPT, _LookAnswer)
        # A page with a chart and a diagram is sometimes called a diagram, which would lose the chart.
        mixed = answer.type == "diagram" and answer.has_bars_on_axes
        # Notes that explain a program are sometimes called code, which would turn the sentences into code.
        mixed = mixed or (answer.type == "code" and answer.has_sentences_beside_code)
        return Look(type="mixed" if mixed else answer.type, turns="ABCD".index(answer.upright), whiteboard=answer.whiteboard)

    def find(self, image: Image.Image) -> list[Document]:
        """The regions of a mixed page, without their content."""
        answer = self._ask(image, FIND_PROMPT, _FoundAnswer)
        return [Document(type=f.type, box=box) for f in answer.regions if (box := _to_box(f.box_2d))]

    def zoom(self, image: Image.Image, kind: str) -> Document:
        """Read one region of a mixed page, cut out of the photo."""
        prompt, shape, convert = PROMPTS[kind]
        answer = self._ask(image, prompt + _ZOOM, shape, THINKING.get(kind, 0), rounds=3)
        return Document(type=kind, **{kind: convert(answer, image)})

    def read(self, image: Image.Image, kind: str, found: Sequence[Document] = ()) -> Document:
        """`found` are the regions of a mixed page."""
        if kind not in PROMPTS:
            raise ReaderError(f"This looks like a {kind}, which PaperOS cannot read yet. Pick another type if that is wrong.")
        prompt, shape, convert = PROMPTS[kind]
        if found:
            where = "\n".join(f"{i}. {f.type} [{f.box.y * 1000:.0f}, {f.box.x * 1000:.0f}, {(f.box.y + f.box.h) * 1000:.0f}, "
                              f"{(f.box.x + f.box.w) * 1000:.0f}]" for i, f in enumerate(found, 1))
            prompt += f"""
These regions were found on the page, as number, type and box_2d:
{where}
Make a part for every one of them, in this order, with its number in `region`. Correct the type if it is wrong.
If anything written or drawn on the page is in none of them, add a part for it with region null.
"""
        answer = self._ask(image, prompt, shape, THINKING.get(kind, 0), MIXED_TIMEOUT_MS if kind == "mixed" else TIMEOUT_MS,
                           rounds=3 if kind == "mixed" else 2)
        if kind == "mixed":
            return Document(type=kind, parts=_to_parts(answer, image, found))
        return Document(type=kind, **{kind: convert(answer, image)})

    def _ask(self, image: Image.Image, prompt: str, shape: type[T], thinking: int = 0,
             timeout: int = TIMEOUT_MS, rounds: int = 2) -> T:
        import httpx2
        from google.genai import errors, types

        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=90)
        # The models are part of the key: the two reads must stay independent.
        key = hashlib.sha256(buffer.getvalue() + "\0".join([prompt, *self.models]).encode()).hexdigest()
        known = self.cache.get(key) if self.cache else None
        if known:
            text, self.used = known
            return shape.model_validate_json(text)
        config = types.GenerateContentConfig(
            temperature=0,
            http_options=types.HttpOptions(timeout=timeout),
            thinking_config=types.ThinkingConfig(thinking_budget=thinking) if thinking else None,
            response_mime_type="application/json",
            response_json_schema=shape.model_json_schema(),
        )
        asked = 0.0
        for round_ in range(rounds):
            if round_:  # longer each time, or as long as Gemini asks
                time.sleep(max(self.wait * 2 ** (round_ - 1), min(asked, 30)))
            problem, busy = "", False
            for model in (*self.models, *([LAST_RESORT] if round_ else [])):
                try:
                    answer = self.client.models.generate_content(
                        model=model,
                        contents=[types.Part.from_bytes(data=buffer.getvalue(), mime_type="image/jpeg"), prompt],
                        config=config,
                    )
                    result = shape.model_validate_json(answer.text or "")
                    self.used = model
                    if self.cache and model != LAST_RESORT:  # a weak answer deserves another chance later
                        self.cache.put(key, (answer.text, model))
                    return result
                except errors.APIError as e:
                    if e.code not in (404, 429, 500, 503, 504):
                        raise ReaderError(f"Gemini refused the request: {e.message}") from e
                    busy = busy or e.code in (429, 503)
                    asked = _asked_delay(e)
                    problem = f"Gemini is busy or over its limit ({e.code}). Try again in a minute."
                except httpx2.TransportError:
                    problem = "Gemini was too slow or the connection dropped. Try again."
                except ValueError:
                    problem = "Gemini's answer was incomplete. Try again or use a clearer photo."
                log.warning("%s failed: %s", model, problem)
            if not busy:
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
    cache = None if os.environ.get("PAPEROS_CACHE") == "0" else _CACHE
    return CheckedReader(GeminiReader(key, first.split(","), cache), GeminiReader(key, second.split(","), cache))
