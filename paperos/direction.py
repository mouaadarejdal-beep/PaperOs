"""Right to left (Arabic, Hebrew) or left to right. Worked out from the words, so that nothing has to be kept in the JSON.
The same rule is in static/direction.js."""
import re
import unicodedata

from paperos.model import Table

_MARKS = re.compile("[\u0640\u064b-\u0652\u0670]")  # stretched letters and vowel signs


def _strong(c: str) -> str:
    kind = unicodedata.bidirectional(c)
    return "R" if kind in ("R", "AL", "AN") else "L" if kind == "L" else ""


def has_rtl(text: str) -> bool:
    return any(_strong(c) == "R" for c in text)


def is_rtl(text: str) -> bool:
    """An Arabic sentence with a few French or English words in it is still Arabic."""
    kinds = [_strong(c) for c in text]
    return kinds.count("R") > 0.4 * (kinds.count("R") + kinds.count("L"))


def table_is_rtl(table: Table) -> bool:
    """The first column is then on the right."""
    return is_rtl(" ".join(cell.text for row in table.rows for cell in row))


def segments(text: str, rtl: bool) -> list[tuple[str, bool]]:
    """The text cut where the script changes: (piece, is it right to left). Spaces, digits and signs go with the words around
    them when those agree, otherwise with the direction of the whole line."""
    kinds = [_strong(c) for c in text]
    base = "R" if rtl else "L"
    opened, last = [], base
    for i, c in enumerate(text):  # both brackets of a pair go the same way: with "newton (N)" the last one stays behind the N
        if c in "([{":
            opened.append((i, last))
        elif c in ")]}" and opened:
            start, before = opened.pop()
            inside = set(kinds[start:i]) - {""}
            kinds[start] = kinds[i] = before if inside and base not in inside else base
        last = kinds[i] or last
    after, following = base, []
    for k in reversed(kinds):
        after = k or after
        following.append(after)
    following.reverse()
    out: list[tuple[str, bool]] = []
    before = base
    for c, k, next_ in zip(text, kinds, following):
        before = k or before
        side = (k or (before if before == next_ else base)) == "R"
        if out and out[-1][1] == side:
            out[-1] = (out[-1][0] + c, side)
        else:
            out.append((c, side))
    return out


def without_marks(text: str) -> str:
    """Vowel signs are optional in Arabic, so two reads that differ only there agree."""
    return _MARKS.sub("", text)


def drawn(text: str) -> str:
    """For canvases that put letters one after the other from the left: Arabic letters joined and in the order of the eye."""
    if not has_rtl(text):
        return text
    from arabic_reshaper import reshape
    from bidi import get_display

    return get_display(reshape(text), base_dir="R" if is_rtl(text) else "L")
