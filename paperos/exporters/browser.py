"""HTML -> PDF with the Edge or Chrome that is already on the computer. It draws equations, accents and SVG well."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from paperos.exporters.errors import ExportError, PrintPage

_PLACES = [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
           r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
           "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
_NAMES = ["msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome"]
# The page holds text from a photo: it may show things, but not run or fetch anything.
_PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<style>
@page {{ size: A4; margin: 20mm; }}
body {{ margin: 0; font: 12pt/1.5 "Segoe UI", Arial, sans-serif; color: #111; overflow-wrap: anywhere; }}
h1 {{ font-size: 19pt; line-height: 1.25; margin: 0 0 10pt; break-after: avoid; }}
p, ul, ol {{ margin: 0 0 9pt; }}
math {{ font-size: 15pt; margin: 12pt 0; break-inside: avoid; }}
figure {{ margin: 14pt 0; text-align: center; break-inside: avoid; }}
.row {{ display: grid; gap: 0 8mm; align-items: start; }}
figure img {{ max-width: 100%; max-height: 220mm; }}
figcaption {{ color: #b45309; font-style: italic; margin-bottom: 4pt; }}
figure svg {{ max-width: 100%; max-height: 220mm; height: auto; }}
table {{ border-collapse: collapse; margin: 14pt 0; }}
td, th {{ border: 1px solid #555; padding: 4pt 8pt; text-align: left; }}
tr {{ break-inside: avoid; }}
</style></head><body>{body}</body></html>"""


def find_browser() -> Optional[str]:
    for place in _PLACES:
        path = os.path.expandvars(place)
        if os.path.isfile(path):
            return path
    return next((found for found in map(shutil.which, _NAMES) if found), None)


def write_pdf(body: str, path: Path, title: str = "PaperOS") -> None:
    browser = find_browser()
    page = _PAGE.format(title=title, body=body)
    if not browser:
        raise PrintPage("PDF needs Microsoft Edge or Chrome on this computer. Download Word and save it as PDF from there.", page)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        source, result = Path(folder) / "page.html", Path(folder) / "page.pdf"
        source.write_text(page, "utf-8")
        try:
            # Its own profile, so that a browser the user has open is not involved.
            subprocess.run([browser, "--headless", "--disable-gpu", "--no-first-run", "--disable-extensions",
                            "--no-pdf-header-footer", f"--user-data-dir={Path(folder) / 'profile'}",
                            f"--print-to-pdf={result}", source.as_uri()], capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ExportError("The browser could not make the PDF. Try again, or download Word.") from e
        if not result.exists():
            raise ExportError("The browser could not make the PDF. Try again, or download Word.")
        shutil.copyfile(result, path)
