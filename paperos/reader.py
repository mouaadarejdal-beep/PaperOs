"""AI readers: image in, middle JSON out. Nothing outside this file knows about Gemini."""
import io
import logging
import os
import time
from pathlib import Path
from typing import Literal, Protocol, Sequence, TypeVar

from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

from pydantic import BaseModel

from paperos.model import Document, Kind, Look, Table

# Tried in order: when a model is overloaded or slow, the next one takes over.
DEFAULT_MODELS = "gemini-2.5-flash,gemini-3.5-flash-lite"
# A different model for the second read, so that both rarely make the same mistake.
SECOND_MODELS = "gemini-3.1-flash-lite,gemini-3.5-flash-lite"
TIMEOUT_MS = 25_000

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

# For each type: what to ask, and the shape of the answer.
PROMPTS = {
    "table": (_COPY + """
List every row of the table from top to bottom, including the header and total rows.
- Keep blank cells as empty text so that columns stay aligned. Skip rows that are entirely blank.
- Keep currency signs, percent signs and separators as written.
- Handwritten digits are easily confused (1/7, 5/r, 0/6, 8/1). Compare with the writer's other digits.
- If a character is unclear, give your best reading and a confidence below 0.8 for that cell.
""", Table),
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
        return Document(type=kind, **{kind: self._ask(image, *PROMPTS[kind])})

    def _ask(self, image: Image.Image, prompt: str, shape: type[T]) -> T:
        import httpx2
        from google.genai import errors, types

        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=90)
        config = types.GenerateContentConfig(
            temperature=0,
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
