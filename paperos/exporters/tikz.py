"""The LaTeX side of a mixed page: text, tables, drawings (TikZ) and charts (pgfplots), all in one file."""
from itertools import groupby

from paperos.direction import has_rtl, is_rtl, segments, table_is_rtl
from paperos.exporters import chart as charts
from paperos.exporters import diagram as diagrams
from paperos.exporters.text import HEADING
from paperos.model import Block, Chart, Diagram, Table, Text

_ESCAPES = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$", "&": r"\&", "#": r"\#", "%": r"\%", "_": r"\_",
            "^": r"\textasciicircum{}", "~": r"\textasciitilde{}", "<": r"\textless{}", ">": r"\textgreater{}", "|": r"\textbar{}",
            '"': r"\textquotedbl{}", "[": "{[}", "]": "{]}"}
_SYMBOLS = dict(zip("αβγδεζηθικλμνξπρσςτυφχψωΓΔΘΛΞΠΣΦΨΩ", (
    "alpha beta gamma delta varepsilon zeta eta theta iota kappa lambda mu nu xi pi rho sigma varsigma tau upsilon varphi chi psi "
    "omega Gamma Delta Theta Lambda Xi Pi Sigma Phi Psi Omega").split()))
_SYMBOLS |= {"→": "rightarrow", "←": "leftarrow", "↔": "leftrightarrow", "⇒": "Rightarrow", "⇔": "Leftrightarrow", "↑": "uparrow",
             "↓": "downarrow", "≤": "leq", "≥": "geq", "≠": "neq", "≈": "approx", "≡": "equiv", "∞": "infty", "∈": "in", "∉": "notin",
             "∀": "forall", "∃": "exists", "∂": "partial", "∇": "nabla", "∫": "int", "∬": "iint", "∑": "sum", "∏": "prod",
             "√": "surd", "∝": "propto", "∪": "cup", "∩": "cap", "⊂": "subset", "∅": "emptyset", "−": "textminus", "⋅": "cdot",
             "✓": "checkmark", "★": "star", "∴": "therefore"}
_LATIN = {chr(c) for c in range(0xA1, 0x180)} - {"\u00ad"} | set("–—‘’“”„…•€")

_PREAMBLE = r"""\documentclass[11pt]{article}
\usepackage[a4paper,MARGINS]{geometry}
\usepackage{pdflscape}
\usepackage{iftex}
\ifPDFTeX
  \usepackage[T1]{fontenc}
  \usepackage[utf8]{inputenc}
  \usepackage{textcomp}
  \usepackage{lmodern}
\else
  \usepackage{fontspec}
\fi
\usepackage{amsmath,amssymb}
\usepackage{multirow}
\usepackage{graphicx}
\usepackage{tikz,pgfplots}
\pgfplotsset{compat=1.16}
\usepackage{listings,xcolor}
\lstset{basicstyle=\ttfamily\small, columns=fullflexible, keepspaces=true, breaklines=true, showstringspaces=false,
  keywordstyle=\color{blue!70!black}\bfseries, commentstyle=\color{green!45!black}\itshape, stringstyle=\color{red!60!black},
  frame=single, rulecolor=\color{black!20}, backgroundcolor=\color{black!3}}
\setlength{\parindent}{0pt}
\setlength{\parskip}{6pt}
ARABIC\begin{document}

"""


# Right-to-left text needs XeLaTeX. Amiri is on Overleaf and in TeX Live; the others are on Windows and Mac computers.
_ARABIC = r"""\usepackage{polyglossia}
\setmainlanguage{english}
\setotherlanguage{arabic}
\IfFontExistsTF{Amiri}{\newfontfamily\arabicfont[Script=Arabic]{Amiri}}{%
  \IfFontExistsTF{Arial}{\newfontfamily\arabicfont[Script=Arabic]{Arial}}{\newfontfamily\arabicfont[Script=Arabic]{FreeSerif}}}
\let\arabicfontsf\arabicfont
\let\arabicfonttt\arabicfont
"""


def _in_arabic(body: str) -> str:
    return f"\\begin{{Arabic}}\n{body}\n\\end{{Arabic}}"


def document(body: str, margins: str = "margin=2.5cm", exact: bool = False) -> str:
    special = any(ord(c) > 127 and c not in _LATIN for c in body)
    arabic = has_rtl(body)
    note = "% !TEX program = xelatex\n% This page has Arabic. Compile it with XeLaTeX.\n" if arabic else "% This page has characters that pdfLaTeX cannot print. Compile it with XeLaTeX or LuaLaTeX.\n" if special else ""
    body = "\\pagestyle{empty}\\setlength{\\parskip}{0pt}\n" + body if exact else body
    preamble = _PREAMBLE.replace("MARGINS", margins).replace("ARABIC", _ARABIC if arabic else "")
    return f"{note}{preamble}{body}\n\n\\end{{document}}\n"


def _tex(s: str, keep_edges: bool = False, rtl: bool = False) -> str:
    """`rtl`: the words around it run from right to left."""
    def one(c):
        if c in _SYMBOLS:
            return f"\\{_SYMBOLS[c]}{{}}" if _SYMBOLS[c].startswith("text") else f"$\\{_SYMBOLS[c]}$"
        return _ESCAPES.get(c, c)
    s = " ".join(s.split()) if not keep_edges else (" " if s[:1].isspace() else "") + " ".join(s.split()) + (
        " " if s[-1:].isspace() and s.strip() else "")
    if not rtl and not has_rtl(s):
        return "".join(map(one, s))
    out = []
    for piece, arabic in segments(s, rtl):
        words = "".join(map(one, piece))
        core = words.strip()
        out.append(words if arabic == rtl or not core else words.replace(core, f"\\{'textarabic' if arabic else 'textenglish'}{{{core}}}", 1))
    return "".join(out)


_FAMILY = {"serif": "\\rmfamily", "sans": "\\sffamily", "mono": "\\ttfamily", "hand": "\\sffamily\\itshape"}


def _runs(block: Block) -> str:
    rtl = is_rtl(block.text)
    if not block.runs:
        return _tex(block.text, rtl=rtl)
    out = []
    for r in block.pieces():
        body = _tex(r.text, keep_edges=True, rtl=rtl)
        if not body.strip():
            out.append(body)
            continue
        lead, core, tail = body[:len(body) - len(body.lstrip())], body.strip(), body[len(body.rstrip()):]
        for on, command in ((r.bold, "textbf"), (r.italic, "textit"), (r.underline, "underline")):
            if on:
                core = f"\\{command}{{{core}}}"
        if r.color:
            core = f"\\textcolor[HTML]{{{r.color[1:].upper()}}}{{{core}}}"
        if r.font or r.size:
            size = f"\\fontsize{{{r.size}}}{{{r.size * 1.2:.0f}}}\\selectfont " if r.size else ""
            core = f"{{{_FAMILY[r.font] + ' ' if r.font else ''}{size}{core}}}"
        out.append(lead + core + tail)
    return "".join(out).strip()


def picture(name: str, share: float, note: str) -> str:
    caption = f"\\textit{{{_tex(note)}}}\\\\[4pt]\n" if note else ""
    return f"\\begin{{center}}\n{caption}\\includegraphics[width={share:.2f}\\linewidth]{{{name}}}\n\\end{{center}}"


def side_by_side(columns: list[tuple[float, str]]) -> str:
    boxes = [f"\\begin{{minipage}}[t]{{{share * 0.96:.3f}\\linewidth}}\n{body}\n\\end{{minipage}}" for share, body in columns]
    return "\\hfill\n".join(boxes)


def column(before: float, width: float, body: str) -> str:
    """One column of a line, in mm. Its top is at the top of the line."""
    return f"\\hspace*{{{before:.1f}mm}}\\begin{{minipage}}[t]{{{width:.1f}mm}}\\vspace{{0pt}}\n{body}\n\\end{{minipage}}"


def sized(body: str, width: float, size: float) -> str:
    return (f"\\begin{{minipage}}{{{width:.1f}mm}}\\setlength{{\\parskip}}{{{size * 0.3:.1f}pt}}"
            f"\\fontsize{{{size:.1f}}}{{{size * 1.25:.1f}}}\\selectfont\n{body}\n\\end{{minipage}}\\par")


def text(t: Text, size: float = 0, listed=()) -> str:
    """`listed`: the headings (by identity) that go in the table of contents."""
    out = []
    for (kind, rtl), blocks in groupby(t.blocks, lambda b: (b.kind, is_rtl(b.text))):
        blocks, start = list(blocks), len(out)
        lines = [_runs(b) for b in blocks]
        if kind == "heading" and listed:
            out += [f"\\section*{{{x}}}" + (f"\\addcontentsline{{toc}}{{section}}{{{x}}}" if id(b) in listed else "")
                    for x, b in zip(lines, blocks)]
        elif kind == "heading":
            out += [f"{{\\fontsize{{{size * HEADING:.1f}}}{{{size * HEADING * 1.2:.1f}}}\\selectfont\\bfseries {x}\\par}}" if size
                    else f"\\section*{{{x}}}" for x in lines]
        elif kind == "paragraph":
            out += lines
        else:
            name = "itemize" if kind == "bullet" else "enumerate"
            tight = [r"\setlength{\itemsep}{0pt}\setlength{\topsep}{0pt}\setlength{\parskip}{0pt}"] if size else []
            out.append("\n".join([f"\\begin{{{name}}}", *tight, *(f"  \\item {x}" for x in lines), f"\\end{{{name}}}"]))
        if rtl:
            out[start:] = [_in_arabic("\n\n".join(out[start:]))]
    return "\n\n".join(out)


def table(t: Table, wide: float = 0, tall: float = 0, size: float = 0, shares=()) -> str:
    """`wide`, `tall` and `size` in points, when the size on paper is known."""
    grid, rtl = t.grid(), table_is_rtl(t)
    height, width = len(grid), len(grid[0])
    owner = {(r + i, c + j): (r, c, cell) for r, c, cell in t.placed() for i in range(cell.rowspan) for j in range(cell.colspan)}
    longest = [max(4, *(len(row[c]) for row in grid)) for c in range(width)]
    columns = ["l"] * width
    if sum(longest) > 70:  # too wide for the paper: let the cells wrap
        share = [min(n, 40) for n in longest]
        columns = [f"p{{{0.97 * n / sum(share) - 12 / 455:.3f}\\linewidth}}" if n / sum(share) > 0.06 else "l" for n in share]
    if wide:
        columns = [f"p{{{max(8.0, wide * s - 12.5):.1f}pt}}" for s in shares]
    side = "r" if rtl else "l"
    columns = [side if c == "l" else c for c in columns]
    stretch = f"\\renewcommand{{\\arraystretch}}{{{max(1.0, tall / height / (size * 1.25)):.2f}}}\n" if tall else ""
    lines = [f"\\begin{{tabular}}{{|{'|'.join(columns)}|}}", "\\hline"]
    for r in range(height):
        row, c = [], 0
        while c < width:
            top, left, cell = owner.get((r, c), (r, c, None))
            content = _tex(cell.text, rtl=is_rtl(cell.text)) if cell and (top, left) == (r, c) else ""
            if rtl and content and not is_rtl(cell.text):  # "12,50 DH" is not turned around
                content = f"\\textenglish{{{_tex(cell.text)}}}"
            if r == 0 and content:
                content = f"\\textbf{{{content}}}"
            span = cell.colspan if cell else 1
            if cell and cell.rowspan > 1 and top == r:
                content = f"\\multirow{{{cell.rowspan}}}{{*}}{{{content}}}"
            row.append(f"\\multicolumn{{{span}}}{{{'|' if c == 0 else ''}{side}|}}{{{content}}}" if span > 1 else content)
            c += span
        lines.append("  " + " & ".join(row) + r" \\")
        # No line through a cell that continues in the next row.
        open_ = [c for c in range(width) if r + 1 < height and (r, c) in owner and owner[r, c] == owner.get((r + 1, c))]
        lines.append("".join(f"\\cline{{{c + 1}-{c + 1}}}" for c in range(width) if c not in open_) if open_ else "\\hline")
    lines.append("\\end{tabular}")
    if rtl:  # the columns then start on the right
        lines = [_in_arabic("\n".join(lines))]
    return "\n".join([stretch, *lines]) if wide else "\n".join(["\\begin{center}", *lines, "\\end{center}"])


def _color(color) -> str:
    """"#rrggbb" as an xcolor expression; the ink has a name."""
    if color == diagrams.INK:
        return "ink"
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return f"{{rgb,255:red,{r};green,{g};blue,{b}}}"


class _Canvas:
    """Same calls as the SVG canvas of diagrams."""

    def __init__(self, scale: float):
        self.parts, self.scale = [], scale

    def polygon(self, points, fill, stroke=diagrams.INK):
        options = ",".join(filter(None, [f"fill={_color(fill)}" if fill else "", f"draw={_color(stroke)}" if stroke else ""]))
        self.parts.append(f"\\path[{options}] " + " -- ".join(f"({x:.1f},{y:.1f})" for x, y in points) + " -- cycle;")

    def rounded(self, x, y, w, h, r, fill=diagrams.WHITE, stroke=diagrams.INK):
        self.parts.append(f"\\path[fill={_color(fill)},draw={_color(stroke)},rounded corners={r * self.scale:.1f}pt] "
                          f"({x:.1f},{y:.1f}) rectangle ({x + w:.1f},{y + h:.1f});")

    def ellipse(self, cx, cy, rx, ry, fill, stroke=diagrams.INK, alpha=1.0):
        options = [f"fill={_color(fill)}" if fill else "", f"fill opacity={alpha}" if fill and alpha < 1 else "",
                   f"draw={_color(stroke)}"]
        self.parts.append(f"\\path[{','.join(filter(None, options))}] ({cx:.1f},{cy:.1f}) ellipse "
                          f"[x radius={rx:.1f}, y radius={ry:.1f}];")

    def line(self, x1, y1, x2, y2, stroke=diagrams.INK):
        self.parts.append(f"\\draw[draw={_color(stroke)}] ({x1:.1f},{y1:.1f}) -- ({x2:.1f},{y2:.1f});")

    def text(self, x, y, line, color=diagrams.INK):
        self.parts.append(f"\\node[text={_color(color)},anchor=base,inner sep=0pt] at ({x:.1f},{y:.1f}) {{{_tex(line)}}};")


def diagram(d: Diagram, width: float = 450, exact: bool = False) -> str:
    x0, y0, x1, y1 = diagrams.bounds(d)
    scale = min(0.6, width / (x1 - x0), 620 / (y1 - y0))
    if exact:
        scale = width / (x1 - x0)
    canvas = _Canvas(scale)
    diagrams.draw(d, canvas)
    size = diagrams.FONT_SIZE * scale
    drawing = (f"\\definecolor{{ink}}{{HTML}}{{{diagrams.INK[1:].upper()}}}\n"
            f"\\begin{{tikzpicture}}[x={scale:.3f}pt,y=-{scale:.3f}pt,font=\\fontsize{{{size:.1f}}}{{{size * 1.2:.1f}}}\\selectfont]\n"
               + "\n".join(canvas.parts) + "\n\\end{tikzpicture}")
    return drawing if exact else f"\\begin{{center}}\n{drawing}\n\\end{{center}}"


def chart(c: Chart, wide: float = 0, tall: float = 0) -> str:
    rows = charts.rows(c)[1:]
    ticks = ",".join(str(i) for i in range(len(rows)))
    size = [f"width={wide:.0f}pt", f"height={tall:.0f}pt"] if wide else ["width=0.85\\linewidth", "height=7cm"]
    options = [*size, f"title={{{_tex(c.title)}}}", f"xlabel={{{_tex(c.x_label)}}}",
               f"ylabel={{{_tex(c.y_label)}}}", f"xtick={{{ticks}}}",
               "xticklabels={" + ",".join(f"{{{_tex(str(r[0]))}}}" for r in rows) + "}", "legend pos=north east" if wide else "legend style={at={(0.5,-0.28)},anchor=north,legend columns=-1}"]
    if c.kind == "bar":
        options += ["ybar", "ymin=0" if all((v or 0) >= 0 for r in rows for v in r[1:]) else "", "enlarge x limits=0.2",
                    f"bar width={min(24, 220 / max(1, len(rows) * len(c.series))):.0f}pt"]
    lines = []
    for k, name in enumerate(charts.names(c), 1):
        points = " ".join(f"({i},{r[k]})" for i, r in enumerate(rows) if r[k] is not None)
        lines.append(f"\\addplot{'+[mark=*]' if c.kind == 'line' else ''} coordinates {{{points}}};" if c.kind == "line"
                     else f"\\addplot coordinates {{{points}}};")
        if len(c.series) > 1:
            lines.append(f"\\addlegendentry{{{_tex(name)}}}")
    drawing = ("\\begin{tikzpicture}\n\\begin{axis}[\n  " + ",\n  ".join(filter(None, options)) + "]\n"
            + "\n".join(lines) + "\n\\end{axis}\n\\end{tikzpicture}")
    return drawing if wide else f"\\begin{{center}}\n{drawing}\n\\end{{center}}"
