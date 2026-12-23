"""Web app. It stores nothing: the browser holds the document and sends it back to export it."""
import base64
import io
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from PIL import Image

from paperos.exporters import FORMATS, PREVIEWS, ExportError
from paperos.model import Code, Document, Kind
from paperos.pipeline import read_photo
from paperos.reader import ReaderError
from paperos.syntax import find_problem

MAX_BYTES = 25 * 1024 * 1024
app = FastAPI(title="PaperOS")


@app.post("/api/read")
def read(file: UploadFile = File(...), kind: Optional[Kind] = Form(None)):
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "This image is larger than 25 MB.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(400, "This file is not an image PaperOS can open. Use JPG, PNG or WebP.")
    try:
        photo, document = read_photo(image, kind)
    except ReaderError as e:
        raise HTTPException(502, str(e))
    buffer = io.BytesIO()
    photo.save(buffer, "JPEG", quality=88)
    return {
        "image": "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode(),
        "document": document,
        "formats": _formats(document.type),
        "part_formats": {p.type: _formats(p.type) for p in document.parts},
    }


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
        except ExportError as e:
            raise HTTPException(422, str(e))
        data = path.read_bytes()
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{path.name}"'})


@app.post("/api/check-code")
def check_code(code: Code):
    """The first line that cannot be right, for the editor. The code is parsed, never run."""
    if len(code.source) > 200_000:
        return {"line": None, "message": ""}
    problem = find_problem(code)
    return {"line": problem.line, "message": problem.message} if problem else {"line": None, "message": ""}


@app.post("/api/preview")
def preview(document: Document):
    if document.type not in PREVIEWS or document.is_empty():
        raise HTTPException(404, "Nothing to show yet.")
    return Response(PREVIEWS[document.type](document), media_type="application/xml")


app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True))
