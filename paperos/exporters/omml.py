"""LaTeX -> OMML, the equation format of Word and PowerPoint (through MathML)."""
from lxml import etree

from paperos.latex import to_mathml

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_NARY = set("∑∏∐∫∬∭∮⋃⋂⋁⋀")
_RELATIONS = set("=≠<>≤≥≈≡∼→⇒⇔,;")
_OPEN, _CLOSE = set("([{|⟨⌊⌈‖"), set(")]}|⟩⌋⌉‖")
_ACCENTS = {"^": "\u0302", "~": "\u0303", "\u02dc": "\u0303", "\u2192": "\u20d7", "\u02d9": "\u0307", "\u00a8": "\u0308",
            "\u02c7": "\u030c"}
_BARS = set("\u2015\u203e\u00af_\u0332\u2014")


def _el(tag, *children, **attributes):
    e = etree.Element(f"{{{M}}}{tag}", nsmap={"m": M})
    for key, value in attributes.items():
        e.set(f"{{{M}}}{key}", value)
    e.extend(children)
    return e


def to_omml(latex: str) -> etree._Element:
    root = etree.fromstring(to_mathml(latex).encode("utf-8"))
    return _el("oMath", *_row(list(root)))


def _name(e) -> str:
    return etree.QName(e).localname


def _text(e) -> str:
    return "".join(e.itertext()).strip()


def _run(text, plain=False, literal=False):
    r = _el("r")
    if literal:
        r.append(_el("rPr", _el("nor")))
    elif plain:
        r.append(_el("rPr", _el("sty", val="p")))
    t = _el("t")
    t.text = text
    if text != text.strip():
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    r.append(t)
    return r


def _is_op(e, chars) -> bool:
    return _name(e) in ("mo", "mi") and _text(e) in chars


def _nary_base(e):
    """The sum or integral sign of e.g. <munderover><mo>∑</mo>…, else None."""
    if _is_op(e, _NARY):
        return e
    if _name(e) in ("munderover", "msubsup", "munder", "mover", "msub", "msup") and _is_op(e[0], _NARY):
        return e[0]
    return None


def _row(items) -> list:
    out, i = [], 0
    while i < len(items):
        e = items[i]
        sign = _nary_base(e)
        if sign is not None:
            end = i + 1
            while end < len(items) and not _is_op(items[end], _RELATIONS):
                end += 1
            out.append(_nary(e, sign, items[i + 1:end]))
            i = end
            continue
        end = _fence_end(items, i)
        if end is not None:
            closing = _text(items[end]) if end < len(items) else ""
            out.append(_el("d", _el("dPr", _el("begChr", val=_text(e)), _el("endChr", val=closing)),
                           _el("e", *_row(items[i + 1:end]))))
            i = end + 1
            continue
        out.extend(_convert(e))
        i += 1
    return out


def _fence_end(items, i):
    """Index of the bracket closing a growing bracket at i (len(items) if it has no partner)."""
    e = items[i]
    if _name(e) != "mo" or _text(e) not in _OPEN:
        return None
    tall = e.get("form") == "prefix"
    if not tall and not (i + 1 < len(items) and _name(items[i + 1]) == "mtable"):
        return None
    depth = 0
    for j in range(i + 1, len(items)):
        if _name(items[j]) != "mo":
            continue
        if items[j].get("form") == "prefix":
            depth += 1
        elif _text(items[j]) in _CLOSE and (items[j].get("form") == "postfix" or not tall):
            if not depth:
                return j
            depth -= 1
    return len(items)


def _nary(e, sign, body):
    kind, parts = _name(e), {"sub": [], "sup": []}
    if kind in ("munderover", "msubsup"):
        parts = {"sub": _convert(e[1]), "sup": _convert(e[2])}
    elif kind in ("munder", "msub"):
        parts["sub"] = _convert(e[1])
    elif kind in ("mover", "msup"):
        parts["sup"] = _convert(e[1])
    place = "subSup" if _text(sign) in "∫∬∭∮" else "undOvr"
    pr = _el("naryPr", _el("chr", val=_text(sign)), _el("limLoc", val=place))
    for side in ("sub", "sup"):
        if not parts[side]:
            pr.append(_el(f"{side}Hide", val="1"))
    return _el("nary", pr, _el("sub", *parts["sub"]), _el("sup", *parts["sup"]), _el("e", *_row(body)))


def _convert(e) -> list:
    tag = _name(e)

    def box(name, child):
        return _el(name, *_convert(child))

    if tag in ("mrow", "mstyle", "mpadded", "math", "semantics", "mtd", "menclose", "merror"):
        return _row(list(e))
    if tag == "mi":
        return [_run(_text(e), plain=len(_text(e)) > 1 or e.get("mathvariant") == "normal")]
    if tag in ("mn", "mo"):
        return [_run(_text(e), plain=tag == "mo" and len(_text(e)) > 1)] if _text(e) else []
    if tag in ("mtext", "ms"):
        return [_run("".join(e.itertext()).replace("\u00a0", " "), literal=True)]
    if tag == "mspace":
        return [_run("\u2003")] if e.get("width", "").startswith(("1", "2")) else []
    if tag == "mfrac":
        pr = [_el("fPr", _el("type", val="noBar"))] if e.get("linethickness") in ("0", "0px", "0pt") else []
        return [_el("f", *pr, box("num", e[0]), box("den", e[1]))]
    if tag == "msup":
        return [_el("sSup", box("e", e[0]), box("sup", e[1]))]
    if tag == "msub":
        if _text(e[0]) in ("lim", "max", "min", "sup", "inf"):
            return [_el("limLow", box("e", e[0]), box("lim", e[1]))]
        return [_el("sSub", box("e", e[0]), box("sub", e[1]))]
    if tag == "msubsup":
        return [_el("sSubSup", box("e", e[0]), box("sub", e[1]), box("sup", e[2]))]
    if tag == "msqrt":
        return [_el("rad", _el("radPr", _el("degHide", val="1")), _el("deg"), _el("e", *_row(list(e))))]
    if tag == "mroot":
        return [_el("rad", box("deg", e[1]), box("e", e[0]))]
    if tag == "mover":
        mark = _text(e[1])
        if mark in _BARS:
            return [_el("bar", _el("barPr", _el("pos", val="top")), box("e", e[0]))]
        if mark in _ACCENTS:
            return [_el("acc", _el("accPr", _el("chr", val=_ACCENTS[mark])), box("e", e[0]))]
        return [_el("limUpp", box("e", e[0]), box("lim", e[1]))]
    if tag == "munder":
        if _text(e[1]) in _BARS:
            return [_el("bar", _el("barPr", _el("pos", val="bot")), box("e", e[0]))]
        return [_el("limLow", box("e", e[0]), box("lim", e[1]))]
    if tag == "munderover":
        return [_el("limUpp", _el("e", _el("limLow", box("e", e[0]), box("lim", e[1]))), box("lim", e[2]))]
    if tag == "mtable":
        return [_el("m", *(_el("mr", *(box("e", cell) for cell in row)) for row in e))]
    return _row(list(e)) if len(e) else ([_run(_text(e))] if _text(e) else [])
