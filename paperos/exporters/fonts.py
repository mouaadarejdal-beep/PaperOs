"""A font with accents, Greek and symbols for PDF files (the built-in PDF fonts lack them)."""
from pathlib import Path

# What the editor's font choices become in Word and in HTML (PDF). Each is on every Windows and Mac computer.
FAMILIES = {"serif": "Georgia", "sans": "Arial", "mono": "Courier New", "hand": "Comic Sans MS"}
CSS = {"serif": "Georgia, serif", "sans": "Arial, sans-serif", "mono": "'Courier New', monospace",
       "hand": "'Comic Sans MS', 'Segoe Print', cursive"}


def pdf_font() -> str:
    import matplotlib
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    name = "DejaVuSans"
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(name, str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans.ttf")))
    return name
