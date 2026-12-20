"""Make a phone photo easier to read: upright, evenly lit, reasonable size."""
from pathlib import Path
from typing import Optional, Union

import cv2
import numpy as np
from PIL import Image, ImageOps

MAX_SIDE = 2048
DETAIL_SIDE = 4096  # for zooming in on one region


def clean_image(source: Union[str, Path, Image.Image], max_side: int = MAX_SIDE) -> Image.Image:
    image = source if isinstance(source, Image.Image) else Image.open(source)
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
    image = image.convert("RGB")
    image.thumbnail((max_side, max_side), Image.LANCZOS)
    return _even_light(image)


def straighten(image: Image.Image, tilt: Optional[float] = None) -> Image.Image:
    """Undo a small tilt, measured on the long, almost horizontal lines of the page (ruled paper, axes, boxes)."""
    tilt = find_tilt(image) if tilt is None else tilt
    if abs(tilt) < 0.3:
        return image
    return image.rotate(tilt, resample=Image.BICUBIC, expand=True, fillcolor="white")


def find_tilt(image: Image.Image) -> float:
    """Degrees the lines go down towards the right. 0 when the page gives no clear answer."""
    gray = image.convert("L")
    gray.thumbnail((1000, 1000))
    edges = cv2.Canny(np.asarray(gray), 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, 80, minLineLength=gray.width // 5, maxLineGap=12)
    if lines is None:
        return 0.0
    x1, y1, x2, y2 = lines.reshape(-1, 4).T.astype(float)
    angles, lengths = np.degrees(np.arctan2(y2 - y1, x2 - x1)), np.hypot(x2 - x1, y2 - y1)
    flat = np.abs(angles) < 12
    if flat.sum() < 3:
        return 0.0
    angles, lengths = angles[flat], lengths[flat]
    order = np.argsort(angles)
    middle = angles[order][np.searchsorted(np.cumsum(lengths[order]), lengths.sum() / 2)]
    agree = lengths[np.abs(angles - middle) < 1.5].sum() / lengths.sum()
    return float(middle) if agree > 0.6 else 0.0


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
