# PaperOS Spec (v0.2)
Vision: anything written or drawn on paper becomes editable on your laptop.

## Users
Me (student), then friends and my Python professor (hackathon judge).

## MVP scope (1 week), by priority
1. Diagrams (flowcharts, relation graphs, architecture sketches) -> draw.io, SVG, PDF
2. Math (handwritten equations) -> LaTeX, Word/PowerPoint equations, Markdown, PDF
3. Data charts (bar, line) -> Excel, CSV, Python redraw
4. Tables -> Excel, CSV
5. Text -> TXT, Word
- Auto-rotate and clean phone photos. Auto-detect type, offer only fitting outputs.
- Review page: image next to result, fix errors, then export. Modern web UI.

## Out of scope (v1)
Handwritten code (stretch goal), DXF drawings, multi-page PDFs, pie/scatter/3D charts, accounts, mobile app, offline mode.

## Acceptance criteria
- Diagrams: all nodes, arrows and labels found; .drawio opens in draw.io.
- Math: LaTeX compiles and matches the photo on all math samples.
- Charts: values within 5% on test charts.
- Tables: >= 95% cells correct, numbers stored as numbers.
- Every export opens in its target app. Under 30 s per image.
