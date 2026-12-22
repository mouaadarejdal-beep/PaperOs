"""Photo in, upright image and middle JSON out. Shared by the CLI and the web app."""
from typing import Optional

from PIL import Image

from paperos.cleanup import DETAIL_SIDE, clean_image, find_tilt, straighten
from paperos.model import Document
from paperos.reader import ReaderError, get_reader

_TURNS = [None, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270]


def upright(image: Image.Image, turns: int) -> Image.Image:
    """Turn the image counter-clockwise by a number of quarter turns."""
    return image.transpose(_TURNS[turns % 4]) if turns % 4 else image


def read_photo(source, kind: Optional[str] = None) -> tuple[Image.Image, Document]:
    reader = get_reader()
    image = clean_image(source)
    look = reader.look(image)
    image = upright(image, look.turns)
    tilt = find_tilt(image)
    image = straighten(image, tilt)
    kind = kind or look.type
    if kind == "mixed":
        detail = straighten(upright(clean_image(source, DETAIL_SIDE), look.turns), tilt)  # the same view, sharper
        document = reader.read(image, kind, detail)
    else:
        document = reader.read(image, kind)
    document.parts = [p for p in document.parts if not p.is_empty()]
    if len(document.parts) == 1 and document.parts[0].show == "reading":  # not mixed after all
        document = document.parts[0].model_copy(update={"warnings": document.warnings, "box": None, "color": None})
    if document.is_empty():
        raise ReaderError(f"No {"content" if document.type == "mixed" else document.type} found in this image. Try a closer, sharper photo or pick another type.")
    return image, document
