"""Web app. It stores nothing: the browser holds the document and sends it back to export it."""
import base64
import io
import json
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pi_heif import register_heif_opener
from PIL import Image
from pydantic import BaseModel, Field

from paperos.exporters import FORMATS, PREVIEWS, ExportError
from paperos.exporters.diagram import DrawioError, from_drawio
from paperos.exporters.errors import PrintPage
from paperos.model import Code, Document, Kind
from paperos.pipeline import MAX_PHOTOS, read_photo, read_photos
from paperos.reader import ReaderError
from paperos.syntax import find_problem

register_heif_opener()  # iPhone photos
MAX_BYTES = 25 * 1024 * 1024
app = FastAPI(title="PaperOS")


def _open(file: UploadFile, number: Optional[int] = None) -> Image.Image:
    which = f"Photo {number}" if number else "This image"
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"{which} is larger than 25 MB.")
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        return image
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        what = f"{which} is not" if number else "This file is not"
        raise HTTPException(400, f"{what} an image PaperOS can open. Use JPG, PNG, WebP or HEIC.")


def _stream(data: bytes, media_type: str, headers: Optional[dict] = None) -> StreamingResponse:
    """In pieces: Vercel refuses answers over 4.5 MB unless they are streamed, and photos easily get there."""
    step = 256 * 1024
    return StreamingResponse((data[i:i + step] for i in range(0, len(data), step)), media_type=media_type, headers=headers)


def _answer(photos: list[Image.Image], document: Document) -> StreamingResponse:
    def url(photo: Image.Image) -> str:
        buffer = io.BytesIO()
        photo.save(buffer, "JPEG", quality=88)
        return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()

    images = [url(p) for p in photos]
    answer = {
        "image": images[0],
        "images": images,
        "document": document,
        "formats": _formats(document.type),
        "part_formats": {p.type: _formats(p.type) for p in document.parts},
    }
    return _stream(json.dumps(jsonable_encoder(answer)).encode(), "application/json")


@app.post("/api/read")
def read(file: UploadFile = File(...), kind: Optional[Kind] = Form(None)):
    image = _open(file)
    try:
        photo, document = read_photo(image, kind)
    except ReaderError as e:
        raise HTTPException(502, str(e))
    return _answer([photo], document)


@app.post("/api/read-many")
def read_many(files: list[UploadFile] = File(...), kind: Optional[Kind] = Form(None)):
    """Several photos, read one after the other, make one document."""
    if len(files) > MAX_PHOTOS:
        raise HTTPException(413, f"PaperOS reads up to {MAX_PHOTOS} photos at once.")
    images = [_open(f, i) for i, f in enumerate(files, 1)]
    try:
        photos, document = read_photos(images, kind)
    except ReaderError as e:
        raise HTTPException(502, str(e))
    return _answer(photos, document)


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


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
