// The table editor: a small spreadsheet. Merged cells stay merged when rows and columns come and go.
import { tableIsRtl } from "./direction.js";
const UNSURE_BELOW = 0.8;
const blank = (text = "") => ({ text, colspan: 1, rowspan: 1, confidence: 1 });

// Rows hold only the cells that start there, like HTML. This gives every cell its real place.
function placed(rows) {
  const taken = new Set(), out = [];
  rows.forEach((row, r) => {
    let c = 0;
    for (const cell of row) {
      while (taken.has(`${r},${c}`)) c++;
      out.push({ r, c, cell });
      for (let i = 0; i < cell.rowspan; i++) for (let j = 0; j < cell.colspan; j++) taken.add(`${r + i},${c + j}`);
      c += cell.colspan;
    }
  });
  return out;
}
const AXES = { row: ["r", "rowspan"], column: ["c", "colspan"] };
const length = (places, axis) => Math.max(0, ...places.map((p) => p[AXES[axis][0]] + p.cell[AXES[axis][1]]));

// Back to rows; places that no cell covers get an empty one.
function toRows(places, height, width) {
  const taken = new Set();
  for (const { r, c, cell } of places) {
    for (let i = 0; i < cell.rowspan; i++) for (let j = 0; j < cell.colspan; j++) taken.add(`${r + i},${c + j}`);
  }
  for (let r = 0; r < height; r++) for (let c = 0; c < width; c++) if (!taken.has(`${r},${c}`)) places.push({ r, c, cell: blank() });
  return Array.from({ length: height }, (_, r) => places.filter((p) => p.r === r).sort((a, b) => a.c - b.c).map((p) => p.cell));
}

export function insertLine(rows, axis, at) {
  const [place, span] = AXES[axis], places = placed(rows);
  const height = length(places, "row"), width = length(places, "column");
  for (const p of places) {
    if (p[place] >= at) p[place]++;
    else if (p[place] + p.cell[span] > at) p.cell[span]++;
  }
  return toRows(places, height + (axis === "row"), width + (axis === "column"));
}

export function deleteLine(rows, axis, at) {
  const [place, span] = AXES[axis], places = placed(rows);
  const height = length(places, "row"), width = length(places, "column");
  if ((axis === "row" ? height : width) < 2) return rows;
  const kept = places.filter((p) => p[place] !== at || p.cell[span] > 1);
  for (const p of kept) {
    if (p[place] > at) p[place]--;
    else if (p[place] + p.cell[span] > at) p.cell[span]--;
  }
  return toRows(kept, height - (axis === "row"), width - (axis === "column"));
}

function make(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

export function table(doc, box, changed) {
  const t = doc.table;
  const grid = make("table");
  let active = null; // { r, c } of the cell being edited
  const history = [JSON.stringify(t.rows)];
  let at = 0;

  function commit() {
    const now = JSON.stringify(t.rows);
    if (now === history[at]) return;
    history.splice(at + 1, Infinity, now);
    at++;
    changed();
  }
  function travel(step) {
    commit();
    if (!history[at + step]) return;
    at += step;
    t.rows = JSON.parse(history[at]);
    draw();
    focus(active);
    changed();
  }
  const cellAt = (r, c) => [...grid.querySelectorAll("td")].find((td) =>
    r >= td.place.r && r < td.place.r + td.rowSpan && c >= td.place.c && c < td.place.c + td.colSpan);
  function focus(place) {
    const td = place && cellAt(place.r, place.c);
    if (!td) return false;
    td.focus();
    getSelection().selectAllChildren(td);
    return true;
  }

  function draw() {
    const places = placed(t.rows);
    grid.dir = tableIsRtl(t.rows) ? "rtl" : "ltr"; // the first column of an Arabic table is on the right
    grid.replaceChildren(...t.rows.map((_, r) => make("tr", {}, ...places.filter((p) => p.r === r).map(drawCell))));
  }
  function drawCell({ r, c, cell }) {
    const td = make("td", { colSpan: cell.colspan, rowSpan: cell.rowspan, textContent: cell.text, contentEditable: "plaintext-only", dir: "auto" });
    td.place = { r, c };
    td.classList.toggle("unsure", cell.confidence < UNSURE_BELOW);
    const confirm = () => { // typing in a cell, or Enter on it, means the user checked it
      cell.text = td.innerText.trim();
      cell.confidence = 1;
      td.classList.remove("unsure");
      changed();
    };
    let before = cell.text;
    td.onfocus = () => { active = { r, c }; before = cell.text; };
    td.oninput = confirm;
    td.onblur = commit;
    td.onpaste = (e) => paste(e, r, c);
    td.onkeydown = (e) => {
      const key = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && (key === "z" || key === "y")) {
        if (cell.text !== before) return; // still typing here: the browser undoes the letters
        e.preventDefault();
        travel(key === "y" || e.shiftKey ? 1 : -1);
      } else if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        confirm();
        if (!focus({ r: r + cell.rowspan, c })) td.blur();
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (cell.text.includes("\n")) return;
        e.preventDefault();
        focus({ r: e.key === "ArrowUp" ? r - 1 : r + cell.rowspan, c });
      }
    };
    return td;
  }

  // Cells copied from Excel or Google Sheets fill as many cells here.
  function paste(event, r, c) {
    const text = event.clipboardData.getData("text/plain").replace(/\r\n?/g, "\n").replace(/\n$/, "");
    if (!/[\t\n]/.test(text)) return;
    event.preventDefault();
    const lines = text.split("\n").slice(0, 500).map((line) => line.split("\t").slice(0, 100));
    const height = r + lines.length, width = c + Math.max(...lines.map((line) => line.length));
    while (length(placed(t.rows), "row") < height) t.rows = insertLine(t.rows, "row", length(placed(t.rows), "row"));
    while (length(placed(t.rows), "column") < width) t.rows = insertLine(t.rows, "column", length(placed(t.rows), "column"));
    const cells = new Map(placed(t.rows).map((p) => [`${p.r},${p.c}`, p.cell]));
    lines.forEach((line, i) => line.forEach((value, j) => {
      const cell = cells.get(`${r + i},${c + j}`);
      if (cell) Object.assign(cell, { text: value.trim(), confidence: 1 });
    }));
    commit();
    draw();
    focus({ r, c });
  }

  draw();
  const tool = (label, title, act) => make("button", {
    type: "button", textContent: label, title,
    onmousedown: (e) => e.preventDefault(), // keeps the cell focused
    onclick: () => {
      commit();
      const places = placed(t.rows);
      act(active || { r: length(places, "row") - 1, c: length(places, "column") - 1 });
      commit();
      draw();
      focus(active);
    },
  });
  box.append(grid, make("div", { className: "tools" },
    tool("+ Row", "Add a row below this cell", ({ r, c }) => { t.rows = insertLine(t.rows, "row", r + 1); active = { r: r + 1, c }; }),
    tool("+ Column", "Add a column right of this cell", ({ r, c }) => { t.rows = insertLine(t.rows, "column", c + 1); active = { r, c: c + 1 }; }),
    tool("Delete row", "Delete the row of this cell", ({ r, c }) => { t.rows = deleteLine(t.rows, "row", r); active = { r: Math.max(0, r - 1), c }; }),
    tool("Delete column", "Delete the column of this cell", ({ r, c }) => { t.rows = deleteLine(t.rows, "column", c); active = { r, c: Math.max(0, c - 1) }; })));
}
