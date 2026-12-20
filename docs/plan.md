# PaperOS Plan
Architecture: web UI -> FastAPI (Python) -> cleanup (rotate, contrast) -> AI reader (Gemini, swappable) -> middle JSON -> one exporter per format.

## M1 Thin slice: table photo -> Excel
- Build: image cleanup, AI client, middle JSON, Excel exporter, CLI.
- Tests: 2-3 table photos in samples/tables with real values.
- Done: one command turns a table photo into a clean Excel file.

## M2 Web app + review page
- Build: FastAPI, upload, type detection, side-by-side review, export.
- Tests: upload -> edit a cell -> export reflects the edit.
- Done: full flow works in the browser.

## M3 Diagrams -> draw.io, SVG, PDF
- Tests: your 6 diagram samples, expected answers match your sketches.
- Done: a hand-drawn flowchart photo opens editable in draw.io.

## M4 Math -> LaTeX, Word, PowerPoint, Markdown
- Tests: 5 handwritten equations with expected LaTeX; LaTeX compiles.
- Done: an equation photo becomes an editable Word equation.

## M5 Charts, text, polish, demo
- Build: chart -> Excel/CSV/Python, text -> TXT/Word, UI design, README.
- Tests: full run on all samples/.
- Done: a 3-minute demo works on fresh images.
