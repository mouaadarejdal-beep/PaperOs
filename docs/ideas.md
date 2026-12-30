# PaperOS Ideas

A place to drop new ideas. Nothing here is decided: an idea moves to `plan.md` once we choose to build it.

## New ideas

Add one line per idea, newest first: `- YYYY-MM-DD: the idea, and why it helps`

- 2026-12-30: **Saved library:** pages and corrections save automatically in the browser, and can be searched and reopened. Today a refresh loses everything.
- 2026-12-30: **Phone use:** camera button, iPhone HEIC photos, installable on a phone. No PDF input.
- 2026-12-30: **Same sizes as the paper:** the output page should look like the input page. Measure the paper in the photo and each thing on it, then keep the same proportions and places: a big graph stays big, a small table next to it stays small. Today Word and PDF mostly lose this: charts are always about the same size, and the gaps between parts are not kept.
- 2026-12-30: **Login:** people sign in before using the app. Today anyone with the link can use up the Gemini quota. Smaller first step: one shared access code. With accounts, the saved library could also follow you from laptop to phone.
- 2026-12-30: **Open in draw.io:** one click opens the diagram in draw.io, ready to edit, like "Open in Overleaf" for LaTeX. Draw by hand, take a photo, edit it there. Today you download the file and open it yourself. draw.io documents a link for this: https://www.drawio.com/doc/faq/supported-url-parameters
- 2026-12-30: **Check diagrams with OpenCV:** Gemini says what the shapes are and where they sit, then OpenCV looks at the ink itself: is there really a line between two shapes, does it have an arrowhead, what colour is it? Anything that does not match gets highlighted. It is a free library that runs on the server with the app, so everyone who uses the app gets it, with no extra Gemini requests.
- 2026-12-30: **Arabic and French:** read Arabic and French handwriting well, and lay Arabic out from right to left in the editor and in every file.
- 2026-12-30: **Learn from corrections:** what a user fixes becomes a test case, so we can measure whether PaperOS gets more accurate. Ask the user first: today the app promises that photos are never stored.
- 2026-12-30: **Whole notebook:** drop many pages and get one clean document with headings and a table of contents. Today up to 10 photos can be joined, without a table of contents.
- 2026-12-30: **Easier editing:** make mistakes quick to fix by hand. Keep it simple: one tool for each job, and no extra buttons.
  - Diagrams: the draw.io editor inside PaperOS (its embed mode). Goes with "Open in draw.io".
  - Tables: edit like a small spreadsheet, with columns as well as rows (Tabulator). Today only rows can be added or deleted.
  - Equations: edit them as they look, without typing LaTeX (MathLive).
  - Moving and resizing: drag the parts of a page and change their size (interact.js). Goes with "Same sizes as the paper".
  - Text and code: keep the editors we have, they are already good.

## Suggested, not started

- **Study tools:** summaries, flashcards, practice questions and questions about your notes, each pointing back to its place on the page. Works best with the saved library.
- **Live progress:** show each page as soon as it is read, and retry only the ones that failed. Today you wait for all of them.

## Building now

Nothing yet.

## Done

Nothing yet.
