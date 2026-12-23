"""Where the parts of a mixed page sit: overlap of boxes, and which parts stand side by side."""
from paperos.model import Box, Document

Row = list[tuple[float, list[Document]]]  # columns from left to right: relative width, parts from top to bottom


def _shared(a0, a1, b0, b1) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _across(a: Box, b: Box) -> float:
    """How much of the narrower box is above or below the other one, 0 to 1."""
    return _shared(a.x, a.x + a.w, b.x, b.x + b.w) / min(a.w, b.w)


def _down(a: Box, b: Box) -> float:
    return _shared(a.y, a.y + a.h, b.y, b.y + b.h) / min(a.h, b.h)


def inside(a: Box, b: Box) -> float:
    """Share of `a` covered by `b`."""
    return _shared(a.x, a.x + a.w, b.x, b.x + b.w) * _shared(a.y, a.y + a.h, b.y, b.y + b.h) / (a.w * a.h)


def overlap(a: Box, b: Box) -> float:
    both = inside(a, b) * a.w * a.h
    return both / (a.w * a.h + b.w * b.h - both)


def layout(parts: list[Document]) -> list[Row]:
    """Parts next to each other on paper share a row. Without boxes, or once moved by the user, parts follow each other."""
    rows, i = [], 0
    while i < len(parts):
        end = k = i
        end += 1
        while k < end:  # grow the row until none of its parts has a neighbour further on
            j = end
            while j < len(parts) and parts[j].page == parts[i].page and _free(parts[j]) and _free(parts[k]):
                if _side_by_side(parts[k], parts[j]):
                    end = j + 1
                j += 1
            k += 1
        columns = _columns(parts[i:end]) if end > i + 1 else [parts[i:end]]
        if 2 <= len(columns) <= 3:
            widths = [max(p.box.x + p.box.w for p in c) - min(p.box.x for p in c) for c in columns]
            shares = [max(0.25, w / sum(widths)) for w in widths]
            rows.append([(s / sum(shares), c) for s, c in zip(shares, columns)])
        else:
            rows += [[(1.0, [p])] for p in parts[i:end]]
        i = end
    return rows


def _free(p: Document) -> bool:
    return bool(p.box) and p.beside


def _side_by_side(a: Document, b: Document) -> bool:
    return _down(a.box, b.box) >= 0.5 and _across(a.box, b.box) <= 0.35


def _columns(parts: list[Document]) -> list[list[Document]]:
    """Cut where the centres are furthest apart, unless that would put overlapping regions next to each other."""
    if not any(_side_by_side(a, b) for a in parts for b in parts if a is not b):
        return [parts]

    def centre(p):
        return p.box.x + p.box.w / 2

    across = sorted(parts, key=centre)
    cut = max(range(1, len(across)), key=lambda i: centre(across[i]) - centre(across[i - 1]))
    left, right = ([p for p in parts if any(p is q for q in side)] for side in (across[:cut], across[cut:]))
    if any(_down(a.box, b.box) > 0.5 and _across(a.box, b.box) > 0.35 for a in left for b in right):
        return [parts]
    return _columns(left) + _columns(right)
