"""Web app. It stores nothing: the browser holds the document and sends it back to export it."""
import base64
import io
import json
import tempfile
from pathlib import Path
from typing import Optional, get_args

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from paperos import access, corrections
from paperos.exporters import FORMATS, PREVIEWS, ExportError
from paperos.exporters.diagram import DrawioError, from_drawio
from paperos.exporters.errors import PrintPage
from paperos.model import Code, Document, Kind
from paperos.pipeline import place, read_photo
from paperos.reader import ReaderError
from paperos.syntax import find_problem

MAX_BYTES = 25 * 1024 * 1024
app = FastAPI(title="PaperOS")
app.middleware("http")(access.guard)
app.include_router(access.router)


def _open(file: UploadFile) -> Image.Image:
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "This image is larger than 25 MB.")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        return image
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(400, "This file is not an image PaperOS can open. Use JPG, PNG, WebP or HEIC.")


def _stream(data: bytes, media_type: str, headers: Optional[dict] = None) -> StreamingResponse:
    """In pieces: Vercel refuses answers over 4.5 MB unless they are streamed, and photos easily get there."""
    step = 256 * 1024
    return StreamingResponse((data[i:i + step] for i in range(0, len(data), step)), media_type=media_type, headers=headers)


@app.post("/api/read")
def read(file: UploadFile = File(...), kind: Optional[Kind] = Form(None)):
    """One photo. The browser asks for several photos one after the other and joins the answers (static/notebook.js)."""
    image = _open(file)
    try:
        photo, document = read_photo(image, kind)
    except ReaderError as e:
        raise HTTPException(502, str(e))
    buffer = io.BytesIO()
    photo.save(buffer, "JPEG", quality=88)
    answer = {
        "image": "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode(),
        "size": photo.size,
        "document": document,
        "box": place(document),
        "formats": {k: _formats(k) for k in get_args(Kind)},
    }
    return _stream(json.dumps(jsonable_encoder(answer)).encode(), "application/json")


def _formats(kind: str) -> list[dict]:
    return [{"id": k, "label": f.label} for k, f in FORMATS.get(kind, {}).items()]


@app.post("/api/export/{format_id}")
def export(format_id: str, document: Document):
    fmt = FORMATS.get(document.type, {}).get(format_id)
    if not fmt or document.is_empty():
        raise HTTPException(404, f"A {document.type} cannot be exported as {format_id}.")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"{document.type}.{format_id}"
        try:
            path = fmt.write(document, path) or path
        except PrintPage as e:
            return HTMLResponse(e.html)
        except ExportError as e:
            raise HTTPException(422, str(e))
        data = path.read_bytes()
    return _stream(data, "application/octet-stream",
                   headers={"Content-Disposition": f'attachment; filename="{path.name}"'})


@app.post("/api/check-code")
def check_code(code: Code):
    """The first line that cannot be right, for the editor. The code is parsed, never run."""
    if len(code.source) > 200_000:
        return {"line": None, "message": ""}
    problem = find_problem(code)
    return {"line": problem.line, "message": problem.message} if problem else {"line": None, "message": ""}


@app.get("/api/corrections")
def corrections_possible():
    return {"possible": corrections.possible()}


@app.post("/api/corrections")
def keep_correction(file: UploadFile = File(...), read: str = Form(max_length=5_000_000), expected: str = Form(max_length=5_000_000)):
    """The person said yes to keeping this photo and their corrected page as a test."""
    if not corrections.possible():
        raise HTTPException(409, "PaperOS cannot keep pages here.")
    try:
        pages = [Document.model_validate_json(text) for text in (read, expected)]
    except ValidationError:
        raise HTTPException(422, "This page is damaged. Read it again.")
    corrections.keep(_open(file), *pages)
    return {"kept": True}


class Drawio(BaseModel):
    xml: str = Field(max_length=5_000_000)


@app.post("/api/from-drawio")
def read_drawio(file: Drawio):
    """A diagram that was edited in draw.io, back in the middle JSON."""
    try:
        diagram, lost = from_drawio(file.xml)
    except DrawioError as e:
        raise HTTPException(422, str(e))
    return {"diagram": diagram, "lost": lost}


@app.post("/api/preview")
def preview(document: Document):
    if document.type not in PREVIEWS or document.is_empty():
        raise HTTPException(404, "Nothing to show yet.")
    try:
        shown = PREVIEWS[document.type](document)
    except ExportError as e:
        raise HTTPException(422, str(e))
    return Response(shown, media_type="text/html" if document.type == "mixed" else "application/xml",
                    headers={"Content-Security-Policy": "sandbox"} if document.type == "mixed" else None)


class Current(StaticFiles):
    """The browser asks whether a file changed before it uses its own copy: old page code must never meet a new server."""

    def file_response(self, *args, **kwargs):
        answer = super().file_response(*args, **kwargs)
        answer.headers["Cache-Control"] = "no-cache"
        return answer


app.mount("/", Current(directory=Path(__file__).parent / "static", html=True))
