# PaperOS

Take a photo of something written or drawn on paper. Get a file you can edit on your laptop.

| On paper | Becomes |
|---|---|
| Diagrams (flowcharts, graphs, architecture sketches) | draw.io, SVG, PDF |
| Equations | Word, PowerPoint, LaTeX, Markdown, PDF |
| Bar and line charts | Excel with a real chart, CSV, a Python script |
| Tables | Excel, CSV |
| Text | Word, TXT |
| Mixed pages (notes with equations, tables, drawings...) | the whole page as Word, PDF, LaTeX or Markdown, or each part in its own formats |

PaperOS turns the photo upright, straightens it, evens out the light and works out what kind of page it is. You then see the photo next to the result, fix what needs fixing, and download.

## Setup (Windows)

You need Python 3.12 and a Gemini API key, which you can create at https://aistudio.google.com/apikey.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env     # then open .env and put your key after GEMINI_API_KEY=
.venv\Scripts\python -m paperos serve
```

Open http://127.0.0.1:8000.

It also works without the browser. The extension you ask for picks the format:

```powershell
.venv\Scripts\python -m paperos photo.jpg -o table.xlsx
```

## Can I trust the result?

AI models sometimes misread a digit and sound sure about it. So PaperOS reads every photo twice, with two different models, and highlights in yellow whatever they disagree on. In tables it also checks that rows and columns add up to their totals.

This catches most mistakes, not all: if both models make the same one, nothing is highlighted. Compare important numbers with the photo. Chart values are measured on the drawing, so they are estimates.

Your photos are sent to Google's Gemini API to be read. PaperOS itself writes nothing to disk: it only remembers the last answers in memory until you stop it, so that the same photo is not sent twice.

## A 3-minute demo

1. **Table (45 s).** Drop `samples/tables/WhatsApp Image 2026-12-20 at 3.12.02 AM.jpeg`. Change one cell, download Excel and open it: the amounts are real numbers.
2. **Diagram (60 s).** Drop `samples/diagrams/WhatsApp Image 2026-12-20 at 3.13.04 AM.jpeg`. It was photographed sideways and comes out upright. Reverse an arrow and watch the drawing change. Download the draw.io file and open it on https://app.diagrams.net.
3. **Equation (30 s).** Drop `samples/equations/WhatsApp Image 2026-12-20 at 3.12.15 AM.jpeg`, download Word and click the equation: you can edit it.
4. **Something new (45 s).** Let someone in the room draw a small flowchart, photograph it and drop it in.

A read usually takes 3 to 15 seconds, longer when Gemini is busy. The free Gemini tier allows only a few photos per minute, so leave a short pause between them.

## Development

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -m "not live"     # fast, no API calls
.venv\Scripts\python -m pytest -m live -n 3      # reads the photos in samples/ with Gemini
```

On a mixed page, PaperOS first finds the regions, then reads tables, charts and diagrams again from close by. Sketches it cannot redraw, and parts it is not sure about, are kept as a photo with a note, in the review page and in the file you download. You choose per part: keep the reading, the photo, or both. LaTeX then comes as a .zip with the photos inside.

PDFs of mixed pages, and of equations with matrices, are made by the Edge or Chrome on your computer.

The browser tests use Microsoft Edge. Tests that need Word, PowerPoint, Excel or LaTeX are skipped when the program is missing.

Files in `samples/` whose name starts with `generated-` were drawn by `scripts/make_samples.py` in a handwriting font. The others are real photos and screenshots. How the code is organised is described in `docs/plan.md`.

## Editing the result

Text opens in a small word processor: font, size, bold, italic, underline, colour, headings and lists. Diagrams open on a whiteboard: drag shapes to move them, drag the corner handle to resize, drag the round handle to another shape to draw an arrow, double-click to write, and pick fill and line colours. Ctrl+Z and Ctrl+Y undo and redo. Word, PDF, LaTeX, SVG and draw.io keep these styles; Markdown keeps bold and italic only, TXT is plain.

The editors use [Quill](https://github.com/slab/quill) and [JointJS](https://github.com/clientIO/joint), copied into `paperos/static/vendor` (see the README there), so there is no build step and nothing is fetched from the internet.
