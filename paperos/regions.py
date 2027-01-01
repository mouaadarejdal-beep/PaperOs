"""Mixed pages, region by region: read drawings again from close by, and highlight whatever is doubtful."""
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from typing import Callable, Optional

from PIL import Image

from paperos import ink
from paperos.layout import inside, overlap
from paperos.measure import shapes
from paperos.model import Box, Diagram, Document, Table, Text
from paperos.reader import ReaderError

MAX_ZOOMS = 6  # regions read again per page: each one is a request to Gemini
DRAWN = ("table", "chart", "diagram", "code")  # read again from close by; code last, it is the easiest to read


def _padded(box: Box, pad: float = 0.02) -> Box:
    x, y = max(0, box.x - pad), max(0, box.y - pad)
    return Box(x=x, y=y, w=min(1, box.x + box.w + pad) - x, h=min(1, box.y + box.h + pad) - y)


def _crop(photo: Image.Image, box: Optional[Box]) -> Image.Image:
    if not box:
        return photo.copy()
    b = _padded(box)
    left, top = int(b.x * photo.width), int(b.y * photo.height)
    return photo.crop((left, top, max(left + 1, round((b.x + b.w) * photo.width)), max(top + 1, round((b.y + b.h) * photo.height))))


def _zoomed(photo: Image.Image, box: Box) -> Image.Image:
    crop = _crop(photo, box)
    if max(crop.size) < 1000:  # small drawings are read better when enlarged
        scale = 1000 / max(crop.size)
        crop = crop.resize((max(1, round(crop.width * scale)), max(1, round(crop.height * scale))), Image.LANCZOS)
    crop.thumbnail((2048, 2048), Image.LANCZOS)
    return crop


def combine(page: Document, other: Optional[Document], photo: Image.Image, zoom: Callable[[Image.Image, str], Document],
            found: list[Document]) -> None:
    """Improve `page` in place: compare it with the second read, and read its drawings again from close by."""
    theirs = [p for p in other.parts if p.box] if other else []
    mine = list(page.parts)
    if other:
        _compare_writing(mine, other.parts)
        _add_unseen(page, theirs)
    _add_unseen(page, found)  # found at first, but transcribed by nobody
    drawings = sorted((p for p in mine if p.type in DRAWN and p.box), key=lambda p: DRAWN.index(p.type))
    closer = {}
    with ThreadPoolExecutor(3) as pool:
        jobs = [(p, pool.submit(zoom, _zoomed(photo, p.box), p.type)) for p in drawings[:MAX_ZOOMS]]
        for p, job in jobs:
            try:
                closer[id(p)] = job.result()
            except ReaderError:
                pass  # the first reading stays
    for p in mine:
        if p.type in DRAWN:
            near = closer.get(id(p))
            _settle(p, near, _partner(p, theirs), bool(other), photo)
            if p.diagram and not p.is_empty():
                from_close = near and near.diagram and near.diagram.nodes
                seen = _crop(photo, p.box) if from_close else photo
                p.diagram = shapes(p.diagram, seen)
                ink.check(p, seen)


def _partner(part: Document, theirs: list[Document]) -> Optional[Document]:
    near = [t for t in theirs if part.box and t.type in (*DRAWN, "image") and overlap(part.box, t.box) > 0.3]
    return max(near, key=lambda t: (t.type == part.type, overlap(part.box, t.box)), default=None)


def _settle(part: Document, closer: Optional[Document], partner: Optional[Document], two_reads: bool,
            photo: Image.Image) -> None:
    """Keep the close-up when there is one, and highlight where it differs from an independent reading."""
    from paperos.checks import _compare

    unsure = False  # nobody confirms this part
    if partner and partner.type != part.type:  # the reads do not even agree on what this is
        partner, unsure = None, True
    if closer and closer.type == part.type and not closer.is_empty():
        if closer.table and part.table and partner and partner.table:
            _outvote(closer.table, part.table, partner.table)
        if closer.diagram:
            closer.diagram = _page_size(closer.diagram, part.box, photo)
        witness = next((w for w in (partner, part) if w and not w.is_empty()), None)
        if witness:
            best = _compare(closer, _in_crop(witness, part.box, closer.diagram))
        else:
            best, unsure = closer, True
    elif partner and not partner.is_empty() and not part.is_empty():
        best = _compare(part, partner)
    else:
        if two_reads:
            _doubt(part)
        return
    setattr(part, part.type, getattr(best, part.type))
    part.warnings = list(best.warnings)
    if unsure:
        _doubt(part)


def _outvote(closer: Table, *others: Table) -> None:
    """A close-up is sharper but not always right: words on which the two reads of the whole page agree are taken from them.
    Digits are not: there the close-up is the better witness. The cell stays highlighted, as one read saw something else."""
    from paperos.checks import DOUBTFUL, _same

    places = [{(r, c): cell for r, c, cell in t.placed()} for t in (closer, *others)]
    if not places[0].keys() == places[1].keys() == places[2].keys():
        return
    for spot, cell in places[0].items():
        a, b = places[1][spot], places[2][spot]
        if _same(a.text) == _same(b.text) != _same(cell.text) and isinstance(_same(cell.text), str):
            cell.text, cell.confidence = a.text, DOUBTFUL


def _page_size(d: Diagram, box: Box, photo: Image.Image) -> Diagram:
    """A close-up makes shapes large next to their text: bring them back to their size on the page."""
    scale = _padded(box).w * photo.width * 1000 / max(photo.size) / d.width
    nodes = [n.model_copy(update={"x": n.x * scale, "y": n.y * scale, "w": n.w * scale, "h": n.h * scale}) for n in d.nodes]
    return Diagram(width=d.width * scale, height=d.height * scale, nodes=nodes, edges=d.edges).tidy()


def _in_crop(part: Document, box: Box, crop: Optional[Diagram]) -> Document:
    """A diagram read from the whole page, in the coordinates of the close-up."""
    if not part.diagram:
        return part
    d, b = part.diagram, _padded(box)
    nodes = []
    for n in d.nodes:
        w, h = n.w / d.width / b.w * crop.width, n.h / d.height / b.h * crop.height
        cx, cy = (n.cx / d.width - b.x) / b.w, (n.cy / d.height - b.y) / b.h
        if 0 <= cx <= 1 and 0 <= cy <= 1:
            nodes.append(n.model_copy(update={"x": cx * crop.width - w / 2, "y": cy * crop.height - h / 2, "w": w, "h": h}))
    ids = {n.id for n in nodes}
    edges = [e for e in d.edges if e.source in ids and e.target in ids]
    return Document(type="diagram", diagram=Diagram(width=crop.width, height=crop.height, nodes=nodes, edges=edges))


def _compare_writing(mine: list[Document], theirs: list[Document]) -> None:
    """The reads may split text and equations differently: compare what each one found in the same place."""
    from paperos.checks import _compare_texts, _mark_equations

    blocks = [b for t in theirs if t.text for b in t.text.blocks]
    equations = [e for t in theirs if t.math for e in t.math.equations]
    for p in mine:
        here = [t for t in theirs if t.type == p.type and p.box and t.box and inside(t.box, p.box) > 0.5]
        if p.text:
            _compare_texts(p, Text(blocks=blocks))
            near = " ".join(b.text for t in here if t.text for b in t.text.blocks).casefold().split()
            words = " ".join(b.text for b in p.text.blocks).casefold().split()
            if len(near) > len(words) * 0.8 and SequenceMatcher(None, words, near, autojunk=False).ratio() < 0.75:
                _doubt(p)
        elif p.math:
            _mark_equations(p.math, equations)
            if sum(len(t.math.equations) for t in here if t.math) > len(p.math.equations):
                _doubt(p)


def _add_unseen(page: Document, theirs: list[Document]) -> None:
    """A region missing from the page goes in after the region that precedes it there."""
    seen = [p for p in page.parts if p.box]
    previous = None
    for t in theirs:
        if sum(inside(t.box, p.box) for p in seen) >= 0.4:
            previous = max(seen, key=lambda p: overlap(t.box, p.box))
            continue
        new = t.model_copy(deep=True)
        _doubt(new)  # only one of the reads saw it
        at = next((i for i, p in enumerate(page.parts) if p is previous), -1) + 1
        page.parts.insert(at, new)
        previous = new


def leave_out_unread(page: Document) -> None:
    """Sketches and regions nobody could read are not on the finished page. The review page says so: nothing is lost silently."""
    kept = [p for p in page.parts if not (p.type == "image" or p.is_empty() or _unreadable(p))]
    lost = len(page.parts) - len(kept)
    page.parts = kept
    if lost:
        page.warnings.append("One drawing could not be read and is not on the page." if lost == 1 else
                             f"{lost} drawings could not be read and are not on the page.")


def _unreadable(p: Document) -> bool:
    if p.diagram:  # a box or a circle alone says nothing; overlapping circles are a Venn diagram
        circles = sum(n.shape == "ellipse" for n in p.diagram.nodes)
        return not p.diagram.edges and circles < 2 and not any(n.text for n in p.diagram.nodes)
    if p.chart:
        return all(point.value is None for s in p.chart.series for point in s.points)
    if p.table:
        return not any(cell.text for row in p.table.rows for cell in row)
    return False


def _items(p: Document) -> list:
    """Everything in a part that can be highlighted."""
    if p.math:
        return p.math.equations
    if p.table:
        return [cell for row in p.table.rows for cell in row]
    if p.diagram:
        return [*p.diagram.nodes, *p.diagram.edges]
    if p.chart:
        return [point for s in p.chart.series for point in s.points]
    if p.code:
        return p.code.lines
    return p.text.blocks if p.text else []


def _doubt(p: Document) -> None:
    from paperos.checks import DOUBTFUL

    for item in _items(p):
        item.confidence = min(item.confidence, DOUBTFUL)
