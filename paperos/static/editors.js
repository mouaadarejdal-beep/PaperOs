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

export const editors = { table };
