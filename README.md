# PaperOS

Take a photo of something written or drawn on paper. Get a file you can edit on your laptop.

| On paper | Becomes |
|---|---|
| Diagrams (flowcharts, graphs, architecture sketches) | draw.io, SVG, PDF |
| Equations | Word, PowerPoint, LaTeX, Markdown, PDF |
| Bar and line charts | Excel with a real chart, CSV, a Python script |
| Tables | Excel, CSV |
| Text | Word, TXT |
| Code (Python, Java, C, JavaScript and 16 more) | the source file (.py, .java, .c...), Jupyter notebook, Word and PDF with colours, Markdown, LaTeX |
| Mixed pages (notes with equations, tables, drawings...) | the whole page as Word, PDF, LaTeX or Markdown, or each part in its own formats |

PaperOS cuts the sheet out of the photo and sees it from straight above, turns it upright, evens out the light and works out what kind of page it is. Whiteboard photos lose their glare. You then see the photo next to the result, fix what needs fixing, and download. Up to 40 photos (a whole notebook) can be read into one document with a table of contents, and every LaTeX export opens in Overleaf with one click.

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
.venv\Scripts\python -m paperos page1.jpg page2.jpg -o notes.docx   # several photos, one document
```

### Optional: flatten bent pages

A notebook photographed open has curved lines. With [UVDoc](https://github.com/tanguymagne/UVDoc) (MIT License) installed, PaperOS flattens them before reading. It runs on the processor in about a third of a second per page.

```powershell
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python scripts\get_models.py      # 32 MB, saved in models/ (not in git)
```

Without them PaperOS still finds the sheet and straightens it with OpenCV. `PAPEROS_SCAN=0` turns the whole step off.

## Put it on Vercel

Import the repository at https://vercel.com/new and add `GEMINI_API_KEY` under Environment Variables. `app.py` and `vercel.json` do the rest. Differences from your own computer:

- Photos over 4 MB are made smaller in the browser before they are sent.
- PDF of equations, code and mixed pages opens the print window: choose "Save as PDF".
- Bent pages are not flattened (UVDoc is not installed there).

Anyone who has the link uses your Gemini key's quota. To stop that, also add `PAPEROS_CODE` with a code of at least 12 characters: people then enter it once per device before PaperOS reads anything. Changing the code signs everybody out. In `.env` it works the same way on your own computer.

## Can I trust the result?

AI models sometimes misread a digit and sound sure about it. So PaperOS reads every photo twice, with two different models, and highlights in yellow whatever they disagree on. In tables it also checks that rows and columns add up to their totals. In code, it checks that Python can parse the program (it is never run) and that brackets match in other languages, and highlights the first line that cannot be right. It never fixes code: a missing colon on the paper stays missing, so you see your own mistakes.

This catches most mistakes, not all: if both models make the same one, nothing is highlighted. Compare important numbers with the photo. Chart values are measured on the drawing, so they are estimates.

Your photos are sent to Google's Gemini API to be read. "Open in Overleaf" sends the LaTeX file to overleaf.com, and only when you click it. PaperOS writes no photo to disk on its own: it only remembers the last answers in memory until you stop it, so that the same photo is not sent twice.

### Measure it on your own pages

After you correct a page and download it, PaperOS asks if it may keep the page as a test. If you say yes, the photo (without its location) and your corrected page are saved in `corrections/` on the computer that runs PaperOS, never in git. Then

```powershell
.venv\Scripts\python -m paperos measure
```

reads those pages again with Gemini and shows how much is right, and how many mistakes came without a warning. Each run adds a line to `corrections/scores.csv`. PaperOS does not train on these pages: they tell you whether a change made it better or worse. On Vercel there is no disk to keep them on, so it does not ask.

## A 3-minute demo

1. **Table (45 s).** Drop `samples/tables/WhatsApp Image 2026-12-20 at 3.12.02 AM.jpeg`. Change one cell, download Excel and open it: the amounts are real numbers.
2. **Diagram (60 s).** Drop `samples/diagrams/WhatsApp Image 2026-12-20 at 3.13.04 AM.jpeg`. It was photographed sideways and comes out upright. Reverse an arrow and watch the drawing change. Download the draw.io file and open it on https://app.diagrams.net.
3. **Equation (30 s).** Drop `samples/equations/WhatsApp Image 2026-12-20 at 3.12.15 AM.jpeg`, download Word and click the equation: you can edit it.
4. **Code (30 s).** Drop `samples/code/generated-python-bug.jpg`. The missing colon is kept and line 1 is highlighted. Add the colon: the warning goes away. Download the .py file or the notebook.
5. **Something new (45 s).** Let someone in the room draw a small flowchart, photograph it and drop it in.

A read usually takes 3 to 15 seconds, longer when Gemini is busy. The free Gemini tier allows only a few photos per minute, so leave a short pause between them.

## Development

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -m "not live"     # fast, no API calls
.venv\Scripts\python -m pytest -m live -n 3      # reads the photos in samples/ with Gemini
```

On a mixed page, PaperOS first finds the regions, then reads tables, charts and diagrams again from close by. What it is not sure about is highlighted. The result never contains pieces of the photo: when a sketch cannot be redrawn, the review page says that it is missing. Sizes are measured from the ink on the photo, so shapes, code, letters and table columns come out as large as they are on the paper.

PDFs of mixed pages, and of equations with matrices, are made by the Edge or Chrome on your computer.

The browser tests use Microsoft Edge. Tests that need Word, PowerPoint, Excel or LaTeX are skipped when the program is missing.

Files in `samples/` whose name starts with `generated-`, and everything in `samples/code`, `samples/photos` (sheets on a desk, two of them bent) and `samples/whiteboard` (marker with glare), were drawn by `scripts/make_samples.py`. The others are real photos and screenshots. How the code is organised is described in `docs/plan.md`.

## My pages, phones and languages

- **My pages** keeps every page you read, with your corrections, in your own browser: search, rename, reopen, delete. Nothing of it is on a server, so it does not follow you to another device.
- **On a phone** open PaperOS and choose "Add to Home Screen" to install it. "Take a photo" collects page after page before reading them. iPhone photos (HEIC) work as they are.
- **French and Arabic** are read in their own script. Arabic runs from right to left in the editor and in every file; LaTeX with Arabic needs XeLaTeX (Overleaf is told so). In Excel, 3,5 and 1 234,50 € and 12,50 DH become numbers; 1,234 is read as one thousand.

## Editing the result

Text opens in a small word processor: font, size, bold, italic, underline, colour, headings and lists. Diagrams open on a whiteboard: drag shapes to move them, drag the corner handle to resize, drag the round handle to another shape to draw an arrow, double-click to write, and pick fill and line colours. Ctrl+Z and Ctrl+Y undo and redo. Word, PDF, LaTeX, SVG and draw.io keep these styles; Markdown keeps bold and italic only, TXT is plain.

Code opens in a code editor with colours for its language, line numbers and a live syntax check.

The editors use [Quill](https://github.com/slab/quill), [JointJS](https://github.com/clientIO/joint) and [CodeMirror 5](https://codemirror.net/5/), copied into `paperos/static/vendor` (see the README there), so there is no build step and nothing is fetched from the internet.
