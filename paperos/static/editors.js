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

const SHAPES = [["rectangle", "Rectangle"], ["rounded", "Rounded"], ["ellipse", "Circle"], ["diamond", "Diamond"],
  ["cylinder", "Database"], ["person", "Person"], ["text", "Text only"]];
const ARROWS = [["forward", "\u2192"], ["both", "\u2194"], ["none", "\u2014"]];

function diagram(doc, box, changed) {
  const d = doc.diagram;
  const redraw = preview(doc, box);
  const nodes = make("div", { className: "list nodes" });
  const edges = make("div", { className: "list edges" });

  // One line of a list. Any change in it means the user has checked it.
  function line(item, ...fields) {
    const row = make("div", {}, ...fields);
    row.classList.toggle("unsure", item.confidence < UNSURE_BELOW);
    const checked = () => { item.confidence = 1; row.classList.remove("unsure"); changed(); redraw(); };
    row.addEventListener("input", checked);
    return row;
  }
  const refresh = () => { draw(); changed(); redraw(); };

  function draw() {
    const names = d.nodes.map((n, i) => [n.id, n.text || `(shape ${i + 1})`]);
    nodes.replaceChildren(...d.nodes.map((n) => line(n,
      make("input", { value: n.text, ariaLabel: "Label", oninput: (e) => {
        n.text = e.target.value;
        for (const option of edges.querySelectorAll("option")) if (option.value === n.id) option.textContent = n.text;
      } }),
      choice(SHAPES, n.shape, (v) => { n.shape = v; redraw(); }),
      small("Delete", "\u00d7", () => {
        d.nodes = d.nodes.filter((x) => x !== n);
        d.edges = d.edges.filter((e) => e.source !== n.id && e.target !== n.id);
        refresh();
      }))));
    edges.replaceChildren(...d.edges.map((e) => line(e,
      choice(names, e.source, (v) => { e.source = v; redraw(); }),
      choice(ARROWS, e.arrow, (v) => { e.arrow = v; redraw(); }),
      choice(names, e.target, (v) => { e.target = v; redraw(); }),
      make("input", { value: e.label, placeholder: "label", ariaLabel: "Arrow label", oninput: (ev) => { e.label = ev.target.value; } }),
      small("Reverse", "\u21c4", () => { [e.source, e.target, e.confidence] = [e.target, e.source, 1]; refresh(); }),
      small("Delete", "\u00d7", () => { d.edges = d.edges.filter((x) => x !== e); refresh(); }))));
  }

  draw();
  box.append(
    make("h2", { textContent: "Shapes" }), nodes,
    make("div", { className: "tools" }, make("button", { type: "button", textContent: "Add shape", onclick: () => {
      const bottom = Math.max(0, ...d.nodes.map((n) => n.y + n.h));
      d.nodes.push({ id: crypto.randomUUID(), text: "New", shape: "rectangle", x: 20, y: bottom + 40, w: 120, h: 60, confidence: 1 });
      refresh();
    } })),
    make("h2", { textContent: "Arrows" }), edges,
    make("div", { className: "tools" }, make("button", { type: "button", textContent: "Add arrow", onclick: () => {
      if (d.nodes.length < 2) return;
      d.edges.push({ source: d.nodes[0].id, target: d.nodes[1].id, label: "", arrow: "forward", confidence: 1 });
      refresh();
    } })));
}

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

const BLOCKS = [["heading", "Heading"], ["paragraph", "Paragraph"], ["bullet", "Bullet"], ["number", "Numbered"]];

function text(doc, box, changed) {
  const list = make("div", { className: "list text" });
  const draw = () => list.replaceChildren(...doc.text.blocks.map((block) => {
    const row = make("div", {},
      choice(BLOCKS, block.kind, (v) => { block.kind = v; row.dataset.kind = v; }),
      make("textarea", { value: block.text, rows: Math.max(1, Math.ceil(block.text.length / 48)), ariaLabel: "Text", oninput: (e) => {
        block.text = e.target.value;
        block.confidence = 1;
        row.classList.remove("unsure");
        changed();
      } }),
      small("Delete", "\u00d7", () => { doc.text.blocks = doc.text.blocks.filter((x) => x !== block); draw(); changed(); }));
    row.dataset.kind = block.kind;
    row.classList.toggle("unsure", block.confidence < UNSURE_BELOW);
    return row;
  }));
  draw();
  box.append(list, make("div", { className: "tools" }, make("button", { type: "button", textContent: "Add paragraph", onclick: () => {
    doc.text.blocks.push({ kind: "paragraph", text: "", confidence: 1 });
    draw();
    list.lastChild.querySelector("textarea").focus();
  } })));
}

const NAMES = { table: "Table", diagram: "Diagram", math: "Equations", chart: "Chart", text: "Text" };

// Every part keeps its own editor and its own downloads.
function mixed(doc, box, changed, partDownloads) {
  const sections = doc.parts.map((part) => {
    const title = make("h2");
    const content = make("div", { className: "content" });
    const section = make("section", { className: "part" },
      make("div", { className: "bar" }, title,
        small("Move up", "\u2191", () => move(part, -1)),
        small("Move down", "\u2193", () => move(part, 1)),
        small("Delete part", "\u00d7", () => { doc.parts = doc.parts.filter((p) => p !== part); arrange(); changed(); })),
      content,
      make("div", { className: "tools" }, make("span", { className: "hint", textContent: "Only this part:" }),
        ...partDownloads(part, () => doc.parts.indexOf(part) + 1)));
    editors[part.type](part, content, changed);
    return { part, section, title };
  });
  function move(part, step) {
    const from = doc.parts.indexOf(part), to = from + step;
    if (to < 0 || to >= doc.parts.length) return;
    doc.parts.splice(to, 0, ...doc.parts.splice(from, 1));
    arrange();
  }
  function arrange() {
    box.replaceChildren(...doc.parts.map((part, i) => {
      const { section, title } = sections.find((s) => s.part === part);
      title.textContent = `${i + 1}. ${NAMES[part.type]}`;
      return section;
    }));
  }
  arrange();
}

export const editors = { table, diagram, math, chart, text, mixed };
