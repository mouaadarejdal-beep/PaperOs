"""A font with accents, Greek and symbols for PDF files (the built-in PDF fonts lack them)."""
from pathlib import Path


def pdf_font() -> str:
    import matplotlib
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    name = "DejaVuSans"
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(name, str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans.ttf")))
    return name
