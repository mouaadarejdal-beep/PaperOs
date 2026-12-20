"""Small helpers around LaTeX formulas."""
import re

_WRAPPERS = [r"\$\$(.*)\$\$", r"\$(.*)\$", r"\\\[(.*)\\\]", r"\\\((.*)\\\)",
             r"\\begin\{(?:equation|displaymath|math)\*?\}(.*)\\end\{(?:equation|displaymath|math)\*?\}"]
# Commands that read files, run programs, define macros or add links have no place in a formula.
_UNSAFE = re.compile(r"\\(?:(?:input|include\w*|openin|openout|read|write|immediate|csname|catcode|def|edef|gdef|xdef|let|"
                     r"newcommand|renewcommand|usepackage|documentclass|special|href|url|directlua)(?![a-zA-Z])|end\{document\})")


def clean_latex(text: str) -> str:
    text = text.strip()
    for wrapper in _WRAPPERS:
        match = re.fullmatch(wrapper, text, re.S)
        if match:
            return clean_latex(match.group(1))
    return text


def problem_with(latex: str) -> str:
    """Why this formula cannot be used, or an empty string."""
    unsafe = _UNSAFE.search(latex)
    if unsafe:
        return f"{unsafe.group(0)} is not allowed in an equation"
    try:
        to_mathml(latex)
    except Exception:  # the converter raises many unrelated types on bad input
        return "it is not valid LaTeX"
    return ""


def to_mathml(latex: str) -> str:
    from latex2mathml.converter import convert

    return convert(latex, display="block")


def canonical(latex: str) -> str:
    """Same string for formulas that only differ in how they are typed."""
    s = clean_latex(latex)
    s = re.sub(r"\\(?:left|right)\s*([<>])", lambda m: r"\langle " if m[1] == "<" else r"\rangle ", s)  # LaTeX's shorthand
    s = re.sub(r"\\(left|right|[bB]igg?[lrm]?)(?![a-zA-Z])", "", s)
    s = re.sub(r"\\(quad|qquad|displaystyle|limits)(?![a-zA-Z])|\\[,;:! ]|~", " ", s)
    s = re.sub(r"\\[dt]frac(?![a-zA-Z])", r"\\frac", s)
    s = re.sub(r"\\(mid|vert|lvert|rvert)(?![a-zA-Z])", "|", s)
    s = re.sub(r"\\ket\{((?:[^{}]|\{[^{}]*\})*)\}", r"|\1\\rangle ", s)
    s = re.sub(r"\\(?:mathrm|mathit|operatorname)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"(\\[a-zA-Z]+)\s+(?=[a-zA-Z])", "\\1\0", s)  # "\pi r" needs its separator
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"([_^])\{(\\[a-zA-Z]+|[^\\])\}", r"\1\2", s)  # x^{2} is x^2
    return s.rstrip(".,").replace("\0", " ")
