import { diagram } from "./board.js";

// One editor per document type. Each shows `doc` in `box`, writes corrections straight
// into `doc`, and calls `changed()` afterwards. Elements with class "unsure" need a check.
const UNSURE_BELOW = 0.8;

function make(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function table(doc, box, changed) {
  const { rows } = doc.table;
  const grid = make("table");
  let active = null;

  function draw() {
    grid.replaceChildren(...rows.map((row, r) => make("tr", {}, ...row.map((cell, c) => {
      const td = make("td", { colSpan: cell.colspan, rowSpan: cell.rowspan, textContent: cell.text, contentEditable: "plaintext-only" });
      td.classList.toggle("unsure", cell.confidence < UNSURE_BELOW);
      td.onfocus = () => { active = r; };
      td.onblur = () => { cell.text = td.innerText.trim(); };
      td.oninput = () => { cell.text = td.innerText.trim(); };
      td.onkeydown = (e) => {
        if (e.key !== "Enter") return;
        e.preventDefault();
        confirm();
        const below = grid.rows[r + 1]?.cells[c];
        below ? below.focus() : td.blur();
      };
      const confirm = () => { // typing in a cell, or Enter on it, means the user checked it
        cell.confidence = 1;
        td.classList.remove("unsure");
        changed();
      };
      td.addEventListener("input", confirm);
      return td;
    }))));
  }

  draw();
  box.append(grid);
  if (rows.some((row) => row.some((cell) => cell.colspan > 1 || cell.rowspan > 1))) return;
  const blank = () => ({ text: "", colspan: 1, rowspan: 1, confidence: 1 });
  const tool = (label, act) => make("button", {
    type: "button", textContent: label,
    onmousedown: (e) => e.preventDefault(), // keeps the cell focused
    onclick: () => { act(); draw(); changed(); },
  });
  box.append(make("div", { className: "tools" },
    tool("Add row", () => rows.splice((active ?? rows.length - 1) + 1, 0, rows[0].map(blank))),
    tool("Delete row", () => { if (rows.length > 1) rows.splice(active ?? rows.length - 1, 1); active = null; })));
}

// Redraws the picture of the document a moment after each change.
function preview(doc, box) {
  const frame = make("div", { className: "preview" });
  box.append(frame);
  let timer, turn = 0;
  const draw = async () => {
    const mine = ++turn;
    const answer = await fetch("/api/preview", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(doc),
    }).catch(() => null);
    if (mine !== turn) return;
    if (!answer?.ok) return frame.replaceChildren();
    const picture = new DOMParser().parseFromString(await answer.text(), "application/xml").documentElement;
    if (mine === turn) frame.replaceChildren(document.importNode(picture, true));
  };
  draw();
  return () => { clearTimeout(timer); timer = setTimeout(draw, 200); };
}

const choice = (options, value, onchange) => {
  const select = make("select", {}, ...options.map(([id, label]) => make("option", { value: id, textContent: label })));
  select.value = value;
  select.onchange = () => onchange(select.value);
  return select;
};
const small = (title, sign, onclick) => make("button", { type: "button", title, ariaLabel: title, textContent: sign, onclick });


function math(doc, box, changed) {
  const redraw = preview(doc, box);
  const list = make("div", { className: "list" });
  const draw = () => list.replaceChildren(...doc.math.equations.map((equation) => {
    const row = make("div", {},
      make("textarea", { value: equation.latex, rows: 2, spellcheck: false, ariaLabel: "LaTeX", oninput: (e) => {
        equation.latex = e.target.value;
        equation.confidence = 1;
        row.classList.remove("unsure");
        changed();
        redraw();
      } }),
      small("Delete", "\u00d7", () => {
        doc.math.equations = doc.math.equations.filter((x) => x !== equation);
        draw(); changed(); redraw();
      }));
    row.classList.toggle("unsure", equation.confidence < UNSURE_BELOW);
    return row;
  }));
  draw();
  box.append(make("h2", { textContent: "LaTeX" }), list,
    make("div", { className: "tools" }, make("button", { type: "button", textContent: "Add equation", onclick: () => {
      doc.math.equations.push({ latex: "", confidence: 1 });
      draw();
      list.lastChild.firstChild.focus();
    } })));
}

// "14,5" and "14.5" are the same number; "1,200" is a thousand.
function toNumber(text) {
  const plain = text.trim().replace(/\s/g, "");
  const value = Number(/^-?\d{1,3}(,\d{3})+(\.\d+)?$/.test(plain) ? plain.replace(/,/g, "") : plain.replace(",", "."));
  return plain && Number.isFinite(value) ? value : null;
}

function chart(doc, box, changed) {
  const c = doc.chart;
  const redraw = preview(doc, box);
  const grid = make("table");
  const cell = (text, write, unsure) => {
    const td = make("td", { textContent: text, contentEditable: "plaintext-only" });
    td.classList.toggle("unsure", !!unsure);
    td.oninput = () => { write(td.innerText.trim()); td.classList.remove("unsure"); changed(); redraw(); };
    td.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); td.oninput(); td.blur(); } };
    return td;
  };
  const draw = () => grid.replaceChildren(
    make("tr", {}, cell(c.x_label, (t) => { c.x_label = t; }),
      ...c.series.map((s) => cell(s.name || (c.series.length === 1 ? c.y_label : ""), (t) => { s.name = t; }))),
    ...c.categories.map((name, i) => make("tr", {}, cell(name, (t) => { c.categories[i] = t; }),
      ...c.series.map((s) => {
        const point = s.points[i];
        return cell(point.value ?? "", (t) => { point.value = toNumber(t); point.confidence = 1; }, point.confidence < UNSURE_BELOW);
      }))));
  draw();
  const field = (label, key) => make("label", {}, label,
    make("input", { value: c[key], oninput: (e) => { c[key] = e.target.value; redraw(); } }));
  box.append(
    make("p", { className: "hint", textContent: "Values are measured on the drawing, so they are estimates." }),
    make("div", { className: "fields" },
      make("label", {}, "Type", choice([["bar", "Bars"], ["line", "Line"]], c.kind, (v) => { c.kind = v; redraw(); })),
      field("Title", "title"), field("Vertical axis", "y_label")),
    grid,
    make("div", { className: "tools" },
      make("button", { type: "button", textContent: "Add row", onclick: () => {
        c.categories.push("");
        for (const s of c.series) s.points.push({ value: null, confidence: 1 });
        draw(); redraw();
      } }),
      make("button", { type: "button", textContent: "Delete last row", onclick: () => {
        if (c.categories.length < 2) return;
        c.categories.pop();
        for (const s of c.series) s.points.pop();
        draw(); changed(); redraw();
      } })));
}

// ---------------------------------------------------------------- text: a small word processor (vendor/quill)
const FONTS = { serif: "Serif", sans: "Sans", mono: "Mono", hand: "Hand" };
const SIZES = [10, 12, 14, 18, 24, 32];
let quillReady = false;
function setupQuill() {
  if (quillReady) return;
  quillReady = true;
  const Font = Quill.import("attributors/class/font");
  Font.whitelist = Object.keys(FONTS);
  Quill.register(Font, true);
  const Size = Quill.import("attributors/style/size");
  Size.whitelist = SIZES.map((s) => `${s}pt`);
  Quill.register(Size, true);
  const { ClassAttributor, Scope } = Quill.import("parchment");
  Quill.register(new ClassAttributor("unsure", "unsure", { scope: Scope.BLOCK }), true); // class "unsure-yes"
}

// "#abc", "#aabbcc" or "rgb(1, 2, 3)" -> "#aabbcc"; anything else is dropped.
function hex(color) {
  if (!color) return null;
  let m = /^#([0-9a-f]{3})$/i.exec(color);
  if (m) return `#${[...m[1]].map((c) => c + c).join("")}`.toLowerCase();
  if (/^#[0-9a-f]{6}$/i.test(color)) return color.toLowerCase();
  m = /^rgba?\((\d+),\s*(\d+),\s*(\d+)/i.exec(color);
  return m ? `#${m.slice(1, 4).map((v) => Number(v).toString(16).padStart(2, "0")).join("")}` : null;
}

function toDelta(blocks) {
  const ops = [];
  for (const block of blocks) {
    const runs = block.runs?.length ? block.runs : [{ text: block.text }];
    for (const r of runs) {
      const attributes = {};
      for (const key of ["bold", "italic", "underline"]) if (r[key]) attributes[key] = true;
      if (r.color) attributes.color = r.color;
      if (r.font) attributes.font = r.font;
      if (r.size) attributes.size = `${r.size}pt`;
      if (r.text) ops.push({ insert: r.text.replace(/\n/g, " "), attributes });
    }
    const line = { heading: { header: 1 }, bullet: { list: "bullet" }, number: { list: "ordered" } }[block.kind] || {};
    if (block.confidence < UNSURE_BELOW) line.unsure = "yes";
    ops.push({ insert: "\n", attributes: line });
  }
  return { ops };
}

function fromDelta(delta) {
  const blocks = [];
  delta.eachLine((line, attributes) => {
    const runs = [];
    for (const op of line.ops) {
      if (typeof op.insert !== "string") continue;
      const a = op.attributes || {}, run = { text: op.insert };
      for (const key of ["bold", "italic", "underline"]) if (a[key]) run[key] = true;
      if (hex(a.color)) run.color = hex(a.color);
      if (FONTS[a.font]) run.font = a.font;
      const size = parseInt(a.size, 10);
      if (size >= 8 && size <= 48) run.size = size;
      runs.push(run);
    }
    const text = runs.map((r) => r.text).join("");
    if (!text.trim()) return;
    const kind = attributes.header ? "heading" : attributes.list === "ordered" ? "number" : attributes.list ? "bullet" : "paragraph";
    const styled = runs.some((r) => Object.keys(r).length > 1);
    blocks.push({ kind, text, confidence: attributes.unsure ? 0.5 : 1, runs: styled ? runs : [] });
  });
  return blocks;
}

function text(doc, box, changed) {
  setupQuill();
  const writer = make("div", { className: "writer" });
  const area = make("div");
  writer.append(area);
  box.append(writer);
  const quill = new Quill(area, {
    theme: "snow",
    formats: ["bold", "italic", "underline", "color", "font", "size", "header", "list", "unsure"],
    modules: { toolbar: [
      [{ font: [false, ...Object.keys(FONTS)] }, { size: [false, ...SIZES.map((s) => `${s}pt`)] }],
      ["bold", "italic", "underline", { color: [] }],
      [{ header: 1 }, { list: "bullet" }, { list: "ordered" }],
      ["clean"]] },
  });
  quill.setContents(toDelta(doc.text.blocks), "silent");
  quill.history.clear();
  quill.on("text-change", (delta, old, source) => {
    if (source === "user") { // a line the user touched counts as checked
      let at = 0;
      for (const op of delta.ops) {
        if (op.retain && !op.attributes) { at += op.retain; continue; }
        const length = op.retain || (typeof op.insert === "string" ? op.insert.length : 1);
        quill.formatLine(at, Math.max(1, op.delete ? 1 : length), "unsure", false, "silent");
        if (!op.delete) at += length;
      }
    }
    doc.text.blocks = fromDelta(quill.getContents());
    changed();
  });
}

// ---------------------------------------------------------------- code: a code editor (vendor/codemirror)
const LANGUAGES = [["python", "Python"], ["java", "Java"], ["c", "C"], ["cpp", "C++"], ["csharp", "C#"], ["javascript", "JavaScript"],
  ["typescript", "TypeScript"], ["html", "HTML"], ["css", "CSS"], ["sql", "SQL"], ["php", "PHP"], ["ruby", "Ruby"], ["go", "Go"],
  ["rust", "Rust"], ["kotlin", "Kotlin"], ["swift", "Swift"], ["r", "R"], ["matlab", "MATLAB"], ["bash", "Shell"],
  ["pascal", "Pascal"], ["other", "Other or pseudo-code"]];
const MODES = { python: "python", java: "text/x-java", c: "text/x-csrc", cpp: "text/x-c++src", csharp: "text/x-csharp",
  javascript: "javascript", typescript: "application/typescript", html: "htmlmixed", css: "css", sql: "text/x-sql",
  php: "text/x-php", ruby: "ruby", go: "go", rust: "rust", kotlin: "text/x-kotlin", swift: "swift", r: "r", matlab: "octave",
  bash: "shell", pascal: "pascal" };

function code(doc, box, changed) {
  const c = doc.code;
  const area = make("div", { className: "coder" });
  const status = make("p", { className: "hint status" });
  box.append(make("div", { className: "fields" }, make("label", {}, "Language", choice(LANGUAGES, c.language, (value) => {
    c.language = value;
    editor.setOption("mode", MODES[value] ?? null);
    changed();
    check();
  }))), area, status);
  const editor = CodeMirror(area, {
    value: c.lines.map((line) => line.text).join("\n"), mode: MODES[c.language] ?? null, lineNumbers: true,
    indentUnit: 4, tabSize: 4, indentWithTabs: false, matchBrackets: true, viewportMargin: Infinity, spellcheck: false,
    extraKeys: { Tab: (cm) => cm.execCommand(cm.somethingSelected() ? "indentMore" : "insertSoftTab"), "Shift-Tab": "indentLess" },
  });
  c.lines.forEach((line, i) => { if (line.confidence < UNSURE_BELOW) editor.addLineClass(i, "background", "unsure"); });
  let marked = null, timer, turn = 0;
  const check = () => { // tells the user where the code cannot be right; it is never run, and never changed
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++turn;
      const answer = await fetch("/api/check-code", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(c) }).then((r) => r.ok ? r.json() : null).catch(() => null);
      if (mine !== turn || !answer) return;
      if (marked !== null) editor.removeLineClass(marked, "wrap", "problem");
      marked = answer.line ? answer.line - 1 : null;
      if (marked !== null && marked < editor.lineCount()) editor.addLineClass(marked, "wrap", "problem");
      status.classList.toggle("bad", !!answer.line);
      status.textContent = answer.line ? `Line ${answer.line}: ${answer.message}`
        : c.language === "other" ? "" : "No syntax problem found. PaperOS only reads the code, it never runs it.";
    }, 300);
  };
  editor.on("change", (cm, change) => { // a line the user touched counts as checked
    const last = change.from.line + Math.max(change.text.length, change.removed.length) - 1;
    for (let i = change.from.line; i <= Math.min(last, cm.lineCount() - 1); i++) cm.removeLineClass(i, "background", "unsure");
    const lines = [];
    cm.eachLine((handle) => { // a callback that returns something stops eachLine
      lines.push({ text: handle.text, confidence: /\bunsure\b/.test(handle.bgClass || "") ? 0.5 : 1 });
    });
    c.lines = lines;
    changed();
    check();
  });
  new ResizeObserver(() => { // drawn while hidden or detached, it measured nothing and showed no highlights
    editor.refresh();
    changed();
  }).observe(area);
  check();
}

const NAMES = { table: "Table", diagram: "Diagram", math: "Equations", chart: "Chart", text: "Text", code: "Code", image: "Photo" };
const KEEP = [["reading", "Keep the reading"], ["photo", "Keep the photo"], ["both", "Keep both"]];

// Cuts one region out of the photo shown next to the result (the page-th one when there are several).
function cutOut({ x, y, w, h }, page = 0) {
  const photo = document.querySelectorAll("#work figure img")[page] || document.querySelector("#photo"), pad = 0.02;
  const left = Math.max(0, x - pad), top = Math.max(0, y - pad);
  const width = Math.min(1, x + w + pad) - left, height = Math.min(1, y + h + pad) - top;
  const canvas = make("canvas", { width: Math.ceil(width * photo.naturalWidth), height: Math.ceil(height * photo.naturalHeight) });
  canvas.getContext("2d").drawImage(photo, -left * photo.naturalWidth, -top * photo.naturalHeight);
  return canvas.toDataURL("image/jpeg", 0.85).split(",")[1];
}

// Every part keeps its own editor and its own downloads.
function mixed(doc, box, changed, partDownloads) {
  const sections = doc.parts.map((part) => {
    const title = make("h2");
    const content = make("div", { className: "content" });
    const kept = make("div", { className: "kept" });
    const showKept = () => {
      content.hidden = part.show === "photo";
      kept.replaceChildren(...(part.show === "reading" ? [] : [
        ...(part.note ? [make("p", { className: "note unsure", textContent: part.note })] : []),
        make("img", { src: `data:image/jpeg;base64,${part.picture}`, alt: "This part of your photo" })]));
    };
    const keep = part.type !== "image" && (part.box || part.picture) ? [choice(KEEP, part.show, (value) => {
      part.show = value;
      part.note = ""; // the user has compared them and decided
      if (value !== "reading") part.picture ||= cutOut(part.box, part.page);
      showKept();
      changed();
    })] : [];
    if (keep[0]) keep[0].ariaLabel = "Keep";
    const own = partDownloads(part, () => doc.parts.indexOf(part) + 1);
    const section = make("section", { className: "part" },
      make("div", { className: "bar" }, title, ...keep,
        small("Move up", "\u2191", () => move(part, -1)),
        small("Move down", "\u2193", () => move(part, 1)),
        small("Delete part", "\u00d7", () => { doc.parts = doc.parts.filter((p) => p !== part); arrange(); changed(); })),
      kept, content,
      ...(own.length ? [make("div", { className: "tools" }, make("span", { className: "hint", textContent: "Only this part:" }), ...own)] : []));
    editors[part.type]?.(part, content, changed);
    showKept();
    return { part, section, title };
  });
  function move(part, step) {
    const from = doc.parts.indexOf(part), to = from + step;
    if (to < 0 || to >= doc.parts.length) return;
    doc.parts.splice(to, 0, ...doc.parts.splice(from, 1));
    part.beside = false; // from now on the order counts, not the place on paper
    arrange();
  }
  function arrange() {
    box.replaceChildren(...doc.parts.map((part, i) => {
      const { section, title } = sections.find((s) => s.part === part);
      const photos = new Set(doc.parts.map((p) => p.page || 0)).size;
      title.textContent = `${i + 1}. ${NAMES[part.type]}${photos > 1 ? ` \u00b7 photo ${(part.page || 0) + 1}` : ""}`;
      return section;
    }));
  }
  arrange();
}

export const editors = { table, diagram, math, chart, text, code, mixed };
