"""One exporter per output format. Exporters only see the middle JSON (paperos.model)."""
from pathlib import Path
from typing import Callable, NamedTuple, Optional

from paperos.exporters import chart, code, diagram, math, page, table, text, tikz
from paperos.exporters.errors import ExportError  # noqa: F401
from paperos.model import Document


class Format(NamedTuple):
    label: str
    write: Callable[[Document, Path], Optional[Path]]  # returns the real path when it had to pick another extension


# For each document type, the formats that make sense for it. The id is the file extension.
FORMATS: dict[str, dict[str, Format]] = {
    "diagram": {
        "drawio": Format("draw.io", lambda d, p: diagram.to_drawio(d.diagram, p)),
        "svg": Format("SVG", lambda d, p: diagram.to_svg(d.diagram, p)),
        "pdf": Format("PDF", lambda d, p: diagram.to_pdf(d.diagram, p)),
    },
    "math": {
        "docx": Format("Word", lambda d, p: math.to_docx(d.math, p)),
        "pptx": Format("PowerPoint", lambda d, p: math.to_pptx(d.math, p)),
        "tex": Format("LaTeX", lambda d, p: math.to_tex(d.math, p)),
        "md": Format("Markdown", lambda d, p: math.to_md(d.math, p)),
        "pdf": Format("PDF", lambda d, p: math.to_pdf(d.math, p)),
    },
    "chart": {
        "xlsx": Format("Excel", lambda d, p: chart.to_xlsx(d.chart, p)),
        "csv": Format("CSV", lambda d, p: chart.to_csv(d.chart, p)),
        "py": Format("Python", lambda d, p: chart.to_py(d.chart, p)),
    },
    "text": {
        "docx": Format("Word", lambda d, p: text.to_docx(d.text, p)),
        "txt": Format("TXT", lambda d, p: text.to_txt(d.text, p)),
    },
    "code": {
        "source": Format("Source file", lambda d, p: code.to_source(d.code, p)),
        "ipynb": Format("Jupyter", lambda d, p: code.to_ipynb(d.code, p)),
        "docx": Format("Word", lambda d, p: code.to_docx(d.code, p)),
        "pdf": Format("PDF", lambda d, p: code.to_pdf(d.code, p)),
        "md": Format("Markdown", lambda d, p: code.to_md(d.code, p)),
        "tex": Format("LaTeX", lambda d, p: code.to_tex(d.code, p)),
    },
    "table": {
        "xlsx": Format("Excel", lambda d, p: table.to_xlsx(d.table, p)),
        "csv": Format("CSV", lambda d, p: table.to_csv(d.table, p)),
    },
    "mixed": {
        "docx": Format("Word", page.to_docx),
        "pdf": Format("PDF", page.to_pdf),
        "tex": Format("LaTeX", page.to_tex),
        "md": Format("Markdown", page.to_md),
    },
}

# What the review page shows while the user edits, for types where the data alone is hard to picture.
PREVIEWS: dict[str, Callable[[Document], str]] = {
    "diagram": lambda d: diagram.svg_text(d.diagram),
    "math": lambda d: math.preview(d.math),
    "chart": lambda d: chart.to_svg_text(d.chart),
    "mixed": page.preview,
}
