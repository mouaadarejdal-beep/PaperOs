"""How large things really are on the photo. The reader's boxes are a little loose; the ink says where a part begins and ends,
and where the lines of a table are."""
from typing import Optional

import cv2
import numpy as np
from PIL import Image

from paperos.direction import table_is_rtl
from paperos.model import Box, Diagram, Document, Node, Table

OUT = 0.03  # a side may move this far out, as a share of the photo
IN = 0.25  # and this far in, as a share of the box
FAINT = 0.45  # ink is at least this strong compared with the strongest ink nearby: printed ruled lines are paler


def measure(page: Document, photo: Image.Image) -> None:
    """Fit the box of every part to its ink, and measure the columns and rows of tables."""
    rgb = np.asarray(photo.convert("RGB"))
    for part in page.parts:
        if not part.box:
            continue
        box = tight(rgb, part.box, ruled=part.table is None)
        if box and not any(p is not part and p.box and _covers(box, part.box, p.box) for p in page.parts):
            part.box = box
        if part.table:
            widths, part.table.heights = grid(rgb, part.box, part.table)
            part.table.widths = widths[::-1] if table_is_rtl(part.table) else widths  # an Arabic table starts on the right


def _covers(new: Box, old: Box, other: Box) -> bool:
    """Did the box grow over its neighbour?"""
    def shared(a: Box) -> float:
        w = min(a.x + a.w, other.x + other.w) - max(a.x, other.x)
        h = min(a.y + a.h, other.y + other.h) - max(a.y, other.y)
        return max(0.0, w) * max(0.0, h)
    return shared(new) > shared(old) + 1e-6


def _depth(rgb: np.ndarray) -> tuple[np.ndarray, float]:
    """How much darker than the paper around it every point is, so shadows do not count, and how dark strong ink is here."""
    side = max(15, round(0.06 * max(rgb.shape[:2]))) | 1
    small = cv2.resize(rgb, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA) if min(rgb.shape[:2]) > 80 else rgb
    paper = cv2.medianBlur(cv2.dilate(small, np.ones((3, 3), np.uint8)), min(255, max(3, side // 4 | 1)))
    paper = cv2.resize(paper, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    depth = np.clip(paper.astype(int) - rgb.astype(int), 0, 255).max(axis=2)  # blue ink is dark in the red channel only
    light = paper.max(axis=2)
    depth[cv2.erode((light > 0.6 * np.median(light)).astype(np.uint8), np.ones((9, 9), np.uint8)) == 0] = 0  # the desk around the sheet
    marks = depth[depth > 25]
    if marks.size < 30:
        return depth, 0.0
    return depth, float(np.percentile(marks, 90))


def _ink(rgb: np.ndarray) -> np.ndarray:
    """1 where there is ink."""
    depth, strong = _depth(rgb)
    return (depth > max(25, FAINT * strong)).astype(np.uint8) if strong else np.zeros(depth.shape, np.uint8)


def _window(shape, box: Box, out: float) -> tuple[int, int, int, int]:
    h, w = shape[:2]
    return (max(0, int((box.x - out) * w)), max(0, int((box.y - out) * h)),
            min(w, round((box.x + box.w + out) * w)), min(h, round((box.y + box.h + out) * h)))


def tight(rgb: np.ndarray, box: Box, ruled: bool = True) -> Optional[Box]:
    """The box around the ink that belongs to a part: strokes that lie mostly inside the reader's box. The long level lines of
    ruled paper are no ink, except in a table."""
    h, w = rgb.shape[:2]
    x0, y0, x1, y1 = _window(rgb.shape, box, OUT)
    ink = _ink(rgb[y0:y1, x0:x1])
    if ruled:
        long = cv2.morphologyEx(cv2.dilate(ink, np.ones((3, 1), np.uint8)), cv2.MORPH_OPEN, np.ones((1, max(25, round(0.09 * w))), np.uint8))
        ink[long > 0] = 0
    count, labels, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(ink, np.ones((3, 3), np.uint8)))
    a0, b0, a1, b1 = _window(rgb.shape, box, 0)
    inside = labels[b0 - y0:b1 - y0, a0 - x0:a1 - x0]
    within = np.bincount(inside.ravel(), minlength=count)
    least = max(12, 2e-5 * w * h)
    keep = [i for i in range(1, count) if stats[i, 4] >= least and within[i] >= 0.6 * stats[i, 4]]
    # What runs out of the window is larger than this part, such as a frame around the one above.
    whole = [i for i in keep if stats[i, 0] > 0 and stats[i, 1] > 0 and stats[i, 0] + stats[i, 2] < x1 - x0
             and stats[i, 1] + stats[i, 3] < y1 - y0]
    keep = whole or keep
    if not keep:
        return None
    left, top = min(stats[i, 0] for i in keep) + x0, min(stats[i, 1] for i in keep) + y0
    right, bottom = max(stats[i, 0] + stats[i, 2] for i in keep) + x0, max(stats[i, 1] + stats[i, 3] for i in keep) + y0
    left, right = min(left, a0 + IN * (a1 - a0)), max(right, a1 - IN * (a1 - a0))
    top, bottom = min(top, b0 + IN * (b1 - b0)), max(bottom, b1 - IN * (b1 - b0))
    return Box(x=left / w, y=top / h, w=min(w, right) / w - left / w, h=min(h, bottom) / h - top / h)


def grid(rgb: np.ndarray, box: Box, table: Table) -> tuple[list[float], list[float]]:
    """Shares of the width and height that the columns and rows take, or empty lists when the lines are not found."""
    cells = table.grid()
    if not cells:
        return [], []
    x0, y0, x1, y1 = _window(rgb.shape, box, 0.005)
    ink = _ink(rgb[y0:y1, x0:x1])
    return _shares(ink, len(cells[0])), _shares(ink.T, len(cells))


def _shares(ink: np.ndarray, count: int) -> list[float]:
    """Distances between the lines that run from top to bottom. A photo is never quite straight, so lines may lean a little."""
    h, w = ink.shape
    if count < 2 or h < 20 or w < 20:
        return []
    best, most, edge = None, -1.0, round(0.08 * w)
    for lean in np.linspace(-0.08, 0.08, 33):
        turned = cv2.warpAffine(ink, np.float32([[1, lean, -lean * h / 2], [0, 1, 0]]), (w, h), flags=cv2.INTER_NEAREST)
        full = cv2.dilate(turned, np.ones((1, 5), np.uint8)).mean(axis=0)
        clear = (full[edge:w - edge] ** 2).sum()  # the lines between the columns, not the frame, say how much they lean
        if clear > most:
            best, most = full, clear
    at, spots = [], np.flatnonzero(best > 0.6)
    for group in np.split(spots, np.flatnonzero(np.diff(spots) > 0.02 * w) + 1) if spots.size else []:
        at.append(float(group.mean()))
    between = [x for x in at if 0.05 * w < x < 0.95 * w]
    if len(between) != count - 1:
        return []
    ends = [0.0, *between, float(w)]
    return [round((b - a) / w, 4) for a, b in zip(ends, ends[1:])]


def shapes(d: Diagram, photo: Image.Image) -> Diagram:
    """Give circles and boxes the size of their outline on the photo, which shows the same area as the diagram: each is moved
    and stretched until its outline lies on ink. It stays as it was read when no place fits well, or when it overlaps another."""
    wanted = [n for n in d.nodes if n.shape in ("ellipse", "rectangle", "rounded", "diamond")]
    if not wanted or photo is None:
        return d
    rgb = np.asarray(photo.convert("RGB"))
    zoom = min(1.0, 1000 / max(rgb.shape[:2]))
    if zoom < 1:
        rgb = cv2.resize(rgb, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA)
    depth, strong = _depth(rgb)
    if not strong:
        return d
    h, w = rgb.shape[:2]
    sx, sy = w / d.width, h / d.height
    away = cv2.distanceTransform((depth <= max(25, 0.35 * strong)).astype(np.uint8), cv2.DIST_L2, 3)
    far, near = np.exp(-away / 7), np.exp(-(away / 6) ** 2)  # close to ink is good too: nobody draws a perfect circle
    places = {}

    def fit(n: Node, stretch=(1.0, 1.0)) -> None:
        read = np.array([n.cx * sx, n.cy * sy, n.w * sx, n.h * sy])
        if read[2:].min() < 12:
            return
        outline, start = _outline(n.shape), read * [1, 1, *stretch]
        place = _best(far, near, outline, start, np.linspace(-0.3, 0.3, 9), np.geomspace(0.6, 1.9, 15))
        place = _best(near, near, outline, place, np.linspace(-0.05, 0.05, 7), np.linspace(0.92, 1.08, 9))
        score = _score(near, outline, np.stack([place, read]))
        if score[0] >= 0.7 and score[0] > score[1]:
            places[id(n)] = (n, place)

    alone = [n for n in wanted if not any(o is not n and _overlap(n, o) for o in wanted)]
    for n in alone:
        fit(n)
    if len(places) > 1:  # the reader is usually wrong in the same way everywhere
        usual = np.median([place[2:] / (n.w * sx, n.h * sy) for n, place in places.values()], axis=0)
        for n in alone:
            if id(n) not in places:
                fit(n, usual)
    for n, (cx, cy, wide, tall) in places.values():
        n.w, n.h = float(wide / sx), float(tall / sy)
        n.x, n.y = float(cx / sx - n.w / 2), float(cy / sy - n.h / 2)
    return d.tidy() if places else d


def _outline(shape: str, points: int = 72) -> np.ndarray:
    """Points on the outline of a shape that is 1 wide and 1 high, around its middle."""
    turn = np.linspace(0, 2 * np.pi, points, endpoint=False)
    x, y = np.cos(turn), np.sin(turn)
    if shape == "diamond":
        reach = np.abs(x) + np.abs(y)
    else:
        reach = np.maximum(np.abs(x), np.abs(y)) if shape != "ellipse" else np.ones(points)
    return np.stack([x / reach, y / reach], axis=1) / 2


def _score(ink: np.ndarray, outline: np.ndarray, places: np.ndarray) -> np.ndarray:
    """For each place (middle, width, height): the share of the outline that lies on ink."""
    out = np.empty(len(places))
    for i in range(0, len(places), 4096):
        part = places[i:i + 4096]
        xs = (part[:, None, 0] + outline[None, :, 0] * part[:, None, 2]).round().astype(int)
        ys = (part[:, None, 1] + outline[None, :, 1] * part[:, None, 3]).round().astype(int)
        inside = (xs >= 0) & (xs < ink.shape[1]) & (ys >= 0) & (ys < ink.shape[0])
        out[i:i + 4096] = np.where(inside, ink[ys.clip(0, ink.shape[0] - 1), xs.clip(0, ink.shape[1] - 1)], 0).mean(axis=1)
    return out


def _best(ink: np.ndarray, near: np.ndarray, outline: np.ndarray, start: np.ndarray, moves: np.ndarray, sizes: np.ndarray) -> np.ndarray:
    """An outline has paper on both sides. Words do not, so a circle is not laid over its own label."""
    dx, dy, w, h = (g.ravel() for g in np.meshgrid(moves, moves, sizes, sizes, indexing="ij"))
    places = np.stack([start[0] + dx * start[2], start[1] + dy * start[3], start[2] * w, start[3] * h], axis=1)
    beside = _score(near, outline * 0.86, places) + _score(near, outline * 1.16, places)
    return places[(_score(ink, outline, places) - 0.4 * beside).argmax()]


def _overlap(a: Node, b: Node) -> bool:
    w = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    h = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    return w > 0 and h > 0 and w * h > 0.1 * min(a.w * a.h, b.w * b.h)
