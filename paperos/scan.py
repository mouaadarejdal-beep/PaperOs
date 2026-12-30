"""Turn a photo of a sheet into a scan: find the sheet, undo the perspective, cut away the desk.

Pages that are bent are flattened by UVDoc when it is installed (paperos.uvdoc); everything else here only needs OpenCV.
A photo in which no sheet stands out clearly (a screenshot, a page that fills the photo) is left as it is.
"""
from typing import Optional

import cv2
import numpy as np
from PIL import Image

from paperos import uvdoc

WORK_SIDE = 640  # the sheet is looked for on a small copy
MIN_AREA, MAX_AREA = 0.2, 0.97  # share of the photo the sheet may cover
MIN_CONTRAST = 18  # difference in colour between the sheet's edge and what lies around it
MIN_SUPPORT = 0.6  # share of the outline that must lie on an edge seen in the photo


def scan(image: Image.Image, flatten: bool = True) -> Image.Image:
    corners = find_sheet(image)
    if corners is None:
        box = find_part(image)
        return image.crop(box) if box else image
    if flatten:
        flat = uvdoc.flatten(_cut(image, corners, margin=0.04))  # a little desk around the sheet helps the network
        if flat is not None and _looks_like_paper(flat):
            return flat
    return _cut(image, corners)


def find_sheet(image: Image.Image) -> Optional[np.ndarray]:
    """Corners of the sheet in the photo (top left, top right, bottom right, bottom left), or None."""
    small, lab, edges, scale = _small(image)
    best, best_area = None, 0.0
    for outline in _outlines(lab, edges):
        quad = _four_corners(outline)
        if quad is None:
            continue
        area = cv2.contourArea(quad) / (small.shape[0] * small.shape[1])
        hull = cv2.convexHull(outline).reshape(-1, 2).astype(np.float32)
        quad_like = cv2.contourArea(quad) >= 0.85 * cv2.contourArea(hull)  # a bent sheet is still nearly a quadrilateral
        if (MIN_AREA <= area <= MAX_AREA and area > best_area and quad_like and _square_enough(quad)
                and not any(_off_photo(quad, small.shape))  # its missing corners would be guesses: see find_part
                and _weakest_side(outline.reshape(-1, 2).astype(np.float32), quad, edges) >= MIN_SUPPORT and _stands_out(lab, quad)):
            best, best_area = quad, area
    return None if best is None else _order(best / scale)


def find_part(image: Image.Image) -> Optional[tuple[int, int, int, int]]:
    """A sheet that runs off the photo on one or two sides: the box around what is seen of it. Its missing corners are not
    guessed, so it is cut out straight and nothing on it is bent. The sides that are seen must be as clear as for a whole sheet."""
    small, lab, edges, scale = _small(image)
    h, w = small.shape[:2]
    best, best_area = None, 0.0
    for outline in _outlines(lab, edges):
        quad = _four_corners(outline)
        if quad is None:
            continue
        area = cv2.contourArea(quad) / (h * w)
        hull = cv2.contourArea(cv2.convexHull(outline))
        if not (0.3 <= area <= MAX_AREA and area > best_area and cv2.contourArea(quad) >= 0.85 * hull and _square_enough(quad)):
            continue
        sides = [(quad[i], quad[(i + 1) % 4]) for i in range(4)]
        off = _off_photo(quad, small.shape)
        seen = [_on_edges(np.array(side), edges) for side, out in zip(sides, off) if not out]
        if 1 <= sum(off) <= 2 and min(seen) >= MIN_SUPPORT and _stands_out(lab, quad):
            best, best_area = quad, area
    if best is None:
        return None
    (left, top), (right, bottom) = best.min(axis=0) / scale, best.max(axis=0) / scale
    return max(0, round(left)), max(0, round(top)), min(image.width, round(right + 1)), min(image.height, round(bottom + 1))


def _off_photo(quad: np.ndarray, shape) -> list[bool]:
    """For each side of the outline: does it only follow the photo's own border?"""
    borders = ((0, 0), (0, shape[1] - 1), (1, 0), (1, shape[0] - 1))
    return [any(max(abs(a[k] - at), abs(b[k] - at)) <= 4 for k, at in borders) for a, b in zip(quad, np.roll(quad, -1, axis=0))]


def _small(image: Image.Image) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    rgb = np.asarray(image.convert("RGB"))
    scale = WORK_SIDE / max(rgb.shape[:2])
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    return small, cv2.cvtColor(small, cv2.COLOR_RGB2LAB), _edges(small), small.shape[1] / rgb.shape[1]


def _edges(small: np.ndarray) -> np.ndarray:
    return cv2.dilate(cv2.Canny(cv2.GaussianBlur(small, (5, 5), 0), 40, 120), np.ones((3, 3), np.uint8), iterations=2)


def _outlines(lab: np.ndarray, edges: np.ndarray) -> list[np.ndarray]:
    """Candidate outlines of the sheet: from its brightness, and from its edges."""
    found = []
    light = cv2.GaussianBlur(lab[..., 0], (7, 7), 0)
    _, bright = cv2.threshold(light, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    for mask in (bright, edges):
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))  # writing leaves holes in the sheet
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        found += sorted(contours, key=cv2.contourArea, reverse=True)[:3]
    return found


def _four_corners(outline: np.ndarray) -> Optional[np.ndarray]:
    hull = cv2.convexHull(outline)
    length = cv2.arcLength(hull, True)
    for share in (0.02, 0.03, 0.05, 0.08):  # a bent or torn edge needs a rougher outline
        quad = cv2.approxPolyDP(hull, share * length, True)
        if len(quad) == 4 and cv2.isContourConvex(quad):
            return quad.reshape(4, 2).astype(np.float32)
    return None


def _square_enough(quad: np.ndarray) -> bool:
    """A sheet seen at an angle still has corners of roughly 90 degrees."""
    for i in range(4):
        a, b = quad[i - 1] - quad[i], quad[(i + 1) % 4] - quad[i]
        cos = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
        if abs(cos) > 0.5:  # outside 60 to 120 degrees
            return False
    return True


def _weakest_side(outline: np.ndarray, quad: np.ndarray, edges: np.ndarray) -> float:
    """How well the worst of the four sides follows an edge in the photo. A shadow on the page or a cut through writing
    does not; the side of a bent sheet does, along its curve."""
    at = [int(np.argmin(np.linalg.norm(outline - corner, axis=1))) for corner in quad]
    sides = []
    for i in range(4):
        a, b = at[i], at[(i + 1) % 4]
        chain = outline[a:b + 1] if a <= b else np.concatenate([outline[a:], outline[:b + 1]])
        sides.append(_on_edges(chain, edges) if len(chain) > 1 else 0.0)
    return min(sides)


def _on_edges(line: np.ndarray, edges: np.ndarray) -> float:
    """Share of a polyline that lies on an edge seen in the photo."""
    h, w = edges.shape
    hits = total = 0
    for i in range(len(line) - 1):
        start, end = line[i], line[i + 1]
        steps = max(2, int(np.linalg.norm(end - start)))
        points = start + np.linspace(0, 1, steps)[:, None] * (end - start)
        xs, ys = points[:, 0].round().astype(int), points[:, 1].round().astype(int)
        # The photo's own border is no evidence: a sheet that runs off the photo is left whole, never guessed.
        inside = (xs >= 3) & (xs < w - 3) & (ys >= 3) & (ys < h - 3)
        hits += int((edges[ys[inside], xs[inside]] > 0).sum())
        total += steps
    return hits / total


def _stands_out(lab: np.ndarray, quad: np.ndarray) -> bool:
    """The sheet differs from the desk around it. A table drawn on the page does not: inside and outside are paper."""
    h, w = lab.shape[:2]
    band = max(3, round(0.02 * max(h, w)))
    shape = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(shape, quad.astype(np.int32), 255)
    kernel = np.ones((2 * band + 1, 2 * band + 1), np.uint8)
    inner = cv2.subtract(shape, cv2.erode(shape, kernel))
    outer = cv2.subtract(cv2.dilate(shape, kernel), shape)
    if inner.sum() == 0 or outer.sum() == 0:
        return False
    inside = np.median(lab[inner > 0].astype(float), axis=0)
    outside = np.median(lab[outer > 0].astype(float), axis=0)
    return float(np.linalg.norm(inside - outside)) >= MIN_CONTRAST


def _order(quad: np.ndarray) -> np.ndarray:
    total, diff = quad.sum(axis=1), np.diff(quad, axis=1).ravel()
    return np.array([quad[np.argmin(total)], quad[np.argmin(diff)], quad[np.argmax(total)], quad[np.argmax(diff)]], np.float32)


def _cut(image: Image.Image, corners: np.ndarray, margin: float = 0.0) -> Image.Image:
    """The sheet seen from straight above, as large as it is in the photo. Without a margin, the cut goes slightly
    inside the corners found, so that no sliver of desk is left along the edges."""
    if not margin:
        corners = corners + (corners.mean(axis=0) - corners) * 0.012
    tl, tr, br, bl = corners
    width = round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    height = round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    pad_x, pad_y = margin * width, margin * height
    target = np.array([[pad_x, pad_y], [pad_x + width, pad_y], [pad_x + width, pad_y + height], [pad_x, pad_y + height]], np.float32)
    matrix = cv2.getPerspectiveTransform(corners.astype(np.float32), target)
    size = (round(width + 2 * pad_x), round(height + 2 * pad_y))
    flat = cv2.warpPerspective(np.asarray(image.convert("RGB")), matrix, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(flat)


def _looks_like_paper(image: Image.Image) -> bool:
    """UVDoc sometimes folds a page it does not understand: keep its result only if the sheet still fills it."""
    gray = np.asarray(image.convert("L").resize((128, 128)))
    return float(np.median(gray)) > 120 and float((gray < 60).mean()) < 0.25
