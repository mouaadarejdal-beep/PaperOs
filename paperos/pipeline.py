"""Photo in, upright image and middle JSON out. Shared by the CLI and the web app."""
from typing import Optional

from PIL import Image

from paperos.cleanup import clean_image, straighten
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
    image = straighten(upright(image, look.turns))
    document = reader.read(image, kind or look.type)
    if document.is_empty():
        raise ReaderError(f"No {document.type} found in this image. Try a closer, sharper photo or pick another type.")
    return image, document
