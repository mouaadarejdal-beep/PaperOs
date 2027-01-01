// The diagram editor: a whiteboard drawn with JointJS (vendor/joint). The diagram in the middle JSON stays the only
// source of truth: every change is written into `doc.diagram`, and the board is drawn again from it.
import { openDrawio } from "./drawio.js";

const UNSURE_BELOW = 0.8;
const INK = "#1b2040";
const FONT = "Segoe UI, Arial, sans-serif";
// Name, little picture for the toolbar (SVG path in a 20 x 20 box), label.
const SHAPES = [
  ["rectangle", "M3 5h14v10H3z", "Rectangle"],
  ["rounded", "M6 5h8a3 3 0 0 1 3 3v4a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V8a3 3 0 0 1 3-3z", "Rounded box"],
  ["ellipse", "M10 4c4.4 0 7.5 2.7 7.5 6s-3.1 6-7.5 6-7.5-2.7-7.5-6 3.1-6 7.5-6z", "Circle"],
  ["diamond", "M10 2.5 17.5 10 10 17.5 2.5 10z", "Diamond"],
  ["cylinder", "M4 5.5c0-1.4 2.7-2.5 6-2.5s6 1.1 6 2.5v9c0 1.4-2.7 2.5-6 2.5s-6-1.1-6-2.5zM4 5.5c0 1.4 2.7 2.5 6 2.5s6-1.1 6-2.5", "Database"],
  ["person", "M10 2.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5zM10 7.5v5.5M5 10h10M6 17.5l4-4.5 4 4.5", "Person"],
  ["text", "M5 5h10M10 5v11M7.5 16h5", "Text only"]];
const icon = (d) => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("width", "20");
  svg.setAttribute("height", "20");
  svg.innerHTML = `<path d="${d}" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>`;
  return svg;
};
const FILLS = [null, "#fde3c6", "#ffd6d6", "#fff1b8", "#d7f5dd", "#d9e6ff", "#eadcff", "#e8e8e8"];
const LINES = [null, "#e5484d", "#f59e0b", "#16a34a", "#2563eb", "#7c3aed", "#6b7280"];
const ARROWS = [["forward", "\u2192 one way"], ["both", "\u2194 both ways"], ["none", "\u2014 no head"]];

function make(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
const button = (label, title, onclick) => make("button", { type: "button", textContent: label, title, ariaLabel: title, onclick });

let defined = false;
function defineShapes() {
  if (defined) return;
  defined = true;
  joint.dia.Element.define("paperos.Person", {
    attrs: {
      hit: { width: "calc(w)", height: "calc(h)", fill: "transparent" },
      head: { cx: "calc(0.5*w)", cy: "calc(0.15*h)", r: "calc(0.15*h)", strokeWidth: 1.5 },
      body: { d: "M calc(0.5*w) calc(0.3*h) V calc(0.65*h) M 0 calc(0.42*h) H calc(w) M 0 calc(h) L calc(0.5*w) calc(0.65*h) L calc(w) calc(h)",
        fill: "none", strokeWidth: 1.5 },
      label: { x: "calc(0.5*w)", y: "calc(h+8)", textAnchor: "middle", textVerticalAnchor: "top", fontSize: 17, fontFamily: FONT },
    },
  }, {
    markup: [{ tagName: "rect", selector: "hit" }, { tagName: "circle", selector: "head" }, { tagName: "path", selector: "body" },
      { tagName: "text", selector: "label" }],
  });
}

// One letter size for the whole diagram, worked out as in exporters/diagram.py: the largest with which every label fits.
function letterSize(nodes) {
  const labels = nodes.filter((n) => n.text?.trim() && n.shape !== "person");
  if (!labels.some((n) => n.shape !== "text")) return 17;
  const fits = (n, size) => {
    const room = n.shape === "ellipse" ? n.w * 0.8 : n.shape === "diamond" ? n.w * 0.65 : n.shape === "text" ? n.w * 1.15 : n.w - 8;
    const wide = (words) => words.length * size * 0.56;
    let lines = 0, longest = 0;
    for (const paragraph of n.text.split("\n")) {
      let line = "";
      for (const word of paragraph.split(/\s+/).filter(Boolean)) {
        longest = Math.max(longest, wide(word));
        if (line && wide(`${line} ${word}`) > room) { lines++; line = word; } else line = line ? `${line} ${word}` : word;
      }
      if (line) lines++;
    }
    return longest <= room && lines * size * 1.24 <= n.h * ({ ellipse: 0.75, diamond: 0.6, text: 1.3 }[n.shape] || 0.9);
  };
  for (let size = 22; size > 9; size--) if (labels.every((n) => fits(n, size))) return size;
  return 9;
}

function element(n, size = 17) {
  const { shapes } = joint;
  const ink = n.stroke || INK;
  const hollow = n.shape === "ellipse" && !n.text; // Venn circles must not hide each other
  const body = { stroke: ink, strokeWidth: 1.5, fill: hollow ? (n.fill || "transparent") : (n.fill || "#ffffff"), fillOpacity: hollow && n.fill ? 0.35 : 1 };
  const label = { text: n.text, fill: ink, fontSize: size, fontFamily: FONT, textWrap: { width: "calc(w-12)", height: null } };
  const common = { id: `n:${n.id}`, position: { x: n.x, y: n.y }, size: { width: n.w, height: n.h } };
  switch (n.shape) {
    case "rounded": return new shapes.standard.Rectangle({ ...common, attrs: { body: { ...body, rx: 10, ry: 10 }, label } });
    case "ellipse": return new shapes.standard.Ellipse({ ...common, attrs: { body, label: { ...label, textWrap: { width: "calc(0.8*w)" } } } });
    case "diamond": return new shapes.standard.Path({ ...common, attrs: {
      body: { ...body, d: "M calc(0.5*w) 0 L calc(w) calc(0.5*h) L calc(0.5*w) calc(h) L 0 calc(0.5*h) Z" },
      label: { ...label, textWrap: { width: "calc(0.65*w)" } } } });
    case "cylinder": return new shapes.standard.Cylinder({ ...common, attrs: { body, top: { ...body }, label } });
    case "person": return new joint.shapes.paperos.Person({ ...common, attrs: { head: { stroke: ink, fill: n.fill || "#ffffff" }, body: { stroke: ink },
      label: { text: n.text, fill: ink, fontSize: size } } });
    case "text": return new shapes.standard.Rectangle({ ...common, attrs: { body: { fill: n.fill || "transparent", stroke: "none" }, label } });
    default: return new shapes.standard.Rectangle({ ...common, attrs: { body, label } });
  }
}

function link(e, i) {
  const color = e.color || INK;
  const head = { type: "path", d: "M 11 -5 0 0 11 5 z", fill: color, stroke: color };
  return new joint.shapes.standard.Link({
    id: `e:${i}`, source: { id: `n:${e.source}` }, target: { id: `n:${e.target}` },
    attrs: { line: { stroke: color, strokeWidth: 1.5, strokeDasharray: e.dashed ? "8 5" : null,
      targetMarker: e.arrow === "none" ? { type: "path", d: "" } : head, sourceMarker: e.arrow === "both" ? head : { type: "path", d: "" } } },
    vertices: (e.via || []).map(([x, y]) => ({ x, y })), connector: { name: e.via?.length ? "smooth" : "straight" },
    labels: e.label ? [{ attrs: { text: { text: e.label, fill: color, fontSize: 15, fontFamily: FONT }, rect: { fill: "#ffffff" } } }] : [],
  });
}

// Drag the handle in the bottom-right corner to resize a shape.
function resizeTool() {
  const Resize = joint.elementTools.Control.extend({
    getPosition(view) {
      const { width, height } = view.model.size();
      return { x: width, y: height };
    },
    setPosition(view, point) {
      view.model.resize(Math.max(20, point.x), Math.max(20, point.y));
    },
  });
  return new Resize({ handleAttributes: { fill: "#5b3df5", stroke: "#ffffff", "stroke-width": 2, cursor: "nwse-resize" } });
}

export function diagram(doc, box, changed) {
  defineShapes();
  const d = doc.diagram;
  const board = make("div", { className: "board", tabIndex: 0 });
  const canvas = make("div", { className: "canvas" });
  const context = make("div", { className: "float context", hidden: true });
  const zoomText = make("output", { textContent: "100%" });
  board.append(canvas, context);
  box.append(board);

  const graph = new joint.dia.Graph({}, { cellNamespace: joint.shapes });
  const paper = new joint.dia.Paper({
    el: canvas, model: graph, width: "100%", height: "100%", gridSize: 1, async: false,
    cellViewNamespace: joint.shapes, background: { color: "transparent" },
    interactive: { labelMove: false, linkMove: false, vertexAdd: false },
    defaultConnectionPoint: { name: "boundary" }, defaultConnector: { name: "straight" },
    defaultLink: () => new joint.shapes.standard.Link({ attrs: { line: { stroke: INK, strokeWidth: 1.5 } } }),
    linkPinning: false, snapLinks: { radius: 40 }, markAvailable: true,
    validateConnection: (from, fromMagnet, to) => Boolean(to && to.model.isElement()),
  });

  // ---------------------------------------------------------------- history
  const history = [JSON.stringify(d)];
  let at = 0;
  function commit() {
    history.splice(at + 1, Infinity, JSON.stringify(d));
    at = history.length - 1;
    changed();
  }
  function travel(step) {
    if (!history[at + step]) return;
    at += step;
    Object.assign(d, JSON.parse(history[at]));
    selected = null;
    draw();
    changed();
  }

  // ---------------------------------------------------------------- drawing
  let selected = null; // { node } or { edge }
  let drawing = false;
  function draw() {
    drawing = true;
    const ids = new Set(d.nodes.map((n) => n.id)), size = letterSize(d.nodes);
    graph.resetCells([...d.nodes.map((n) => element(n, size)),
      ...d.edges.map((e, i) => (ids.has(e.source) && ids.has(e.target) ? link(e, i) : null)).filter(Boolean)]);
    drawing = false;
    for (const n of d.nodes) paper.findViewByModel(`n:${n.id}`)?.el.classList.toggle("unsure", n.confidence < UNSURE_BELOW);
    d.edges.forEach((e, i) => paper.findViewByModel(`e:${i}`)?.el.classList.toggle("unsure", e.confidence < UNSURE_BELOW));
    if (selected?.node && !d.nodes.includes(selected.node)) selected = null;
    if (selected?.edge && !d.edges.includes(selected.edge)) selected = null;
    showSelection();
  }

  const nodeOf = (cell) => d.nodes.find((n) => `n:${n.id}` === cell.id);
  const edgeOf = (cell) => d.edges[Number(String(cell.id).slice(2))];

  // The board writes moves and sizes straight into the diagram, and keeps them once the mouse is let go.
  let moved = false;
  graph.on("change:position change:size", (cell) => {
    const n = !drawing && cell.isElement() && nodeOf(cell);
    if (!n) return;
    Object.assign(n, cell.position(), { w: cell.size().width, h: cell.size().height });
    d.edges.forEach((e, i) => { // the curve was drawn for the old place
      if (!e.via?.length || (e.source !== n.id && e.target !== n.id)) return;
      e.via = [];
      graph.getCell(`e:${i}`)?.vertices([]);
    });
    moved = true;
  });
  addEventListener("pointerup", () => {
    if (moved) { moved = false; commit(); }
  });

  // A new or moved arrow end.
  paper.on("link:connect", (view) => {
    const cell = view.model, source = cell.source().id, target = cell.target().id;
    if (!source || !target) return;
    const ends = { source: source.slice(2), target: target.slice(2) };
    const known = String(cell.id).startsWith("e:") ? edgeOf(cell) : null;
    if (known) Object.assign(known, ends, { confidence: 1, via: [] });
    else d.edges.push({ ...ends, label: "", arrow: "forward", confidence: 1, color: null, dashed: false, via: [] });
    selected = { edge: known || d.edges.at(-1) };
    commit();
    setTimeout(draw); // not while JointJS is still handling the drop
  });

  // ---------------------------------------------------------------- selection and context bar
  function showSelection() {
    paper.removeTools();
    context.replaceChildren();
    context.hidden = !selected;
    if (!selected) return;
    if (selected.node) {
      const view = paper.findViewByModel(`n:${selected.node.id}`);
      view?.addTools(new joint.dia.ToolsView({ tools: [
        new joint.elementTools.Boundary({ padding: 6, attributes: { stroke: "#5b3df5", "stroke-dasharray": "4 3", fill: "none", rx: 6 } }),
        new joint.elementTools.Connect({ x: "100%", y: "50%", offset: { x: 16 }, magnet: selected.node.shape === "person" ? "hit" : "body" }),
        resizeTool()] }));
      nodeBar(selected.node);
    } else {
      const view = paper.findViewByModel(`e:${d.edges.indexOf(selected.edge)}`);
      view?.addTools(new joint.dia.ToolsView({ tools: [new joint.linkTools.SourceArrowhead(), new joint.linkTools.TargetArrowhead()] }));
      edgeBar(selected.edge);
    }
  }

  function swatches(colors, value, onpick, defaultColor) {
    return make("span", { className: "swatches" }, ...colors.map((color) => {
      const b = button("", color ? `Colour ${color}` : "No colour", () => onpick(color));
      b.className = `swatch${color || defaultColor ? "" : " none"}`;
      b.style.background = color || defaultColor || "";
      b.setAttribute("aria-pressed", String((value || null) === color));
      return b;
    }));
  }
  const update = (item, change) => { Object.assign(item, change, { confidence: 1 }); commit(); draw(); };
  const looksRight = (item) => item.confidence < UNSURE_BELOW ? [button("\u2713 Looks right", "Mark as checked", () => update(item, {}))] : [];
  const sep = () => make("span", { className: "sep" });

  function nodeBar(n) {
    const shape = make("select", { ariaLabel: "Shape", onchange: () => update(n, { shape: shape.value }) },
      ...SHAPES.map(([id, , name]) => make("option", { value: id, textContent: name })));
    shape.value = n.shape;
    context.append(shape, sep(),
      make("label", {}, "Fill", swatches(FILLS, n.fill, (fill) => update(n, { fill }))), sep(),
      make("label", {}, "Line", swatches(LINES, n.stroke, (stroke) => update(n, { stroke }), INK)), sep(),
      button("\u270e", "Edit text (or double-click the shape)", () => editLabel(n)),
      ...looksRight(n),
      button("\u{1F5D1}", "Delete shape (Delete key)", remove));
  }

  function edgeBar(e) {
    const arrow = make("select", { ariaLabel: "Arrow", onchange: () => update(e, { arrow: arrow.value }) },
      ...ARROWS.map(([id, name]) => make("option", { value: id, textContent: name })));
    arrow.value = e.arrow;
    const label = make("input", { type: "text", value: e.label, placeholder: "Label", ariaLabel: "Arrow label" });
    label.oninput = () => { e.label = label.value; e.confidence = 1; };
    label.onchange = () => { commit(); draw(); };
    const dashed = button("\u2504", "Dashed line", () => update(e, { dashed: !e.dashed }));
    dashed.setAttribute("aria-pressed", String(e.dashed));
    context.append(arrow, dashed, label, sep(),
      make("label", {}, "Colour", swatches(LINES, e.color, (color) => update(e, { color }), INK)), sep(),
      button("\u21c4", "Reverse", () => update(e, { source: e.target, target: e.source, via: [...(e.via || [])].reverse() })),
      ...(e.via?.length ? [button("\u2571", "Make it straight", () => update(e, { via: [] }))] : []),
      ...looksRight(e),
      button("\u{1F5D1}", "Delete arrow (Delete key)", remove));
  }

  function remove() {
    if (selected?.node) {
      const { id } = selected.node;
      d.nodes = d.nodes.filter((n) => n.id !== id);
      d.edges = d.edges.filter((e) => e.source !== id && e.target !== id);
    } else if (selected?.edge) {
      d.edges = d.edges.filter((e) => e !== selected.edge);
    }
    selected = null;
    commit();
    draw();
  }

  // Double-click a shape to change its text, in place.
  function editLabel(n) {
    const view = paper.findViewByModel(`n:${n.id}`);
    if (!view) return;
    const area = view.model.getBBox();
    const rect = paper.localToPaperRect(area);
    const input = make("textarea", { className: "label-editor", value: n.text, ariaLabel: "Shape text" });
    Object.assign(input.style, { left: `${rect.x}px`, top: `${rect.y + Math.max(0, rect.height / 2 - 24)}px`,
      width: `${Math.max(120, rect.width)}px`, height: "48px" });
    board.append(input);
    input.focus();
    input.select();
    let done = false;
    const finish = (keep) => {
      if (done) return;
      done = true;
      input.remove();
      if (keep && input.value !== n.text) update(n, { text: input.value.trim() });
      board.focus();
    };
    input.onblur = () => finish(true);
    input.onkeydown = (ev) => {
      ev.stopPropagation();
      if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); finish(true); }
      if (ev.key === "Escape") finish(false);
    };
  }

  // ---------------------------------------------------------------- adding shapes
  let adding = null;
  const shapeButtons = SHAPES.map(([id, picture, name]) => {
    const b = button("", `Add a ${name.toLowerCase()}: click it, then click the board`, () => {
      adding = adding === id ? null : id;
      for (const other of shapeButtons) other.setAttribute("aria-pressed", String(other === b && !!adding));
      board.classList.toggle("adding", !!adding);
    });
    b.dataset.shape = id;
    b.append(icon(picture));
    return b;
  });
  function add(shape, at) {
    const size = { person: [40, 80], ellipse: [110, 70], diamond: [120, 80], text: [120, 36] }[shape] || [130, 60];
    const n = { id: crypto.randomUUID(), text: shape === "person" || shape === "ellipse" ? "" : "Text", shape,
      x: at.x - size[0] / 2, y: at.y - size[1] / 2, w: size[0], h: size[1], confidence: 1, fill: null, stroke: null };
    d.nodes.push(n);
    selected = { node: n };
    adding = null;
    for (const b of shapeButtons) b.setAttribute("aria-pressed", "false");
    board.classList.remove("adding");
    commit();
    draw();
    return n;
  }

  // ---------------------------------------------------------------- pointer
  paper.on("element:pointerclick", (view) => { selected = { node: nodeOf(view.model) }; showSelection(); });
  paper.on("link:pointerclick", (view) => { selected = { edge: edgeOf(view.model) }; showSelection(); });
  paper.on("element:pointerdblclick", (view) => editLabel(nodeOf(view.model)));
  paper.on("link:pointerdblclick", (view) => {
    selected = { edge: edgeOf(view.model) };
    showSelection();
    context.querySelector("input[type=text]")?.focus();
  });
  paper.on("blank:pointerclick", (evt, x, y) => {
    if (adding) return void add(adding, { x, y });
    selected = null;
    showSelection();
  });
  paper.on("blank:pointerdblclick", (evt, x, y) => editLabel(add("rounded", { x, y })));

  // Drag the empty board to move around; Ctrl + wheel or the buttons to zoom.
  let pan = null;
  paper.on("blank:pointerdown", (evt) => { if (!adding) pan = { x: evt.clientX, y: evt.clientY, ...paper.translate() }; });
  addEventListener("pointermove", (evt) => {
    if (pan) paper.translate(pan.tx + evt.clientX - pan.x, pan.ty + evt.clientY - pan.y);
  });
  addEventListener("pointerup", () => { pan = null; });
  function zoom(factor, around) {
    const now = paper.scale().sx, next = Math.min(3, Math.max(0.2, now * factor));
    const { width, height } = canvas.getBoundingClientRect();
    const point = around || { x: width / 2, y: height / 2 };
    const { tx, ty } = paper.translate();
    paper.scale(next);
    paper.translate(point.x - (point.x - tx) * next / now, point.y - (point.y - ty) * next / now);
    zoomText.textContent = `${Math.round(next * 100)}%`;
  }
  canvas.addEventListener("wheel", (evt) => {
    if (!evt.ctrlKey) return;
    evt.preventDefault();
    const r = canvas.getBoundingClientRect();
    zoom(evt.deltaY < 0 ? 1.1 : 1 / 1.1, { x: evt.clientX - r.left, y: evt.clientY - r.top });
  }, { passive: false });
  function fit() {
    if (!canvas.clientWidth) return;
    paper.transformToFitContent({ padding: 40, maxScale: 1, minScale: 0.2, horizontalAlign: "middle", verticalAlign: "middle" });
    zoomText.textContent = `${Math.round(paper.scale().sx * 100)}%`;
  }

  board.addEventListener("keydown", (evt) => {
    if (evt.target.closest("input, textarea, select")) return;
    const key = evt.key.toLowerCase();
    if ((evt.ctrlKey || evt.metaKey) && key === "z") { evt.preventDefault(); travel(evt.shiftKey ? 1 : -1); }
    else if ((evt.ctrlKey || evt.metaKey) && key === "y") { evt.preventDefault(); travel(1); }
    else if ((key === "delete" || key === "backspace") && selected) { evt.preventDefault(); remove(); }
    else if (key === "escape") {
      if (board.classList.contains("big")) toggleBig();
      selected = null;
      showSelection();
    }
  });

  function toggleBig() {
    board.classList.toggle("big");
    big.textContent = board.classList.contains("big") ? "\u2715" : "\u26f6";
    big.title = big.ariaLabel = board.classList.contains("big") ? "Close (Esc)" : "Full screen";
    requestAnimationFrame(fit);
  }
  // The full draw.io editor over the page. The diagram goes there and back through this browser window only.
  function editInDrawio() {
    openDrawio(d, (edited) => {
      Object.assign(d, edited);
      selected = null;
      commit();
      draw();
      fit();
    });
  }
  const big = button("\u26f6", "Full screen", toggleBig);

  board.append(
    make("div", { className: "float shapes" }, ...shapeButtons),
    make("div", { className: "float view" },
      button("\u2212", "Zoom out", () => zoom(1 / 1.2)), zoomText, button("+", "Zoom in", () => zoom(1.2)), sep(),
      button("\u21b6", "Undo (Ctrl+Z)", () => travel(-1)), button("\u21b7", "Redo (Ctrl+Y)", () => travel(1))),
    make("div", { className: "float corner" }, button("\u270e draw.io", "Edit in draw.io, here", editInDrawio),
      button("\u2922", "Fit to screen", fit), big),
    make("p", { className: "help", textContent: "Drag to move \u00b7 drag \u25cf to connect \u00b7 double-click to write" }));

  draw();
  // The board may be created while it is still hidden: fit it once it has a size.
  let sized = false;
  new ResizeObserver(() => {
    if (!canvas.clientWidth) return;
    if (!sized) { sized = true; draw(); fit(); } // shapes and labels are measured only once the board is visible
  }).observe(canvas);
}
