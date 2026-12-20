# Research: image to editable document (Paper OS)

_Date: 2026-12-20. Status: research, not a decision._

## Problem
Turn a photo or scan (text, table, chart; later technical drawings) into an editable file the user picks (XLSX, CSV, DOCX, TXT, PDF), keeping structure: tables stay tables, numbers stay numbers, headings stay headings.

## Main approaches used today
1. **Classic pipeline (OCR + layout + table model).** Detect page regions, OCR the text, rebuild table grids with a dedicated model. Examples: Docling (layout detector + TableFormer + EasyOCR/Tesseract), MinerU, PaddleOCR, Azure Document Intelligence Layout, Adobe Acrobat export.
   - Pro: text comes from OCR, not generation, so it does not invent content. Gives bounding boxes and confidence.
   - Con: many models to glue; slow OCR on CPU (Docling reports ~13 s/page with EasyOCR); breaks on merged headers, rotated tables, handwriting.
2. **General vision-language models (GPT-4o, Claude, Gemini, Qwen-VL).** One prompt, image in, Markdown/JSON out.
   - Pro: handles odd layouts, notes, slides, blurry photos better.
   - Con: they "rewrite" instead of "read": general VLMs lost up to 14% F1 on degraded text vs ~1% for Tesseract. Silent wrong numbers are the worst failure for a spreadsheet tool. Cost per page, privacy, no reliable confidence.
3. **Small OCR-specialised VLMs** (Granite-Docling, MonkeyOCR, MinerU 2.x VLM). Middle ground: end-to-end but trained to transcribe literally. Degrade far less than general VLMs.
4. **Chart-to-table models** (DePlot / MatCha, or a VLM). Output is an estimate of the data, not the data: ~78% RMS-F1 out of domain; fails on unlabeled or misaligned points, arrows, colours.
5. **Consumer features** (Excel "Data from Picture", Acrobat). Good for clean tables; known to split one value across cells (currency + number) and to have no way to fix merges in review.

## What goes wrong (design for these)
- **Wrong numbers that look right** (1 vs 7, 0 vs O, dropped minus, decimal comma vs point). Most damaging and hardest to see.
- **Merged/multi-row headers** shift whole columns left (reported for Azure Layout).
- **Rotated pages/tables**: all tools in OmniDocBench drop sharply.
- **Photos vs scans**: perspective, shadows, curved pages. Needs deskew/dewarp before anything.
- **Handwriting**: pipeline tools often classify it as a figure.
- **Multi-page tables**, footnotes inside tables, units in headers, totals rows.
- **Type inference**: "01234" postcodes, dates (03/04), percentages, thousands separators. Wrong locale = wrong value.
- **Charts**: values are inferred from pixels; must be labelled as estimates.

## Challenges to our assumptions
1. **"Build our own middle JSON."** It already exists: Docling's `DoclingDocument` stores text, headings, tables with cells/spans, pictures, bounding boxes and page provenance, and exports to JSON/Markdown/HTML. Recommendation: adopt it (or a thin subset of it) instead of inventing a schema. Our value is the exporters, the review step and the drawing/chart extensions.
2. **"Read once, export many."** Good idea, but formats are not equal: XLSX needs cell types, CSV loses merges and formatting, DOCX needs heading levels and reading order, PDF is best as the original image plus an invisible text layer (searchable PDF), not a rebuilt layout. Let the JSON keep *more* than any one exporter needs (confidence, bbox, raw text vs parsed value).
3. **"Fully automatic."** No tool is reliable enough on numbers. Plan a **review step**: highlight low-confidence cells next to the image crop. This is likely more valuable than a better model.
4. **"Graphs, then drawings."** Chart data is approximate; DXF from photos is a research problem (scale, line fitting, dimension text). Treat drawings as a separate project, not phase 4 of this one.
5. **Inputs.** Born-digital PDFs already contain exact text; read it directly and OCR only true images. Do not rasterise them.

## Suggested direction (for decisions.md)
- Start: Docling (local, open source, Python, MIT) as the reader; `DoclingDocument` as the middle JSON, extended with per-cell confidence and parsed value + type.
- Fallback / comparison: one VLM path behind a flag, never trusted for numbers without a cross-check (e.g. OCR vs VLM must agree).
- Exporters: openpyxl (XLSX), csv, python-docx (DOCX), plain text, searchable PDF (OCRmyPDF-style text layer).
- Build a small test set from `samples/` with hand-made expected outputs and measure cell accuracy from day one.

## Sources
- Docling technical report: https://arxiv.org/html/2501.17887v1
- OmniDocBench (CVPR 2025): https://arxiv.org/pdf/2412.07626
- "Do VLMs Read or Rewrite?" (Amazon Science): https://cdn.amazon.science/22/c4/5f90abc14ef6b4518ad3e1025112/scipub-approval152129-46367935-do-vlms-read-or-rewrite.pdf
- DePlot: https://arxiv.org/pdf/2212.10505
- Azure Document Intelligence layout: https://learn.microsoft.com/azure/ai-services/document-intelligence/concept-layout
- Azure merged-header issue: https://learn.microsoft.com/en-us/answers/questions/2151527/unstable-table-layout-with-merged-column-headers
- Excel Data from Picture weakness: https://office-watch.com/2022/big-weakness-excel-data-from-picture/
- Granite-Docling: https://ibm.com/new/announcements/granite-docling-end-to-end-document-conversion
