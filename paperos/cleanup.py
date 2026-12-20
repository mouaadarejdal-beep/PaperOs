"""Make a phone photo easier to read: upright, evenly lit, reasonable size."""
from pathlib import Path
from typing import Union

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_SIDE = 2048


def clean_image(source: Union[str, Path, Image.Image]) -> Image.Image:
    image = source if isinstance(source, Image.Image) else Image.open(source)
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
    image = image.convert("RGB")
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return _even_light(image)


def _even_light(image: Image.Image) -> Image.Image:
    """Estimate how bright the bare paper is around each pixel, then scale it to near white."""
    rgb = np.asarray(image)
    h, w = rgb.shape[:2]
    scale = 256 / max(h, w)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    small = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), size, interpolation=cv2.INTER_AREA)
    paper = cv2.dilate(small, np.ones((15, 15), np.uint8))  # removes ink, keeps paper
    paper = cv2.GaussianBlur(paper, (0, 0), 8)
    paper = cv2.resize(paper, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    gain = np.clip(245 / np.maximum(paper, 1), 1, 3)
    return Image.fromarray(np.clip(rgb * gain[..., None], 0, 255).astype(np.uint8))
