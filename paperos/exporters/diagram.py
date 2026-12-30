"""Diagram -> draw.io (and back), SVG, PDF. SVG and PDF share one drawing routine with two canvases."""
import base64
import io
import math
import re
import xml.etree.ElementTree as ET
import zlib
from html import unescape
from pathlib import Path
from typing import Optional
from urllib.parse import unquote
from xml.sax.saxutils import escape

from paperos.direction import drawn
from paperos.model import Diagram, Edge, Node

INK, WHITE, PAD = "#1b2040", "#ffffff", 24
SMALL, LARGE, LINE_HEIGHT = 9, 22, 1.24  # letters in diagram units, and the height of a line for each unit of them
SEE_THROUGH = 0.35  # coloured circles without text overlap, as in a Venn diagram

# ---------------------------------------------------------------- draw.io

_STYLES = {
    "rectangle": "rounded=0;",
    "rounded": "rounded=1;",
    "ellipse": "ellipse;",
    "diamond": "rhombus;",
    "cylinder": "shape=cylinder3;boundedLbl=1;size=12;",
    "person": "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;",
    "text": "text;align=center;verticalAlign=middle;strokeColor=none;fillColor=none;",
}


def to_drawio(d: Diagram, path: Path) -> None:
    path.write_text(drawio_text(d), "utf-8")


def drawio_text(d: Diagram) -> str:
    file = ET.Element("mxfile", host="PaperOS")
    page = ET.SubElement(file, "diagram", id="page-1", name="Page-1")
    graph = ET.SubElement(page, "mxGraphModel", grid="1", gridSize="10", guides="1", connect="1", arrows="1", page="1")
    root = ET.SubElement(graph, "root")
    size = font_size(d)
    ET.SubElement(root, "mxCell", id="0")
    ET.SubElement(root, "mxCell", id="1", parent="0")
    for i, n in enumerate(d.nodes):
        style = _STYLES[n.shape] + f"whiteSpace=wrap;fontSize={size};"
        if n.fill:
            style += f"fillColor={n.fill};" + (f"opacity={SEE_THROUGH * 100:.0f};" if _hollow(n) else "")
        elif _hollow(n):
            style += "fillColor=none;"
        if n.stroke:
            style += f"strokeColor={n.stroke};fontColor={n.stroke};"
        cell = ET.SubElement(root, "mxCell", id=f"n{i}", value=n.text, style=style, vertex="1", parent="1")
        ET.SubElement(cell, "mxGeometry", {"x": f"{n.x:.0f}", "y": f"{n.y:.0f}", "width": f"{n.w:.0f}",
                                           "height": f"{n.h:.0f}", "as": "geometry"})
    ids = {n.id: f"n{i}" for i, n in enumerate(d.nodes)}
    for i, e in enumerate(connected(d)):
        style = (f"endArrow={'none' if e.arrow == 'none' else 'classic'};"
                 f"startArrow={'classic' if e.arrow == 'both' else 'none'};"
                 + (f"strokeColor={e.color};fontColor={e.color};" if e.color else "") + ("dashed=1;" if e.dashed else "")
                 + ("curved=1;" if e.via else ""))
        cell = ET.SubElement(root, "mxCell", id=f"e{i}", value=e.label, style=style, edge="1", parent="1",
                             source=ids[e.source], target=ids[e.target])
        shape = ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
        if e.via:
            points = ET.SubElement(shape, "Array", {"as": "points"})
            for x, y in e.via:
                ET.SubElement(points, "mxPoint", x=f"{x:.0f}", y=f"{y:.0f}")
    return ET.tostring(file, encoding="unicode")


class DrawioError(Exception):
    """A draw.io file PaperOS cannot use, in words for the user."""


_FROM_STYLE = (("umlActor", "person"), ("cylinder", "cylinder"), ("rhombus", "diamond"), ("ellipse", "ellipse"), ("text", "text"))


def from_drawio(xml: str) -> tuple[Diagram, int]:
    """A diagram edited in draw.io, and how many lines were left out because an end touches no shape."""
    if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
        raise DrawioError("This is not a draw.io diagram.")
    try:
        file = ET.fromstring(xml)
        page = file if file.tag == "mxGraphModel" else file.find(".//mxGraphModel")
        if page is None:  # draw.io may pack the page: deflate, then base64
            packed = "".join((file.findtext(".//diagram") or "").split())
            plain = zlib.decompressobj(-15).decompress(base64.b64decode(packed), 20_000_000)
            page = ET.fromstring(unquote(plain.decode("utf-8")))
        cells = {}
        for item in page.iter():  # shapes with extra data are wrapped: <object id label><mxCell/></object>
            if item.tag in ("object", "UserObject") and (inner := item.find("mxCell")) is not None:
                inner.set("id", item.get("id", ""))
                inner.set("value", item.get("label", ""))
        for cell in page.iter("mxCell"):
            cells[cell.get("id")] = cell

        def number(cell, name) -> float:
            shape = cell.find("mxGeometry")
            value = float(shape.get(name) or 0) if shape is not None else 0.0
            return value if math.isfinite(value) else 0.0

        def corner(cell) -> tuple[float, float]:
            x, y, seen = 0.0, 0.0, set()
            while cell is not None and cell.get("vertex") == "1" and id(cell) not in seen:  # groups: places are relative
                seen.add(id(cell))
                x, y, cell = x + number(cell, "x"), y + number(cell, "y"), cells.get(cell.get("parent"))
            return x, y

        nodes, edges, labels, lost = [], [], {}, 0
        for id_, cell in cells.items():
            parent = cells.get(cell.get("parent"))
            if parent is not None and parent.get("edge") == "1":  # text dropped on a line
                labels.setdefault(cell.get("parent"), []).append(_plain(cell))
            elif cell.get("vertex") == "1" and "group" not in _style(cell):
                nodes.append(_node_from(id_, cell, *corner(cell), number(cell, "width"), number(cell, "height")))
        known = {n.id for n in nodes}
        for id_, cell in cells.items():
            if cell.get("edge") != "1":
                continue
            if cell.get("source") not in known or cell.get("target") not in known:
                lost += 1
                continue
            style = _style(cell)
            start, end = style.get("startArrow", "none") != "none", style.get("endArrow", "classic") != "none"
            ends = (cell.get("source"), cell.get("target"))
            points = [(float(p.get("x") or 0), float(p.get("y") or 0)) for p in cell.findall("mxGeometry/Array/mxPoint")][:8]
            if start and not end:
                ends, points = ends[::-1], points[::-1]
            edges.append(Edge(source=ends[0], target=ends[1], arrow="both" if start and end else "forward" if start or end else "none",
                              label=" ".join(filter(None, [_plain(cell), *labels.get(id_, [])])), color=_paint(style.get("strokeColor")),
                              dashed=style.get("dashed") == "1", via=points))
    except (ET.ParseError, ValueError, zlib.error) as e:
        raise DrawioError("This draw.io diagram could not be read.") from e
    if not nodes:
        raise DrawioError("There are no shapes in this draw.io diagram.")
    left, top = min(n.x for n in nodes), min(n.y for n in nodes)
    for n in nodes:
        n.x, n.y = n.x - left + PAD, n.y - top + PAD
    for e in edges:
        e.via = [(x - left + PAD, y - top + PAD) for x, y in e.via]
    return Diagram(width=max(n.x + n.w for n in nodes) + PAD, height=max(n.y + n.h for n in nodes) + PAD, nodes=nodes, edges=edges), lost


def _style(cell) -> dict:
    return dict((part.split("=", 1) + [""])[:2] for part in (cell.get("style") or "").split(";") if part)


def _plain(cell) -> str:
    text = cell.get("value") or ""
    if _style(cell).get("html") == "1":
        text = unescape(re.sub(r"<[^>]*>", "", re.sub(r"<(br|/div|/p)[^>]*>", "\n", text, flags=re.I)))
    return text.replace("\xa0", " ").strip()


def _paint(value) -> Optional[str]:
    return value.lower() if value and re.fullmatch(r"#[0-9a-fA-F]{6}", value) else None


def _node_from(id_: str, cell, x: float, y: float, w: float, h: float) -> Node:
    style = _style(cell)
    names = {**style, style.get("shape", ""): ""}
    shape = next((ours for theirs, ours in _FROM_STYLE if any(k.startswith(theirs) for k in names)),
                 "rounded" if style.get("rounded") == "1" else "rectangle")
    fill, stroke = _paint(style.get("fillColor")), _paint(style.get("strokeColor"))
    return Node(id=id_ or "x", text=_plain(cell), shape=shape, x=x, y=y, w=max(w, 10), h=max(h, 10),
                fill=None if fill == WHITE else fill, stroke=None if stroke == "#000000" else stroke)


def connected(d: Diagram) -> list[Edge]:
    ids = {n.id for n in d.nodes}
    return [e for e in d.edges if e.source in ids and e.target in ids]


def _hollow(n: Node) -> bool:
    return n.shape == "ellipse" and not n.text  # Venn circles must not hide each other

# ---------------------------------------------------------------- SVG and PDF


def svg_text(d: Diagram, pad: float = PAD) -> str:
    x0, y0, x1, y1 = bounds(d, pad)
    canvas = _Svg()
    draw(d, canvas)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0:.0f} {y0:.0f} {x1 - x0:.0f} {y1 - y0:.0f}" '
            f'width="{x1 - x0:.0f}" height="{y1 - y0:.0f}" font-family="Segoe UI, Arial, sans-serif" '
            f'font-size="{font_size(d)}">{"".join(canvas.parts)}</svg>')


def to_svg(d: Diagram, path: Path) -> None:
    path.write_text(svg_text(d), "utf-8")


def to_pdf(d: Diagram, path: Path) -> None:
    from reportlab.pdfgen.canvas import Canvas

    from paperos.exporters.fonts import pdf_font

    x0, y0, x1, y1 = bounds(d)
    pdf = Canvas(str(path), pagesize=(x1 - x0, y1 - y0))
    pdf.setTitle("Diagram")
    pdf.translate(-x0, y1)
    draw(d, _Pdf(pdf, pdf_font(), font_size(d)))
    pdf.save()


def png(d: Diagram, pad: float = PAD) -> tuple[bytes, float, float]:
    """The picture for Word, with its size in diagram units."""
    from PIL import Image, ImageDraw

    x0, y0, x1, y1 = bounds(d, pad)
    zoom = min(2.5, 4000 / max(x1 - x0, y1 - y0))
    image = Image.new("RGB", (round((x1 - x0) * zoom), round((y1 - y0) * zoom)), "white")
    draw(d, _Png(ImageDraw.Draw(image, "RGBA"), x0, y0, zoom, font_size(d)))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue(), x1 - x0, y1 - y0


def _svg_fill(fill, alpha):
    return f'fill="{fill or "none"}"' + (f' fill-opacity="{alpha}"' if fill and alpha < 1 else "")


class _Svg:
    """A canvas. Every canvas has the same calls; colours are "#rrggbb" or None."""

    def __init__(self):
        self.parts = []

    def polygon(self, points, fill, stroke=INK):
        p = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        self.parts.append(f'<polygon points="{p}" fill="{fill or "none"}" stroke="{stroke or "none"}" stroke-width="1.5"/>')

    def rounded(self, x, y, w, h, r, fill=WHITE, stroke=INK):
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" '
                          f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')

    def ellipse(self, cx, cy, rx, ry, fill, stroke=INK, alpha=1.0):
        self.parts.append(f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
                          f'{_svg_fill(fill, alpha)} stroke="{stroke}" stroke-width="1.5"/>')

    def line(self, x1, y1, x2, y2, stroke=INK):
        self.parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="1.5"/>')

    def text(self, x, y, line, color=INK):
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" fill="{color}">{escape(line)}</text>')


class _Pdf:
    """PDF's y axis points up, so y is negated."""

    def __init__(self, pdf, font, size):
        self.pdf, self.font, self.size = pdf, font, size
        pdf.setLineWidth(1.5)

    def polygon(self, points, fill, stroke=INK):
        p = self.pdf.beginPath()
        p.moveTo(points[0][0], -points[0][1])
        for x, y in points[1:]:
            p.lineTo(x, -y)
        p.close()
        self.pdf.setFillColor(fill or WHITE)
        self.pdf.setStrokeColor(stroke or INK)
        self.pdf.drawPath(p, fill=int(bool(fill)), stroke=int(bool(stroke)))

    def rounded(self, x, y, w, h, r, fill=WHITE, stroke=INK):
        self.pdf.setFillColor(fill)
        self.pdf.setStrokeColor(stroke)
        self.pdf.roundRect(x, -y - h, w, h, r, fill=1)

    def ellipse(self, cx, cy, rx, ry, fill, stroke=INK, alpha=1.0):
        self.pdf.saveState()
        self.pdf.setFillColor(fill or WHITE)
        self.pdf.setFillAlpha(alpha)
        self.pdf.setStrokeColor(stroke)
        self.pdf.ellipse(cx - rx, -cy - ry, cx + rx, -cy + ry, fill=int(bool(fill)))
        self.pdf.restoreState()

    def line(self, x1, y1, x2, y2, stroke=INK):
        self.pdf.setStrokeColor(stroke)
        self.pdf.line(x1, -y1, x2, -y2)

    def text(self, x, y, line, color=INK):
        self.pdf.setFillColor(color)
        self.pdf.setFont(self.font, self.size)
        self.pdf.drawCentredString(x, -y, drawn(line))


class _Png:
    """In pixels. The pen blends colours, so that see-through circles work."""

    def __init__(self, pen, x0, y0, zoom, size):
        import matplotlib
        from PIL import ImageFont

        self.pen, self.x0, self.y0, self.zoom = pen, x0, y0, zoom
        self.font = ImageFont.truetype(str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans.ttf"), size * zoom * 0.92,
                                       layout_engine=ImageFont.Layout.BASIC)  # `drawn` has put the letters in order
        self.thick = max(1, round(1.5 * zoom))

    def _at(self, x, y):
        return (x - self.x0) * self.zoom, (y - self.y0) * self.zoom

    def polygon(self, points, fill, stroke=INK):
        points = [self._at(*p) for p in points]
        if fill:
            self.pen.polygon(points, fill=fill)
        if stroke:
            self.pen.line([*points, points[0], points[1]], fill=stroke, width=self.thick, joint="curve")

    def rounded(self, x, y, w, h, r, fill=WHITE, stroke=INK):
        self.pen.rounded_rectangle((*self._at(x, y), *self._at(x + w, y + h)), r * self.zoom, fill, stroke, self.thick)

    def ellipse(self, cx, cy, rx, ry, fill, stroke=INK, alpha=1.0):
        box = (*self._at(cx - rx, cy - ry), *self._at(cx + rx, cy + ry))
        if fill:
            self.pen.ellipse(box, fill + f"{round(alpha * 255):02x}")
        self.pen.ellipse(box, None, stroke, self.thick)

    def line(self, x1, y1, x2, y2, stroke=INK):
        self.pen.line((*self._at(x1, y1), *self._at(x2, y2)), fill=stroke, width=self.thick)

    def text(self, x, y, line, color=INK):
        self.pen.text(self._at(x, y), drawn(line), fill=color, font=self.font, anchor="ms")


def bounds(d: Diagram, pad: float = PAD):
    """Around everything that is drawn: shapes, their names, curved lines and labels."""
    size = font_size(d)
    nodes = d.nodes or [Node(id="", text="", x=0, y=0, w=100, h=100)]
    half = [max(n.w, _width(n.text, size) if n.shape == "person" else 0) / 2 for n in nodes]
    xs = [x for n, h in zip(nodes, half) for x in (n.cx - h, n.cx + h)]
    ys = [y for n in nodes for y in (n.y, n.y + n.h + (size * LINE_HEIGHT + 4 if n.shape == "person" else 0))]
    by_id = {n.id: n for n in nodes}
    for e in connected(d):
        a, b = by_id[e.source], by_id[e.target]
        middle = [e.via[len(e.via) // 2] if e.via else ((a.cx + b.cx) / 2, (a.cy + b.cy) / 2)] if e.label else []
        points = [(a.x + a.w + 30, a.y - 14)] if a is b else e.via
        xs += [x for x, _ in points] + [x + k * _width(e.label, size) / 2 for x, _ in middle for k in (-1, 1)]
        ys += [y for _, y in points] + [y + k * size * LINE_HEIGHT / 2 for _, y in middle for k in (-1, 1)]
    return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


def _width(text: str, size: float) -> float:
    return len(text) * size * 0.56


def _room(n: Node) -> float:
    """How wide the lines of a label may be."""
    return n.w * 0.8 if n.shape == "ellipse" else n.w * 0.65 if n.shape == "diamond" else n.w if n.shape == "text" else n.w - 8


def font_size(d: Diagram) -> int:
    """One letter size for the whole diagram: the largest with which every label fits its shape, as the writer fitted it."""
    labels = [n for n in d.nodes if n.text.strip() and n.shape != "person"]
    if not any(n.shape != "text" for n in labels):
        return 17

    def fits(n: Node, size: int) -> bool:
        lines = _wrap(n.text, _room(n), size)
        tall = n.h * {"ellipse": 0.75, "diamond": 0.6, "text": 1.3}.get(n.shape, 0.9)
        return max(_width(line, size) for line in lines) <= _room(n) * (1.15 if n.shape == "text" else 1) and len(lines) * size * LINE_HEIGHT <= tall

    return next((size for size in range(LARGE, SMALL, -1) if all(fits(n, size) for n in labels)), SMALL)


def _wrap(text: str, width: float, size: float) -> list[str]:
    lines: list[str] = []
    for paragraph in text.splitlines():
        current = ""
        for word in paragraph.split():
            if current and _width(f"{current} {word}", size) > width:
                lines.append(current)
                current = word
            else:
                current = f"{current} {word}".strip()
        lines.append(current)
    return [line for line in lines if line]


def _label(canvas, cx, cy, lines, size, color=INK):
    top = cy - (len(lines) - 1) * size * LINE_HEIGHT / 2 + size * 0.35
    for i, line in enumerate(lines):
        canvas.text(cx, top + i * size * LINE_HEIGHT, line, color)


def _line(canvas, x1, y1, x2, y2, color, dashed):
    if not dashed:
        return canvas.line(x1, y1, x2, y2, color)
    length = math.hypot(x2 - x1, y2 - y1)
    for start in range(0, max(1, int(length)), 13):  # 8 drawn, 5 left out
        a, b = start / length if length else 0, min(1, (start + 8) / length) if length else 1
        canvas.line(x1 + (x2 - x1) * a, y1 + (y2 - y1) * a, x1 + (x2 - x1) * b, y1 + (y2 - y1) * b, color)


def draw(d: Diagram, canvas) -> None:
    size = font_size(d)
    for n in d.nodes:
        _draw_node(n, canvas, size)
    by_id = {n.id: n for n in d.nodes}
    labels = []
    for e in connected(d):
        a, b = by_id[e.source], by_id[e.target]
        color = e.color or INK
        if a is b:
            x1, y1, x2, y2 = a.x + a.w, a.cy, a.x + a.w + 30, a.y - 14  # loop back to the same shape
            for points in ((x1, y1, x2, y1), (x2, y1, x2, y2), (x2, y2, a.cx, y2)):
                _line(canvas, *points, color, e.dashed)
            start, end = (a.cx, y2), (a.cx, a.y)
        elif e.via:
            way = _curve([_edge_point(a, *e.via[0]), *e.via, _edge_point(b, *e.via[-1])])
            for i, (p, q) in enumerate(zip(way, way[1:])):
                if not e.dashed or i % 2 == 0:
                    canvas.line(*p, *q, color)
            _heads(canvas, e, way[-4], way[-1], way[3], way[0], color)
            if e.label:
                labels.append((*way[len(way) // 2], e.label, color))
            continue
        else:
            start, end = _edge_point(a, b.cx, b.cy), _edge_point(b, a.cx, a.cy)
        _line(canvas, *start, *end, color, e.dashed)
        _heads(canvas, e, start, end, end, start, color)
        if e.label:
            labels.append(((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, e.label, color))
    for x, y, text, color in labels:  # last, so that no line crosses them
        w, h = _width(text, size) / 2 + 4, size * LINE_HEIGHT / 2
        canvas.polygon([(x - w, y - h), (x + w, y - h), (x + w, y + h), (x - w, y + h)], WHITE, None)
        _label(canvas, x, y, [text], size, color)


def _draw_node(n: Node, canvas, size: float) -> None:
    x, y, w, h, cx, cy = n.x, n.y, n.w, n.h, n.cx, n.cy
    ink, fill = n.stroke or INK, n.fill or WHITE
    if n.shape == "person":
        r = min(w / 2, h / 6)
        hip = y + h * 0.65
        canvas.ellipse(cx, y + r, r, r, fill, ink)
        canvas.line(cx, y + 2 * r, cx, hip, ink)
        canvas.line(x, y + h * 0.42, x + w, y + h * 0.42, ink)
        canvas.line(cx, hip, x, y + h, ink)
        canvas.line(cx, hip, x + w, y + h, ink)
        _label(canvas, cx, y + h + size * LINE_HEIGHT * 0.7, [n.text] if n.text else [], size, ink)
        return
    if n.shape == "rounded":
        canvas.rounded(x, y, w, h, 10, fill, ink)
    elif n.shape == "ellipse":
        if _hollow(n):
            canvas.ellipse(cx, cy, w / 2, h / 2, n.fill, ink, SEE_THROUGH)
        else:
            canvas.ellipse(cx, cy, w / 2, h / 2, fill, ink)
    elif n.shape == "diamond":
        canvas.polygon([(cx, y), (x + w, cy), (cx, y + h), (x, cy)], fill, ink)
    elif n.shape == "cylinder":
        lid = min(12, h / 4)
        canvas.ellipse(cx, y + h - lid, w / 2, lid, fill, ink)
        canvas.polygon([(x, y + lid), (x + w, y + lid), (x + w, y + h - lid), (x, y + h - lid)], fill, None)
        canvas.line(x, y + lid, x, y + h - lid, ink)
        canvas.line(x + w, y + lid, x + w, y + h - lid, ink)
        canvas.ellipse(cx, y + lid, w / 2, lid, fill, ink)
        cy += lid / 2
    elif n.shape == "rectangle":
        canvas.polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], fill, ink)
    elif n.fill:  # text on its own, highlighted
        canvas.polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], n.fill, None)
    _label(canvas, cx, cy, _wrap(n.text, _room(n), size), size, ink)


def _curve(points: list[tuple[float, float]], pieces: int = 10) -> list[tuple[float, float]]:
    """A smooth line through all the points (Catmull-Rom), as short straight pieces: every canvas can draw those."""
    padded = [points[0], *points, points[-1]]
    out = [points[0]]
    for p0, p1, p2, p3 in zip(padded, padded[1:], padded[2:], padded[3:]):
        for k in range(1, pieces + 1):
            t = k / pieces
            out.append(tuple(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t ** 2 + (3 * b - a - 3 * c + d) * t ** 3)
                             for a, b, c, d in zip(p0, p1, p2, p3)))
    return out


def _heads(canvas, e: Edge, before_end, end, before_start, start, color) -> None:
    if e.arrow != "none":
        _head(canvas, before_end, end, color)
    if e.arrow == "both":
        _head(canvas, before_start, start, color)


def _edge_point(n: Node, x: float, y: float) -> tuple[float, float]:
    """Where the line from the centre of `n` towards (x, y) leaves the shape."""
    dx, dy = x - n.cx, y - n.cy
    a, b = n.w / 2, n.h / 2
    if not (dx or dy):
        return n.cx, n.cy
    if n.shape == "ellipse":
        t = 1 / math.hypot(dx / a, dy / b)
    elif n.shape == "diamond":
        t = 1 / (abs(dx) / a + abs(dy) / b)
    else:
        t = 1 / max(abs(dx) / a, abs(dy) / b)
    return n.cx + dx * min(t, 1), n.cy + dy * min(t, 1)


def _head(canvas, start, end, color=INK) -> None:
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    points = [end] + [(end[0] - 11 * math.cos(angle + s), end[1] - 11 * math.sin(angle + s)) for s in (0.4, -0.4)]
    canvas.polygon(points, color, color)
