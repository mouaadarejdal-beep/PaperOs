"""Photo in, upright image and middle JSON out. Shared by the CLI and the web app."""
import os
from typing import Optional

from PIL import Image

from paperos.cleanup import DETAIL_SIDE, clean_image, find_tilt, load, straighten, whiteboard
from paperos.model import UNSURE_BELOW, Box, Document
from paperos.reader import ReaderError, get_reader
from paperos.scan import scan

_TURNS = [None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270]


MAX_PHOTOS = 40
NOTEBOOK = 5  # from this many photos on, a clean document is more useful than a copy of every sheet


def read_photos(sources: list, kind: Optional[str] = None) -> tuple[list[Image.Image], Document]:
    """Several photos, one document: the parts of every photo, photo after photo. A photo that cannot be read is
    reported and the others are kept."""
    if len(sources) == 1:
        image, document = read_photo(sources[0], kind)
        return [image], document
    if len(sources) > MAX_PHOTOS:
        raise ReaderError(f"PaperOS reads up to {MAX_PHOTOS} photos at once.")
    images, parts, warnings, problem = [], [], [], None
    for number, source in enumerate(sources, 1):  # one after the other: the free Gemini tier allows few requests a minute
        try:
            image, document = read_photo(source, kind)
        except ReaderError as e:
            problem = e
            warnings.append(f"Photo {number} could not be read: {e}")
            continue
        page = len(images)
        images.append(image)
        warnings += [f"Photo {number}: {w}" for w in document.warnings]
        if document.type == "mixed":
            parts += [p.model_copy(update={"page": page}) for p in document.parts]
        else:
            parts.append(document.model_copy(update={"warnings": [], "page": page, "box": place(document)}))
    if not parts:
        raise problem or ReaderError("None of the photos could be read.")
    return images, Document(type="mixed", parts=parts, warnings=warnings, sheets=[i.size for i in images],
                            arrange="clean" if len(images) >= NOTEBOOK else "paper")


def place(document: Document) -> Optional[Box]:
    """Where a photo's only part is. Diagrams know the places of their shapes; for the rest it is not measured."""
    d = document.diagram
    if not d or not d.nodes:
        return None
    left, top = max(0, min(n.x for n in d.nodes) / d.width), max(0, min(n.y for n in d.nodes) / d.height)
    right, bottom = min(1, max(n.x + n.w for n in d.nodes) / d.width), min(1, max(n.y + n.h for n in d.nodes) / d.height)
    return Box(x=left, y=top, w=right - left, h=bottom - top) if right > left and bottom > top else None


def upright(image: Image.Image, turns: int) -> Image.Image:
    """Turn the image counter-clockwise by a number of quarter turns."""
    return image.transpose(_TURNS[turns % 4]) if turns % 4 else image


def _confused(document: Document) -> bool:
    """Do the two reads, or the reader and the ink, disagree on a large part of the diagram?"""
    items = [*document.diagram.nodes, *document.diagram.edges]
    return sum(i.confidence < UNSURE_BELOW for i in items) >= max(3, 0.3 * len(items))


def read_photo(source, kind: Optional[str] = None) -> tuple[Image.Image, Document]:
    reader = get_reader()
    photo = load(source)
    # The first look sees the whole photo: around a whiteboard there is a frame and a wall, around paper a desk.
    # Cutting out the sheet never turns it, so the turns found here still apply.
    look = reader.look(clean_image(photo))
    source = photo if os.environ.get("PAPEROS_SCAN") == "0" else scan(photo)  # the sheet alone, seen from above, flattened when UVDoc is installed
    image = clean_image(source)
    image = upright(image, look.turns)
    if look.whiteboard:
        image = whiteboard(image)
    tilt = find_tilt(image)
    image = straighten(image, tilt)
    chosen, kind = kind, kind or look.type

    def read_mixed() -> Document:
        detail = straighten(upright(clean_image(source, DETAIL_SIDE), look.turns), tilt)  # the same view, sharper
        if look.whiteboard:
            detail = whiteboard(detail)
        return reader.read(image, "mixed", detail)

    document = read_mixed() if kind == "mixed" else reader.read(image, kind)
    if document.diagram and not chosen and _confused(document) and reader.drawings(image) > 1:
        apart = read_mixed()  # separate drawings that were read as one: read each of them from close by
        if sum(p.diagram is not None for p in apart.parts) > 1:
            document, kind = apart, "mixed"
    document.parts = [p for p in document.parts if not p.is_empty()]
    if len(document.parts) == 1 and document.parts[0].show == "reading" and not document.parts[0].note:  # not mixed after all
        document = document.parts[0].model_copy(update={"warnings": document.warnings, "box": None, "color": None})
    if document.type == "mixed":
        document.sheets = [image.size]
    if document.is_empty():
        raise ReaderError(f"No {"content" if document.type == "mixed" else document.type} found in this image. Try a closer, sharper photo or pick another type.")
    return image, document
