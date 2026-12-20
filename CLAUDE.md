# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Current state

PaperOS turns a photo of paper (diagrams, equations, charts, tables, text) into a file that can be edited on a laptop. Milestones are built in the order of `docs/plan.md`; `git log` shows which are done.

## Commands (PowerShell, from the repository root)

```
py -3.12 -m venv .venv; .venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -m "not live"          # offline tests, seconds
.venv\Scripts\python -m pytest -m live -n 4           # reads samples/ with the real Gemini API
.venv\Scripts\python -m pytest tests/test_m1_tables.py -k parse_value   # a single test
.venv\Scripts\python -m paperos photo.jpg -o table.xlsx   # the extension picks the format
.venv\Scripts\python -m paperos serve                  # web app on http://127.0.0.1:8000
```

`GEMINI_API_KEY` goes in `.env` (ignored by git). Without it live tests are skipped, which means image reading is untested. `GEMINI_MODELS` overrides the comma-separated list of models, tried in order when one is busy.

Every photo is read twice by two different models (`paperos/checks.py`). Shapes, arrows or cells the two reads disagree on and totals that do not add up are highlighted, never silently fixed: Gemini misreads handwritten digits now and then, and its own confidence score does not show it.

## Documents

- `docs/spec.md`: MVP scope in priority order, what is out of scope for v1, and measurable acceptance criteria.
- `docs/plan.md`: architecture and milestones M1 to M5, each with its tests and a "done" condition. The build order differs from the spec's priority order: M1 is table photo -> Excel through a CLI, before the web app and diagrams.
- `docs/research.md`: survey of approaches and known failure modes. It is marked "research, not a decision".

## Architecture

Web UI -> FastAPI (Python) -> image cleanup (rotate, contrast) -> AI reader (Gemini, swappable) -> middle JSON -> one exporter per output format.

- The middle JSON is the contract between reading and exporting: the image is read once, exporters work only from the JSON, and nothing outside the reader should depend on Gemini.
- The review page (image next to result, fix errors, then export) edits that same data, so exports must reflect the user's corrections.
- Test samples go in `samples/<type>/` (e.g. `samples/tables`) with hand-made expected values, which the acceptance criteria are measured against.

## Where the documents disagree

`plan.md` and `research.md` differ on two points. Follow the plan unless the user says otherwise, and raise them before building the part concerned:

- **Reader:** the plan uses Gemini; the research recommends Docling (local OCR pipeline), with a vision model only as a cross-checked fallback because such models can silently return wrong numbers.
- **Middle JSON:** the plan does not say whose schema; the research recommends adopting Docling's `DoclingDocument` rather than inventing one, extended with per-cell confidence and raw text alongside the parsed value.
## rules :
- one a task is done and test confirmed commit it with a clear msg to github.

## Adding or changing a document type

Each type (`Kind` in `paperos/model.py`) needs: its model and an entry in `Document`; a prompt, answer shape and converter in `PROMPTS` (`reader.py`); a comparison of the two reads in `checks.py`; exporters in `FORMATS` and optionally `PREVIEWS` (`exporters/__init__.py`); an editor in `static/editors.js`. The web app is plain JavaScript without a build step.

The free Gemini tier allows few requests per minute: live tests wait up to 40 s when they hit the limit, so run them per file.
