"""Diagram -> draw.io, SVG, PDF. SVG and PDF share one drawing routine with two canvases."""
import io
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

from paperos.model import Diagram, Edge, Node

INK, FONT_SIZE, LINE_HEIGHT, PAD = "#1b2040", 17, 21, 24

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
    file = ET.Element("mxfile", host="PaperOS")
    page = ET.SubElement(file, "diagram", id="page-1", name="Page-1")
    graph = ET.SubElement(page, "mxGraphModel", grid="1", gridSize="10", guides="1", connect="1", arrows="1", page="1")
    root = ET.SubElement(graph, "root")
    ET.SubElement(root, "mxCell", id="0")
    ET.SubElement(root, "mxCell", id="1", parent="0")
    for i, n in enumerate(d.nodes):
        style = _STYLES[n.shape] + "whiteSpace=wrap;fontSize=16;" + ("fillColor=none;" if _hollow(n) else "")
        cell = ET.SubElement(root, "mxCell", id=f"n{i}", value=n.text, style=style, vertex="1", parent="1")
        ET.SubElement(cell, "mxGeometry", {"x": f"{n.x:.0f}", "y": f"{n.y:.0f}", "width": f"{n.w:.0f}",
                                           "height": f"{n.h:.0f}", "as": "geometry"})
    ids = {n.id: f"n{i}" for i, n in enumerate(d.nodes)}
    for i, e in enumerate(connected(d)):
        style = (f"endArrow={'none' if e.arrow == 'none' else 'classic'};"
                 f"startArrow={'classic' if e.arrow == 'both' else 'none'};")
        cell = ET.SubElement(root, "mxCell", id=f"e{i}", value=e.label, style=style, edge="1", parent="1",
                             source=ids[e.source], target=ids[e.target])
        ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
    path.write_text(ET.tostring(file, encoding="unicode"), "utf-8")


def connected(d: Diagram) -> list[Edge]:
    ids = {n.id for n in d.nodes}
    return [e for e in d.edges if e.source in ids and e.target in ids]


def _hollow(n: Node) -> bool:
    return n.shape == "ellipse" and not n.text  # Venn circles must not hide each other

# ---------------------------------------------------------------- SVG and PDF


def svg_text(d: Diagram) -> str:
    x0, y0, x1, y1 = bounds(d)
    canvas = _Svg()
    draw(d, canvas)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0:.0f} {y0:.0f} {x1 - x0:.0f} {y1 - y0:.0f}" '
            f'width="{x1 - x0:.0f}" height="{y1 - y0:.0f}" font-family="Segoe UI, Arial, sans-serif" '
            f'font-size="{FONT_SIZE}">{"".join(canvas.parts)}</svg>')


def to_svg(d: Diagram, path: Path) -> None:
    path.write_text(svg_text(d), "utf-8")


def to_pdf(d: Diagram, path: Path) -> None:
    from reportlab.pdfgen.canvas import Canvas

    from paperos.exporters.fonts import pdf_font

    x0, y0, x1, y1 = bounds(d)
    pdf = Canvas(str(path), pagesize=(x1 - x0, y1 - y0))
    pdf.setTitle("Diagram")
    pdf.translate(-x0, y1)
    draw(d, _Pdf(pdf, pdf_font()))
    pdf.save()


def png(d: Diagram) -> tuple[bytes, float, float]:
    """The picture for Word, with its size in diagram units."""
    from PIL import Image, ImageDraw

    x0, y0, x1, y1 = bounds(d)
    zoom = min(2.5, 4000 / max(x1 - x0, y1 - y0))
    image = Image.new("RGB", (round((x1 - x0) * zoom), round((y1 - y0) * zoom)), "white")
    draw(d, _Png(ImageDraw.Draw(image), x0, y0, zoom))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue(), x1 - x0, y1 - y0


class _Svg:
    def __init__(self):
        self.parts = []

    def polygon(self, points, fill, stroke=INK):
        p = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        self.parts.append(f'<polygon points="{p}" fill="{fill or "none"}" stroke="{stroke or "none"}" stroke-width="1.5"/>')

    def rounded(self, x, y, w, h, r):
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" '
                          f'fill="#ffffff" stroke="{INK}" stroke-width="1.5"/>')

    def ellipse(self, cx, cy, rx, ry, fill):
        self.parts.append(f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
                          f'fill="{fill or "none"}" stroke="{INK}" stroke-width="1.5"/>')

    def line(self, x1, y1, x2, y2):
        self.parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{INK}" stroke-width="1.5"/>')

    def text(self, x, y, line):
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" fill="{INK}">{escape(line)}</text>')


class _Pdf:
    """Same calls as _Svg. PDF's y axis points up, so y is negated."""

    def __init__(self, pdf, font):
        self.pdf, self.font = pdf, font
        pdf.setStrokeColor(INK)
        pdf.setLineWidth(1.5)

    def polygon(self, points, fill, stroke=INK):
        p = self.pdf.beginPath()
        p.moveTo(points[0][0], -points[0][1])
        for x, y in points[1:]:
            p.lineTo(x, -y)
        p.close()
        self.pdf.setFillColor(fill or "#ffffff")
        self.pdf.drawPath(p, fill=int(bool(fill)), stroke=int(bool(stroke)))

    def rounded(self, x, y, w, h, r):
        self.pdf.setFillColor("#ffffff")
        self.pdf.roundRect(x, -y - h, w, h, r, fill=1)

    def ellipse(self, cx, cy, rx, ry, fill):
        self.pdf.setFillColor(fill or "#ffffff")
        self.pdf.ellipse(cx - rx, -cy - ry, cx + rx, -cy + ry, fill=int(bool(fill)))

    def line(self, x1, y1, x2, y2):
        self.pdf.line(x1, -y1, x2, -y2)

    def text(self, x, y, line):
        self.pdf.setFillColor(INK)
        self.pdf.setFont(self.font, FONT_SIZE)
        self.pdf.drawCentredString(x, -y, line)


class _Png:
    """Same calls as _Svg, in pixels."""

    def __init__(self, pen, x0, y0, zoom):
        import matplotlib
        from PIL import ImageFont

        self.pen, self.x0, self.y0, self.zoom = pen, x0, y0, zoom
        self.font = ImageFont.truetype(str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans.ttf"), FONT_SIZE * zoom * 0.92)
        self.thick = max(1, round(1.5 * zoom))

    def _at(self, x, y):
        return (x - self.x0) * self.zoom, (y - self.y0) * self.zoom

    def polygon(self, points, fill, stroke=INK):
        points = [self._at(*p) for p in points]
        if fill:
            self.pen.polygon(points, fill=fill)
        if stroke:
            self.pen.line([*points, points[0], points[1]], fill=stroke, width=self.thick, joint="curve")

    def rounded(self, x, y, w, h, r):
        self.pen.rounded_rectangle((*self._at(x, y), *self._at(x + w, y + h)), r * self.zoom, "#ffffff", INK, self.thick)

    def ellipse(self, cx, cy, rx, ry, fill):
        self.pen.ellipse((*self._at(cx - rx, cy - ry), *self._at(cx + rx, cy + ry)), fill, INK, self.thick)

    def line(self, x1, y1, x2, y2):
        self.pen.line((*self._at(x1, y1), *self._at(x2, y2)), fill=INK, width=self.thick)

    def text(self, x, y, line):
        self.pen.text(self._at(x, y), line, fill=INK, font=self.font, anchor="ms")


def bounds(d: Diagram):
    nodes = d.nodes or [Node(id="", text="", x=0, y=0, w=100, h=100)]
    half = [max(n.w, _width(n.text) if n.shape in ("person", "text") else 0) / 2 for n in nodes]
    return (min(n.cx - h for n, h in zip(nodes, half)) - PAD, min(n.y for n in nodes) - PAD,
            max(n.cx + h for n, h in zip(nodes, half)) + PAD,
            max(n.y + n.h + (LINE_HEIGHT + 4 if n.shape == "person" else 0) for n in nodes) + PAD)


def _width(text: str) -> float:
    return len(text) * FONT_SIZE * 0.56


def _wrap(text: str, width: float) -> list[str]:
    lines: list[str] = []
    for paragraph in text.splitlines():
        current = ""
        for word in paragraph.split():
            if current and _width(f"{current} {word}") > width:
                lines.append(current)
                current = word
            else:
                current = f"{current} {word}".strip()
        lines.append(current)
    return [line for line in lines if line]


def _label(canvas, cx, cy, lines):
    top = cy - (len(lines) - 1) * LINE_HEIGHT / 2 + FONT_SIZE * 0.35
    for i, line in enumerate(lines):
        canvas.text(cx, top + i * LINE_HEIGHT, line)


def draw(d: Diagram, canvas) -> None:
    for n in d.nodes:
        _draw_node(n, canvas)
    by_id = {n.id: n for n in d.nodes}
    labels = []
    for e in connected(d):
        a, b = by_id[e.source], by_id[e.target]
        if a is b:
            x1, y1, x2, y2 = a.x + a.w, a.cy, a.x + a.w + 30, a.y - 14  # loop back to the same shape
            canvas.line(x1, y1, x2, y1), canvas.line(x2, y1, x2, y2), canvas.line(x2, y2, a.cx, y2)
            start, end = (a.cx, y2), (a.cx, a.y)
        else:
            start, end = _edge_point(a, b), _edge_point(b, a)
        canvas.line(*start, *end)
        if e.arrow != "none":
            _head(canvas, start, end)
        if e.arrow == "both":
            _head(canvas, end, start)
        if e.label:
            labels.append(((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, e.label))
    for x, y, text in labels:  # last, so that no line crosses them
        w, h = _width(text) / 2 + 4, LINE_HEIGHT / 2
        canvas.polygon([(x - w, y - h), (x + w, y - h), (x + w, y + h), (x - w, y + h)], "#ffffff", None)
        _label(canvas, x, y, [text])


def _draw_node(n: Node, canvas) -> None:
    x, y, w, h, cx, cy = n.x, n.y, n.w, n.h, n.cx, n.cy
    if n.shape == "person":
        r = min(w / 2, h / 6)
        hip = y + h * 0.65
        canvas.ellipse(cx, y + r, r, r, "#ffffff")
        canvas.line(cx, y + 2 * r, cx, hip)
        canvas.line(x, y + h * 0.42, x + w, y + h * 0.42)
        canvas.line(cx, hip, x, y + h)
        canvas.line(cx, hip, x + w, y + h)
        _label(canvas, cx, y + h + LINE_HEIGHT * 0.7, [n.text] if n.text else [])
        return
    room = w - 8
    if n.shape == "rounded":
        canvas.rounded(x, y, w, h, 10)
    elif n.shape == "ellipse":
        canvas.ellipse(cx, cy, w / 2, h / 2, None if _hollow(n) else "#ffffff")
        room = w * 0.8
    elif n.shape == "diamond":
        canvas.polygon([(cx, y), (x + w, cy), (cx, y + h), (x, cy)], "#ffffff")
        room = w * 0.65
    elif n.shape == "cylinder":
        lid = min(12, h / 4)
        canvas.ellipse(cx, y + h - lid, w / 2, lid, "#ffffff")
        canvas.polygon([(x, y + lid), (x + w, y + lid), (x + w, y + h - lid), (x, y + h - lid)], "#ffffff", None)
        canvas.line(x, y + lid, x, y + h - lid)
        canvas.line(x + w, y + lid, x + w, y + h - lid)
        canvas.ellipse(cx, y + lid, w / 2, lid, "#ffffff")
        cy += lid / 2
    elif n.shape == "rectangle":
        canvas.polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], "#ffffff")
    _label(canvas, cx, cy, _wrap(n.text, room))


def _edge_point(n: Node, other: Node) -> tuple[float, float]:
    """Where the line from the centre of `n` towards `other` leaves the shape."""
    dx, dy = other.cx - n.cx, other.cy - n.cy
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


def _head(canvas, start, end) -> None:
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    points = [end] + [(end[0] - 11 * math.cos(angle + s), end[1] - 11 * math.sin(angle + s)) for s in (0.4, -0.4)]
    canvas.polygon(points, INK)
