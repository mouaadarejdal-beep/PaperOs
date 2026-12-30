"""Pages that a person corrected and agreed to keep: the photo and the right answer make a test case.

They are saved only on the computer that runs PaperOS, in corrections/ (never in git), and only after a yes for that page.
`python -m paperos measure` reads them again and says how much is right, so that a change can be judged by numbers."""
import csv
import math
import os
import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Optional
from uuid import uuid4

from PIL import Image

from paperos.cleanup import load
from paperos.model import UNSURE_BELOW, Document

MOST = 500  # pages


def folder() -> Path:
    return Path(os.environ.get("PAPEROS_CORRECTIONS") or Path(__file__).resolve().parent.parent / "corrections")


def possible() -> bool:
    """A hosted app (Vercel) has no disk of its own to keep anything on."""
    return not os.environ.get("VERCEL") and len(cases()) < MOST


def cases() -> list[Path]:
    return sorted(p.parent for p in folder().glob("*/expected.json"))


def keep(photo: Image.Image, read: Document, expected: Document) -> Path:
    place = folder() / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"
    place.mkdir(parents=True)
    try:
        load(photo).save(place / "photo.jpg", quality=95)  # a fresh file: without the place and time the phone wrote in it
        (place / "read.json").write_text(read.model_dump_json(), "utf-8")
        (place / "expected.json").write_text(expected.model_dump_json(), "utf-8")
    except BaseException:
        shutil.rmtree(place, ignore_errors=True)
        raise
    return place

# ---------------------------------------------------------------- how much is right


class Score(NamedTuple):
    right: int
    expected: int
    read: int
    silent: int  # wrong and not highlighted: the mistakes nobody is warned about

    @property
    def share(self) -> float:
        """1 when everything on the page was read and nothing was made up."""
        return 2 * self.right / (self.expected + self.read) if self.expected + self.read else 1.0


def _facts(doc: Document) -> list[tuple[tuple, bool]]:
    """What a page says, as things that are right or wrong: words, cells, equations, points, lines, shapes and arrows.
    Each with whether it is highlighted."""
    from paperos.checks import _code_line, _same
    from paperos.latex import canonical

    out = []

    def add(confidence: float, *fact) -> None:
        out.append((fact, confidence < UNSURE_BELOW))

    for part in doc.parts if doc.type == "mixed" else [doc]:
        if part.show == "photo":
            continue
        for b in part.text.blocks if part.text else []:
            for word in re.findall(r"\w+|[^\w\s]", str(_same(b.text))):
                add(b.confidence, "word", word)
        for r, c, cell in part.table.placed() if part.table else []:
            if cell.text.strip():
                add(cell.confidence, "cell", r, c, _same(cell.text))
        for e in part.math.equations if part.math else []:
            add(e.confidence, "equation", canonical(e.latex))
        for k, s in enumerate(part.chart.series if part.chart else []):
            for name, p in zip(part.chart.categories, s.points):
                if p.value is not None:
                    add(p.confidence, "point", k, _same(name), p.value)
        for line in part.code.lines if part.code else []:
            if line.text.strip():
                add(line.confidence, "line", _code_line(line.text))
        if part.diagram:
            names = {n.id: _same(n.text) for n in part.diagram.nodes}
            for n in part.diagram.nodes:
                add(n.confidence, "shape", _same(n.text))
            for e in part.diagram.edges:
                ends = (names.get(e.source), names.get(e.target))
                add(e.confidence, "arrow", ends if e.arrow == "forward" else tuple(sorted(map(str, ends))), e.arrow, _same(e.label))
    return out


def _agree(a: tuple, b: tuple) -> bool:
    if a[0] == b[0] == "point":  # read off a drawing: 5% is as good as it gets
        return a[1:3] == b[1:3] and math.isclose(a[3], b[3], rel_tol=0.05)
    return a == b


def score(read: Document, expected: Document) -> Score:
    wanted, got = [f for f, _ in _facts(expected)], _facts(read)
    left, right, silent = Counter(wanted), 0, 0
    for fact, flagged in got:
        match = fact if left[fact] > 0 else next((w for w in left if left[w] > 0 and _agree(w, fact)), None)
        if match is not None:
            left[match] -= 1
            right += 1
        elif not flagged:
            silent += 1
    return Score(right, len(wanted), len(got), silent)


def _load(path: Path) -> Document:
    return Document.model_validate_json(path.read_text("utf-8"))


def measure(say=print) -> Optional[float]:
    """Read every kept page again. Returns the share that is right, or None when nothing could be read."""
    from paperos.pipeline import read_photo
    from paperos.reader import ReaderError

    if not cases():
        say("No corrected pages yet. Fix a page in the app, download it, and choose to keep it as a test.")
        return None
    rows = []
    for case in cases():
        expected = _load(case / "expected.json")
        before = score(_load(case / "read.json"), expected)
        try:
            _, doc = read_photo(case / "photo.jpg", expected.type)
        except ReaderError as e:
            say(f"{case.name}  not read: {e}")
            continue
        now = score(doc, expected)
        rows.append((expected.type, before, now))
        say(f"{case.name}  {expected.type:8} {before.share:4.0%} -> {now.share:4.0%}   wrong without a warning: {before.silent} -> {now.silent}")
    if not rows:
        return None
    share, was = (sum(r[k].share for r in rows) / len(rows) for k in (2, 1))
    silent = sum(r[2].silent for r in rows)
    say(f"{len(rows)} pages: {share:.1%} right ({was:.1%} when they were corrected), {silent} mistakes without a warning")
    history = folder() / "scores.csv"
    new = not history.exists()
    with open(history, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if new:
            writer.writerow(["date", "pages", "right", "right when corrected", "mistakes without a warning"])
        writer.writerow([f"{datetime.now():%Y-%m-%d %H:%M}", len(rows), f"{share:.4f}", f"{was:.4f}", silent])
    return share
