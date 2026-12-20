"""Catch numbers that look right but are not: read twice, compare, and check the totals.

A model's own confidence is not enough: it reports 1.0 on digits it got wrong.
"""
import re
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from paperos.model import Document, Look, Table
from paperos.reader import Reader, ReaderError
from paperos.values import parse_value

DOUBTFUL = 0.5
_TOTAL = re.compile(r"\b(sub-?\s?total|total|sum)\b", re.I)


class CheckedReader:
    def __init__(self, first: Reader, second: Reader):
        self.first, self.second = first, second

    def look(self, image: Image.Image) -> Look:
        try:
            return self.first.look(image)
        except ReaderError:
            return self.second.look(image)

    def read(self, image: Image.Image, kind: str) -> Document:
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(r.read, image, kind) for r in (self.first, self.second)]
        docs, problem = [], None
        for job in jobs:
            try:
                docs.append(job.result())
            except ReaderError as e:
                problem = problem or e
        if not docs:
            raise problem
        best = docs[0]
        if len(docs) == 1:
            best.warnings.append("Only one of the two reads worked, so this result was not double-checked.")
        elif best.table and docs[1].table:
            best = _compare_tables(*docs)
        if best.table:
            wrong = check_totals(best.table)
            if wrong:
                _flag(best.table, wrong)
                best.warnings.append("Some numbers do not add up to their total. Check the highlighted cells.")
        return best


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


def _same(text: str):
    value = parse_value(text).value
    return re.sub(r"\s+", " ", value).casefold() if isinstance(value, str) else value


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
