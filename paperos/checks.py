"""Catch numbers that look right but are not: read twice, compare, and check the totals.

A model's own confidence is not enough: it reports 1.0 on digits it got wrong.
"""
import math
import re
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from typing import Optional

from PIL import Image

from paperos import ink
from paperos.direction import without_marks
from paperos.latex import canonical
from paperos.model import LANGUAGES, Chart, Code, Diagram, Document, Look, Math, Node, Table, Text
from paperos.reader import Reader, ReaderError
from paperos.measure import shapes
from paperos.regions import combine, leave_out_unread
from paperos.syntax import describe, find_problem
from paperos.values import parse_value

DOUBTFUL = 0.5
_TOTAL = re.compile(r"\b(sub-?\s?total|sous-?\s?total|total|totaux|sum|somme|\u0627\u0644\u0645\u062c\u0645\u0648\u0639|\u0645\u062c\u0645\u0648\u0639|\u0627\u0644\u0625\u062c\u0645\u0627\u0644\u064a|\u0627\u0644\u0627\u062c\u0645\u0627\u0644\u064a)\b", re.I)


class CheckedReader:
    def __init__(self, first: Reader, second: Reader):
        self.first, self.second = first, second

    def look(self, image: Image.Image) -> Look:
        try:
            return self.first.look(image)
        except ReaderError:
            return self.second.look(image)

    def _find(self, image: Image.Image) -> list[Document]:
        for reader in (self.first, self.second):
            try:
                return reader.find(image) if hasattr(reader, "find") else []
            except ReaderError:
                pass
        return []  # the two reads also say where things are, only less precisely

    def drawings(self, image: Image.Image) -> int:
        """How many separate drawings are on the page."""
        return sum(f.type in ("diagram", "chart", "image") for f in self._find(image))

    def read(self, image: Image.Image, kind: str, detail: Optional[Image.Image] = None) -> Document:
        """`detail` is a sharper copy of the image, to zoom in on the regions of a mixed page."""
        found = self._find(image) if kind == "mixed" else []
        with ThreadPoolExecutor(2) as pool:
            jobs = [(r, pool.submit(r.read, image, kind, *([found] if found else []))) for r in (self.first, self.second)]
        answers, problem = [], None
        for reader, job in jobs:
            try:
                answers.append((getattr(reader, "rank", 0), job.result(), reader))
            except ReaderError as e:
                problem = problem or e
        # When the reads differ, the one from the better model is kept (and the difference highlighted).
        answers.sort(key=lambda a: a[0])
        docs = [doc for _, doc, _ in answers]
        if not docs:
            raise problem
        best = docs[0]
        if len(docs) == 1:
            best.warnings.append("Only one of the two reads worked, so this result was not double-checked.")
        else:
            models = {getattr(r, "used", None) for r in (self.first, self.second)}
            if len(models) == 1 and None not in models:
                for doc in docs:
                    doc.warnings.append("One of the two models was busy, so the same one read the photo twice. "
                                        "Check this result more carefully.")
        in_regions = best.type == "mixed" and any(p.box for p in best.parts)
        if in_regions:
            reader = answers[0][2]
            combine(best, docs[1] if len(docs) > 1 else None, detail or image, getattr(reader, "zoom", reader.read), found)
        elif len(docs) > 1:
            best = _compare(*docs)
        if best.diagram:
            best.diagram = shapes(best.diagram, image)
            ink.check(best, image)
        for part in best.parts or [best]:
            wrong = check_totals(part.table) if part.table else None
            if wrong:
                _flag(part.table, wrong)
                part.warnings.append("Some numbers do not add up to their total. Check the highlighted cells.")
            if part.code:
                check_code(part)
        for part in best.parts:  # the page shows its warnings in one place
            best.warnings += [w for w in part.warnings if w not in best.warnings]
            part.warnings = []
        if in_regions:
            leave_out_unread(best)
        return best


def _compare(best: Document, other: Document) -> Document:
    if best.type == other.type == "mixed":
        _compare_pages(best, other)
    elif best.table and other.table:
        best = _compare_tables(best, other)
    elif best.diagram and other.diagram:
        _compare_diagrams(best, other.diagram)
    elif best.math and other.math:
        _compare_math(best, other.math)
    elif best.chart and other.chart:
        _compare_charts(best, other.chart)
    elif best.text and other.text:
        _compare_texts(best, other.text)
    elif best.code and other.code:
        _compare_code(best, other.code)
    return best


_PLURAL = {"table": "tables", "diagram": "diagrams", "chart": "charts", "math": "equations", "text": "paragraphs",
           "code": "programs"}


def _compare_pages(page: Document, other: Document) -> None:
    """The reads may split the same page differently, so writing is compared as a whole and the rest in order."""
    def of(doc, kind):
        return [p for p in doc.parts if p.type == kind]

    def differ(kind):
        page.warnings.append(f"The two reads found a different number of {_PLURAL[kind]}. Check that none is missing.")

    equations = [e for p in of(other, "math") for e in p.math.equations]
    for p in of(page, "math"):
        _mark_equations(p.math, equations)
    if sum(len(p.math.equations) for p in of(page, "math")) != len(equations):
        differ("math")
    blocks = [b for p in of(other, "text") for b in p.text.blocks]
    for p in of(page, "text"):
        _compare_texts(p, Text(blocks=blocks))
    if bool(of(page, "text")) != bool(blocks):
        differ("text")
    for kind in ("table", "diagram", "chart", "code"):
        mine, theirs = of(page, kind), of(other, kind)
        for a, b in zip(mine, theirs):
            page.parts[next(i for i, p in enumerate(page.parts) if p is a)] = _compare(a, b)
        if len(mine) != len(theirs):
            differ(kind)


def _compare_tables(a: Document, b: Document) -> Document:
    if len(check_totals(b.table)) < len(check_totals(a.table)):
        a, b = b, a
    ga, gb = a.table.grid(), b.table.grid()
    if [len(r) for r in ga] != [len(r) for r in gb]:
        _flag(a.table, {(r, c) for r, c, _ in a.table.placed()})
        a.warnings.append("The two reads found a different number of rows or columns. Check the whole table.")
        return a
    _flag(a.table, {(r, c) for r, row in enumerate(ga) for c, text in enumerate(row)
                    if _same(text) != _same(gb[r][c])})
    return a


def _compare_charts(doc: Document, other: Chart) -> None:
    mine = doc.chart
    blank = len(mine.categories) == len(other.categories) and not (any(mine.categories) and any(other.categories))
    # Bars without names on paper: one read leaves them blank, the other numbers them.
    if (not blank and [_same(c) for c in mine.categories] != [_same(c) for c in other.categories]) or len(mine.series) != len(other.series):
        for s in mine.series:
            for p in s.points:
                p.confidence = DOUBTFUL
        doc.warnings.append("The two reads found different categories or series. Check the whole chart.")
        return
    for a, b in zip(mine.series, other.series):
        for p, q in zip(a.points, b.points):
            if (p.value is None) != (q.value is None) or (p.value is not None and not math.isclose(p.value, q.value, rel_tol=0.05)):
                p.confidence = DOUBTFUL


def _compare_texts(doc: Document, other: Text) -> None:
    seen = {_same(b.text) for b in other.blocks}
    everything = " ".join(str(_same(b.text)) for b in other.blocks)  # the reads may split paragraphs differently
    for b in doc.text.blocks:
        if _same(b.text) not in seen and str(_same(b.text)) not in everything:
            b.confidence = DOUBTFUL


def _code_line(text: str) -> tuple[int, str]:
    """Indentation counts (it is part of Python), spaces between words do not: handwriting rarely shows them clearly."""
    text = text.expandtabs(4).rstrip()
    return len(text) - len(text.lstrip()), re.sub(r"\s+", "", text)


def _compare_code(doc: Document, other: Code) -> None:
    """Lines of `doc` that the other read does not have, in the same order, are highlighted."""
    mine, theirs = [_code_line(x.text) for x in doc.code.lines], [_code_line(x.text) for x in other.lines]
    agreed = set()
    for block in SequenceMatcher(None, mine, theirs, autojunk=False).get_matching_blocks():
        agreed.update(range(block.a, block.a + block.size))
    for i, line in enumerate(doc.code.lines):
        if i not in agreed and line.text.strip():
            line.confidence = DOUBTFUL
    if doc.code.language != other.language:
        names = " or ".join(LANGUAGES[x][0] for x in (doc.code.language, other.language))
        doc.warnings.append(f"The two reads disagree on the language ({names}). Check it above the code.")


def check_code(part: Document) -> None:
    """Highlight the first line that cannot be right as written. It is never fixed: the mistake may be on the paper."""
    problem = find_problem(part.code)
    if problem and 1 <= problem.line <= len(part.code.lines):
        part.code.lines[problem.line - 1].confidence = min(part.code.lines[problem.line - 1].confidence, DOUBTFUL)
        part.warnings.append(describe(problem))


def _mark_equations(mine: Math, others: list) -> None:
    seen = [canonical(e.latex) for e in others]
    for e in mine.equations:
        if canonical(e.latex) not in seen:
            e.confidence = DOUBTFUL


def _compare_math(doc: Document, other: Math) -> None:
    _mark_equations(doc.math, other.equations)
    if len(doc.math.equations) != len(other.equations):
        doc.warnings.append("The two reads found a different number of equations. Check that none is missing.")


def _compare_diagrams(doc: Document, other: Diagram) -> None:
    """Flag shapes and arrows of `doc` that the second read does not confirm."""
    mine = doc.diagram
    pairs = sorted(((_distance(mine, a, other, b), i, j) for i, a in enumerate(mine.nodes)
                    for j, b in enumerate(other.nodes)), key=lambda p: p[0])
    partner: dict[int, int] = {}  # other -> mine
    for cost, i, j in pairs:
        if cost < 0.45 and j not in partner and i not in partner.values():
            partner[j] = i
    for i, node in enumerate(mine.nodes):
        j = next((j for j, k in partner.items() if k == i), None)
        if j is None or _same(node.text) != _same(other.nodes[j].text):
            node.confidence = DOUBTFUL
    ids = {other.nodes[j].id: mine.nodes[i].id for j, i in partner.items()}
    zoom = mine.width / other.width
    added = set()
    for j, n in enumerate(other.nodes):
        if j not in partner:  # a shape only one read saw: better shown and highlighted than lost
            ids[n.id] = f"second-{n.id}"
            added.add(ids[n.id])
            mine.nodes.append(n.model_copy(update={"id": ids[n.id], "confidence": DOUBTFUL, "x": n.x * zoom,
                                                   "y": n.y * zoom, "w": n.w * zoom, "h": n.h * zoom}))
    seen = {_key(ids.get(e.source), ids.get(e.target), e): e for e in other.edges}
    known = set()
    for e in other.edges:
        source, target = ids.get(e.source), ids.get(e.target)
        if source and target and {source, target} & added:
            mine.edges.append(e.model_copy(update={"source": source, "target": target}))
            known.add(_key(source, target, e))
    for e in mine.edges:
        if {e.source, e.target} & added:
            e.confidence = DOUBTFUL
            continue
        key = _key(e.source, e.target, e)
        known.add(key)
        if key not in seen or _same(seen[key].label) != _same(e.label):
            e.confidence = DOUBTFUL
    names = {n.id: n.text or n.shape for n in mine.nodes}
    for key, e in seen.items():
        source, target = ids.get(e.source), ids.get(e.target)
        if key in known or not source or not target:
            continue
        if not any({m.source, m.target} == {source, target} for m in mine.edges):
            mine.edges.append(e.model_copy(update={"source": source, "target": target, "confidence": DOUBTFUL}))
        else:  # both saw the line but not the same arrowheads
            doc.warnings.append(f'Check the arrow between "{names[source]}" and "{names[target]}": the two reads disagree about it.')


def _key(source, target, edge):
    ends = (source, target) if edge.arrow == "forward" else tuple(sorted((str(source), str(target))))
    return (*ends, edge.arrow)


def _distance(da: Diagram, a: Node, db: Diagram, b: Node) -> float:
    far = math.hypot(a.cx / da.width - b.cx / db.width, a.cy / da.height - b.cy / db.height)
    # "Data sience" and "Data science" are one shape that was spelled twice, not two shapes.
    alike = SequenceMatcher(None, str(_same(a.text) or ""), str(_same(b.text) or "")).ratio() if a.text or b.text else 1.0
    return far + 0.3 * (1 - alike)


def _same(text: str):
    value = parse_value(text).value
    return re.sub(r"\s+", " ", without_marks(value)).casefold() if isinstance(value, str) else value


def _flag(table: Table, where: set) -> None:
    for r, c, cell in table.placed():
        if (r, c) in where:
            cell.confidence = min(cell.confidence, DOUBTFUL)


def check_totals(table: Table) -> set:
    """Cells of every row or column whose last, labelled total differs from the sum before it."""
    grid = table.grid()
    if len(grid) < 2 or len(grid[0]) < 2:
        return set()
    values = [[parse_value(t).value for t in row] for row in grid]
    bad = set()
    if _TOTAL.search(grid[0][-1]):
        for r in range(1, len(grid)):
            bad |= _mismatch([(r, c) for c in range(1, len(grid[0]))], values)
    if _TOTAL.search(grid[-1][0]):
        for c in range(1, len(grid[0])):
            bad |= _mismatch([(r, c) for r in range(1, len(grid))], values)
    return bad


def _mismatch(cells: list, values: list) -> set:
    numbers = [p for p in cells if isinstance(values[p[0]][p[1]], (int, float))]
    if len(numbers) < 3 or numbers[-1] != cells[-1]:
        return set()
    *parts, total = [values[r][c] for r, c in numbers]
    return set() if abs(sum(parts) - total) < 0.011 else set(numbers)
