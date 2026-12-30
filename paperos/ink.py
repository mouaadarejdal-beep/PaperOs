"""Checks a diagram against the ink on the photo, with OpenCV: is there a line where the reader saw one, does it bend, and
which colour is it? What does not match is highlighted, never removed: faint pencil can fool this check too."""
import heapq
import math
from typing import Optional

import cv2
import numpy as np
from PIL import Image

from paperos.model import Diagram, Document, Node

SIDE = 1200  # the photo is looked at in this size
STEP = 3  # lines are followed on a grid this much coarser
BLANK = 8  # crossing one blank square costs as much as following this many squares of ink
SEEN = 0.5  # share of a line that must be ink
DOUBTFUL = 0.5
MOST = 60  # lines checked on one page
HEAD = 14  # an arrowhead is looked for in squares reaching this many pixels around the line


def check(doc: Document, photo: Image.Image) -> None:
    """Improve `doc.diagram` in place. The photo and the diagram show the same view."""
    d = doc.diagram
    if not d or not d.nodes or photo is None:
        return
    rgb = np.asarray(photo.convert("RGB"))
    scale = min(1.0, SIDE / max(rgb.shape[:2]))
    if scale < 1:
        rgb = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    unit = rgb.shape[1] / d.width  # pixels per diagram unit
    ink = _ink(rgb)
    boxes = {n.id: (n.x * unit, n.y * unit, n.w * unit, n.h * unit) for n in d.nodes}
    drawn = _without_ruling(ink)
    outlines = _outlines(drawn)
    snapped = set()
    for n in d.nodes:
        if n.shape in ("text", "person"):
            continue
        found = _snap(boxes[n.id], outlines)
        if found:
            boxes[n.id] = found
            snapped.add(n.id)
            n.x, n.y, n.w, n.h = (v / unit for v in found)
            _colours(n, found, rgb, ink)
    grid = _grid(drawn)
    checked, wrong = 0, []
    for e in d.edges[:MOST]:
        if e.source == e.target or e.source not in boxes or e.target not in boxes:
            continue
        others = [boxes[n.id] if n.id in snapped else _smaller(boxes[n.id]) for n in d.nodes
                  if n.id not in (e.source, e.target) and n.shape != "text"]
        # Ink right next to a shape is its own outline: it says nothing about lines, so it counts as blank paper.
        clear = grid.copy()
        for x in (e.source, e.target):
            clear[_cells(boxes[x], grid.shape, 7 if x in snapped else 16)] = False
        path = _follow(clear, boxes[e.source], boxes[e.target], others)
        between = [p for p in path if not any(_near(p, boxes[x], 7 if x in snapped else 16) for x in (e.source, e.target))]
        if len(between) < 4:  # the shapes touch, or almost
            continue
        checked += 1
        share = sum(bool(clear[p]) for p in between) / len(between)
        stroke = _stroke(path)
        if share < SEEN or stroke is None:
            wrong.append(e)
            continue
        if share > 0.75 and not _heads_fit(e, path, drawn, boxes[e.source], boxes[e.target]):
            wrong.append(e)
        e.color = e.color or _line_colour(between, rgb, ink)
        if share > 0.75 and e.source in snapped and e.target in snapped:
            e.via = _bends(stroke, unit)
    if len(wrong) > max(2, 0.6 * checked):  # then it is this check that cannot see the lines: pencil, shadow, a busy page
        doc.warnings.append("The lines on this photo are too faint or too crowded to check. Compare the arrows with your paper.")
    else:
        for e in wrong:
            e.confidence = min(e.confidence, DOUBTFUL)
    _few_colours(d)


def _ink(rgb: np.ndarray) -> np.ndarray:
    """255 where there is a stroke: clearly darker, or clearly more coloured, than what surrounds it."""
    size = max(31, max(rgb.shape[:2]) // 25 | 1)
    dark = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # The darkest channel also shows light red, green or blue ink, which looks pale in grey.
    low = rgb.min(axis=2)
    mask = np.zeros_like(dark)
    for channel, contrast in ((dark, 22), (low, 40)):
        around = cv2.blur(channel, (size, size))
        mask |= ((around.astype(np.int16) - channel) > contrast).astype(np.uint8) * 255
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    small = stats[:, cv2.CC_STAT_AREA] < 12
    mask[small[labels]] = 0
    return mask


def _without_ruling(ink: np.ndarray) -> np.ndarray:
    """Take out the lines printed on the paper: straight, and as long as most of the page."""
    h, w = ink.shape
    out = ink.copy()
    for length, across in ((w, False), (h, True)):
        lines = cv2.HoughLinesP(ink, 1, np.pi / 720, 120, minLineLength=int(length * 0.3), maxLineGap=int(length * 0.03))
        found = []
        for x1, y1, x2, y2 in ([] if lines is None else lines.reshape(-1, 4).tolist()):
            if across:
                x1, y1, x2, y2 = y1, x1, y2, x2  # as if the page lay on its side
            if abs(x2 - x1) > 6 * abs(y2 - y1):
                slope = (y2 - y1) / (x2 - x1)
                found.append((y1 + slope * (length / 2 - x1), slope, min(x1, x2), max(x1, x2)))
        places: list[float] = []
        for at, *_ in sorted(found):
            if not places or at - places[-1] > 12:
                places.append(at)
        if len(places) < 4:  # one or two long lines are drawn; a row of them is printed
            continue
        rows = []
        for at, slope, left, right in found:
            row = [f for f in found if abs(f[0] - at) < 5]
            if max(f[3] for f in row) - min(f[2] for f in row) >= 0.6 * length:  # shorter than its neighbours: drawn
                rows.append((at, slope, max(0, left - 0.12 * length), min(length, right + 0.12 * length)))  # its faint ends too
        # The search misses some lines of the pattern: look for more of them at the same slope, from edge to edge.
        near = cv2.dilate(ink, np.ones((3, 3), np.uint8))
        steps = np.arange(0, length, 4)
        middle = float(np.median([f[1] for f in found]))
        for slope in (middle, middle - 0.003, middle + 0.003):
            for at in range(0, w if across else h, 2):
                along = np.round(at + slope * (steps - length / 2)).astype(int)
                on = (along >= 0) & (along < (w if across else h))
                hit = near[steps[on], along[on]] if across else near[along[on], steps[on]]
                if (hit > 0).sum() > 0.7 * len(steps):
                    rows.append((at, slope, 0, length))
        for at, slope, left, right in rows:
            a, b = ((int(x), int(at + slope * (x - length / 2))) for x in (left, right))
            cv2.line(out, a[::-1] if across else a, b[::-1] if across else b, 0, 6)
    # Strokes that crossed a printed line were cut: close the gap.
    return cv2.morphologyEx(out, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))


def _outlines(ink: np.ndarray) -> list[tuple]:
    """The box of every area that ink encloses."""
    closed = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, tree = cv2.findContours(closed, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if tree is None:
        return []
    boxes = [cv2.boundingRect(c) for c, t in zip(contours, tree[0]) if t[3] >= 0]  # holes only
    return [(x - 2, y - 2, w + 4, h + 4) for x, y, w, h in boxes if w > 15 and h > 15]


def _snap(box: tuple, outlines: list[tuple]) -> Optional[tuple]:
    def match(o):
        x, y, w, h = box
        both = max(0, min(x + w, o[0] + o[2]) - max(x, o[0])) * max(0, min(y + h, o[1] + o[3]) - max(y, o[1]))
        return both / (w * h + o[2] * o[3] - both)

    best = max(outlines, key=match, default=None)
    if not best or match(best) <= 0.4 or best[2] < 0.6 * box[2] or best[3] < 0.6 * box[3]:
        return None
    return tuple(float(v) for v in best)


def _hex(color) -> str:
    return "#" + "".join(f"{int(c):02x}" for c in color)


def _vivid(color, least: float) -> bool:
    top, low = float(max(color)), float(min(color))
    return top > 0 and (top - low) / top >= least and top - low > 18


def _colours(n: Node, box: tuple, rgb: np.ndarray, ink: np.ndarray) -> None:
    """The colour of the outline and of the filling. Black, grey and white keep the usual look."""
    x, y, w, h = (int(round(v)) for v in box)
    x, y = max(0, x), max(0, y)
    part, mask = rgb[y:y + h, x:x + w], ink[y:y + h, x:x + w] > 0
    if part.size == 0:
        return
    if not n.stroke and mask.sum() > 20:
        n.stroke = _stroke_colour(part[mask])
    middle = (slice(h // 4, max(h // 4 + 1, 3 * h // 4)), slice(w // 4, max(w // 4 + 1, 3 * w // 4)))
    bare = part[middle][~mask[middle]]
    if not n.fill and len(bare) > 20:
        color = np.median(bare, axis=0)
        if _vivid(color, 0.10) and color.max() > 150:
            n.fill = _hex(color)


def _stroke_colour(pixels: np.ndarray) -> Optional[str]:
    """The core of the strokes: their edges are mixed with the paper."""
    light = pixels.sum(axis=1)
    core = np.median(pixels[light <= np.percentile(light, 40)], axis=0)
    return _hex(core) if _vivid(core, 0.4) else None


def _line_colour(path: list, rgb: np.ndarray, ink: np.ndarray) -> Optional[str]:
    pixels = [rgb[y:y + STEP, x:x + STEP][ink[y:y + STEP, x:x + STEP] > 0] for y, x in ((r * STEP, c * STEP) for r, c in path)]
    pixels = np.concatenate(pixels) if pixels else np.empty((0, 3))
    return _stroke_colour(pixels) if len(pixels) > 10 else None


def _grid(ink: np.ndarray) -> np.ndarray:
    h, w = ink.shape
    full = np.zeros((math.ceil(h / STEP) * STEP, math.ceil(w / STEP) * STEP), bool)
    full[:h, :w] = ink > 0
    return full.reshape(full.shape[0] // STEP, STEP, full.shape[1] // STEP, STEP).any(axis=(1, 3))


def _cells(box: tuple, shape: tuple, grow: float = 0) -> tuple[slice, slice]:
    x, y, w, h = box
    top, left = max(0, int((y - grow) / STEP)), max(0, int((x - grow) / STEP))
    return (slice(top, min(shape[0], max(top + 1, int((y + h + grow) / STEP) + 1))),
            slice(left, min(shape[1], max(left + 1, int((x + w + grow) / STEP) + 1))))


def _near(cell: tuple[int, int], box: tuple, grow: float) -> bool:
    x, y, w, h = box
    return x - grow <= cell[1] * STEP <= x + w + grow and y - grow <= cell[0] * STEP <= y + h + grow


def _follow(grid: np.ndarray, a: tuple, b: tuple, others: list[tuple]) -> list[tuple[int, int]]:
    """The cheapest way from one shape to the other, on ink where possible: the squares strictly between them."""
    rows, columns = grid.shape
    cost = np.where(grid, 1.0, float(BLANK))
    for o in others:
        cost[_cells(o, grid.shape)] = 60  # a line goes around the other shapes
    start, goal = np.zeros_like(grid), np.zeros_like(grid)
    start[_cells(a, grid.shape)] = True
    goal[_cells(b, grid.shape)] = True
    if (start & goal).any():
        return []
    best = np.full(grid.shape, np.inf)
    back: dict = {}
    edge = start & ~cv2.erode(start.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    heap = [(0.0, int(r), int(c)) for r, c in zip(*np.nonzero(edge))]
    for _, r, c in heap:
        best[r, c] = 0
    heapq.heapify(heap)
    while heap:
        spent, r, c = heapq.heappop(heap)
        if spent > best[r, c]:
            continue
        if goal[r, c]:
            path, at = [], back.get((r, c))
            while at in back:
                path.append(at)
                at = back[at]
            return path[::-1]
        for dr, dc, length in ((0, 1, 1), (1, 0, 1), (0, -1, 1), (-1, 0, 1), (1, 1, 1.41), (1, -1, 1.41), (-1, 1, 1.41), (-1, -1, 1.41)):
            y, x = r + dr, c + dc
            if 0 <= y < rows and 0 <= x < columns and not start[y, x]:
                total = spent + cost[y, x] * length
                if total < best[y, x]:
                    best[y, x] = total
                    back[y, x] = (r, c)
                    heapq.heappush(heap, (total, y, x))
    return []


def _heads_fit(e, path: list, ink: np.ndarray, a: tuple, b: tuple) -> bool:
    """Arrowheads are the spots where a line has much more ink around it. False only when that clearly contradicts the reader."""
    if len(path) < 20:
        return True
    mask = (ink > 0).astype(np.uint8)
    for x, y, w, h in (a, b):
        mask[max(0, int(y - 3)):int(y + h + 3), max(0, int(x - 3)):int(x + w + 3)] = 0
    total = cv2.integral(mask)
    rows, columns = mask.shape

    def around(cell):
        y, x = cell[0] * STEP + 1, cell[1] * STEP + 1
        top, left, bottom, right = max(0, y - HEAD), max(0, x - HEAD), min(rows, y + HEAD + 1), min(columns, x + HEAD + 1)
        return int(total[bottom, right]) - int(total[top, right]) - int(total[bottom, left]) + int(total[top, left])

    ink_at = [around(c) for c in path]
    end, middle = int(len(path) * 0.45), float(np.median(ink_at))
    if not 60 <= middle <= 185:  # hardly any line, or strokes so thick that a head does not stand out
        return True
    at_source, at_target = max(ink_at[:end]) / middle, max(ink_at[-end:]) / middle
    if e.arrow == "forward":
        return not (at_source > 1.6 and at_target < 1.25) and max(at_source, at_target) > 1.12
    return e.arrow == "both" or max(at_source, at_target) < 1.6


def _smaller(box: tuple, by: float = 0.15) -> tuple:
    x, y, w, h = box
    return x + w * by, y + h * by, w * (1 - 2 * by), h * (1 - 2 * by)


def _stroke(path: list) -> Optional[np.ndarray]:
    """The path as one smooth stroke of the pen (a cubic curve, 21 points), or None when it turns corners: then it only
    follows pieces of other lines."""
    points = np.array(path, float)[:, ::-1]
    if len(points) < 6:
        return points
    steps = np.hypot(*np.diff(points, axis=0).T)
    at = np.concatenate([[0], np.cumsum(steps)]) / steps.sum()
    curve = [np.polyfit(at, points[:, k], 3) for k in (0, 1)]
    smooth = np.stack([np.polyval(c, at) for c in curve], axis=1)
    away = np.hypot(*(smooth - points).T)
    direct = float(np.hypot(*(points[-1] - points[0])))
    if np.percentile(away, 90) > max(3.5, 0.035 * steps.sum()) or steps.sum() > 2.2 * max(direct, 1):
        return None
    even = np.linspace(0, 1, 21)
    return np.stack([np.polyval(c, even) for c in curve], axis=1)


def _bends(stroke: np.ndarray, unit: float) -> list[tuple[float, float]]:
    """Three points a curved line goes through; none when it is almost straight."""
    along = stroke[-1] - stroke[0]
    length = float(np.hypot(*along))
    if len(stroke) != 21 or length < 25:
        return []
    away = (along[0] * (stroke[:, 1] - stroke[0, 1]) - along[1] * (stroke[:, 0] - stroke[0, 0])) / length
    if np.abs(away[5:16]).max() < 0.12 * length:
        return []
    return [tuple(round(float(v + 0.5) * STEP / unit, 1) for v in stroke[i]) for i in (5, 10, 15)]


def _few_colours(d: Diagram) -> None:
    """One pen gives many shades of its colour on a photo: give everything drawn with it the same one."""
    items = [(x, name) for x, name in [*((n, "stroke") for n in d.nodes), *((e, "color") for e in d.edges)] if getattr(x, name)]
    groups: list[list] = []
    for item in items:
        color = [int(getattr(*item)[i:i + 2], 16) for i in (1, 3, 5)]
        hue = cv2.cvtColor(np.uint8([[color]]), cv2.COLOR_RGB2HSV)[0, 0, 0] * 2.0
        near = next((g for g in groups if min(abs(g[0][0] - hue), 360 - abs(g[0][0] - hue)) < 28), None)
        near.append((hue, color, item)) if near else groups.append([(hue, color, item)])
    for g in groups:
        same = _hex(np.median([color for _, color, _ in g], axis=0))
        for _, _, (x, name) in g:
            setattr(x, name, same)
