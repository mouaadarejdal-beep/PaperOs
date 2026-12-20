"""One exporter per output format. Exporters only see the middle JSON (paperos.model)."""
from pathlib import Path
from typing import Callable, NamedTuple

from paperos.exporters import diagram, table
from paperos.model import Document


class Format(NamedTuple):
    label: str
    write: Callable[[Document, Path], None]


# For each document type, the formats that make sense for it. The id is the file extension.
FORMATS: dict[str, dict[str, Format]] = {
    "diagram": {
        "drawio": Format("draw.io", lambda d, p: diagram.to_drawio(d.diagram, p)),
        "svg": Format("SVG", lambda d, p: diagram.to_svg(d.diagram, p)),
        "pdf": Format("PDF", lambda d, p: diagram.to_pdf(d.diagram, p)),
    },
    "table": {
        "xlsx": Format("Excel", lambda d, p: table.to_xlsx(d.table, p)),
        "csv": Format("CSV", lambda d, p: table.to_csv(d.table, p)),
    },
}

# What the review page shows while the user edits, for types where the data alone is hard to picture.
PREVIEWS: dict[str, Callable[[Document], str]] = {
    "diagram": lambda d: diagram.svg_text(d.diagram),
}
