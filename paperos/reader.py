"""AI readers: image in, middle JSON out. Nothing outside this file knows about Gemini."""
import io
import logging
import os
from pathlib import Path
from typing import Optional, Protocol, Sequence

from dotenv import load_dotenv
from PIL import Image

from paperos.model import Answer, Document

# Tried in order: when a model is overloaded or slow, the next one takes over.
DEFAULT_MODELS = "gemini-2.5-flash,gemini-3.5-flash-lite"
# A different model for the second read, so that both rarely make the same mistake.
SECOND_MODELS = "gemini-3.1-flash-lite,gemini-3.5-flash-lite"
TIMEOUT_MS = 25_000

log = logging.getLogger(__name__)

PROMPT = """You transcribe a photo of paper into JSON. Copy what is there; never correct, complete or compute.

Table: list every row from top to bottom, including the header and total rows.
- Keep blank cells as empty text so that columns stay aligned. Skip rows that are entirely blank.
- Keep currency signs, percent signs and separators as written.
- Handwritten digits are easily confused (1/7, 5/r, 0/6, 8/1). Compare with the writer's other digits.
- If a character is unclear, give your best reading and a confidence below 0.8 for that cell.
"""


class ReaderError(Exception):
    """A problem worth showing to the user as it is."""


class Reader(Protocol):
    def read(self, image: Image.Image, kind: Optional[str] = None) -> Document: ...


class GeminiReader:
    def __init__(self, api_key: str, models: Sequence[str]):
        from google import genai
        from google.genai import types

        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)))
        self.models = models

    def read(self, image: Image.Image, kind: Optional[str] = None) -> Document:
        import httpx2
        from google.genai import errors, types

        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=90)
        prompt = PROMPT + (f"\nThe user says this image is of type: {kind}." if kind else "")
        config = types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_json_schema=Answer.model_json_schema(),
        )
        problem = ""
        for model in self.models:
            try:
                answer = self.client.models.generate_content(
                    model=model,
                    contents=[types.Part.from_bytes(data=buffer.getvalue(), mime_type="image/jpeg"), prompt],
                    config=config,
                )
                return Document.model_validate_json(answer.text or "")
            except errors.APIError as e:
                if e.code not in (404, 429, 500, 503, 504):
                    raise ReaderError(f"Gemini refused the request: {e.message}") from e
                problem = f"Gemini is busy or over its limit ({e.code}). Try again in a minute."
            except httpx2.TransportError:
                problem = "Gemini was too slow or the connection dropped. Try again."
            except ValueError:
                problem = "Gemini's answer was incomplete. Try again or use a clearer photo."
            log.warning("%s failed: %s", model, problem)
        raise ReaderError(problem)


def get_reader() -> Reader:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise ReaderError("GEMINI_API_KEY is not set. Copy .env.example to .env and put your key in it.")
    from paperos.checks import CheckedReader

    first = os.environ.get("GEMINI_MODELS") or DEFAULT_MODELS
    second = os.environ.get("GEMINI_SECOND_MODELS") or SECOND_MODELS
    return CheckedReader(GeminiReader(key, first.split(",")), GeminiReader(key, second.split(",")))
