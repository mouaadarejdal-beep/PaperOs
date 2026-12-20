"""One exporter per output format. Exporters only see the middle JSON (paperos.model)."""
from pathlib import Path
from typing import Callable, NamedTuple

from paperos.exporters import table
from paperos.model import Document


class Format(NamedTuple):
    label: str
    write: Callable[[Document, Path], None]


# For each document type, the formats that make sense for it. The id is the file extension.
FORMATS: dict[str, dict[str, Format]] = {
    "table": {
        "xlsx": Format("Excel", lambda d, p: table.to_xlsx(d.table, p)),
        "csv": Format("CSV", lambda d, p: table.to_csv(d.table, p)),
    },
}
