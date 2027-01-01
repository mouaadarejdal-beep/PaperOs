// The page as it will come out, sheet by sheet: drag a part to move it, drag its corner to change its size.
// The picture comes from the server (the same page the PDF is made of); what changes is the part's box on the paper.
const MM = 96 / 25.4; // CSS pixels in a millimetre

function make(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}
const clamp = (value, low, high) => Math.min(Math.max(value, low), high);

// A part that was moved on the sheet also takes its place in the reading order.
export function reorder(parts, part) {
  const rest = parts.filter((p) => p !== part);
  const { x, y, w, h } = part.box;
  const before = rest.findIndex((q) => {
    if (!q.box || (q.page || 0) !== (part.page || 0)) return false;
    const shared = Math.min(y + h, q.box.y + q.box.h) - Math.max(y, q.box.y);
    if (shared >= 0.5 * Math.min(h, q.box.h)) return q.box.x + q.box.w / 2 > x + w / 2;
    return q.box.y + q.box.h / 2 > y + h / 2;
  });
  if (before >= 0) rest.splice(before, 0, part);
  else {
    const last = rest.findLastIndex((q) => (q.page || 0) === (part.page || 0));
    rest.splice(last < 0 ? rest.length : last + 1, 0, part);
  }
  return rest;
}

export function sheets(doc, changed, names) {
  const box = make("div", { className: "sheets-view" });
  const pages = make("div", { className: "pages" });
  const hint = make("span", { className: "hint", textContent: "Drag a part to move it, its corner to resize it. Double-click to edit it." });
  const select = make("select", { ariaLabel: "Page layout" },
    make("option", { value: "paper", textContent: "Same sizes as the paper" }),
    make("option", { value: "clean", textContent: "Clean document" }));
  select.value = doc.arrange || "paper";
  select.onchange = () => { doc.arrange = select.value; changed(); refresh(); };
  box.append(make("div", { className: "tools" }, select, hint), pages);

  const views = new Map(); // photo -> { frame, shell, layer, turn }
  let timer, picked = null; // with a finger, the first tap picks a part and the next drag moves it; other drags scroll
  function refresh() {
    clearTimeout(timer);
    timer = setTimeout(draw, 250);
  }
  function draw() {
    const paper = doc.arrange !== "clean";
    pages.hidden = !paper;
    hint.textContent = paper ? "Drag a part to move it, its corner to resize it. Double-click to edit it."
      : doc.sheets.length > 1 ? "Part after part, with a table of contents when there are headings." : "Part after part.";
    if (!paper) return;
    const wanted = [...new Set(doc.parts.map((p) => p.page || 0))].filter((page) => doc.sheets[page]);
    for (const [page, v] of views) if (!wanted.includes(page)) { v.shell.remove(); views.delete(page); }
    for (const page of wanted) {
      if (!views.has(page)) views.set(page, view());
      const v = views.get(page);
      pages.append(v.shell);
      v.stale = () => { v.stale = null; load(page, v); };
      if (v.near) v.stale();
    }
  }
  function view() {
    const frame = make("iframe", { title: "Page preview", tabIndex: -1 });
    frame.setAttribute("sandbox", "allow-same-origin"); // no scripts
    const layer = make("div", { className: "layer" });
    const v = { frame, layer, turn: 0, near: false, shell: make("div", { className: "paper-sheet" }, frame, layer) };
    new IntersectionObserver(([entry]) => { // a notebook has many sheets: only those near the screen are drawn
      v.near = entry.isIntersecting;
      if (v.near) v.stale?.();
    }, { rootMargin: "600px" }).observe(v.shell);
    return v;
  }
  async function load(page, v) {
    const mine = ++v.turn;
    const parts = doc.parts.filter((p) => (p.page || 0) === page);
    const answer = await fetch("/api/preview", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...doc, parts }) }).catch(() => null);
    if (mine !== v.turn || !answer?.ok) return; // an equation that is being typed: keep the last good picture
    const html = await answer.text();
    if (mine !== v.turn) return;
    v.frame.onload = () => place(v, parts);
    v.frame.srcdoc = html;
  }
  function place(v, parts) {
    const sheet = v.frame.contentDocument?.querySelector(".sheet");
    if (!sheet) return v.layer.replaceChildren();
    const width = (sheet.classList.contains("wide") ? 297 : 210) * MM, height = (sheet.classList.contains("wide") ? 210 : 297) * MM;
    v.shell.style.aspectRatio = `${width} / ${height}`;
    Object.assign(v.frame.style, { width: `${width}px`, height: `${height}px` });
    const fit = () => { v.frame.style.transform = `scale(${v.shell.clientWidth / width})`; };
    v.watch?.disconnect();
    v.watch = new ResizeObserver(fit);
    v.watch.observe(v.shell);
    fit();
    const across = Number(sheet.dataset.across) * MM, down = Number(sheet.dataset.down) * MM;
    v.layer.replaceChildren(...[...sheet.querySelectorAll("[data-part]")].map((el) => {
      const part = parts[Number(el.dataset.part) - 1], r = el.getBoundingClientRect();
      const handle = make("div", { className: "spot", title: names[part.type] || "" }, make("i"));
      handle.dataset.kind = part.type;
      handle.classList.toggle("picked", part === picked);
      handle.onclick = () => {
        if (part === picked) return;
        picked = part;
        for (const other of box.querySelectorAll(".spot")) other.classList.toggle("picked", other === handle);
      };
      Object.assign(handle.style, { left: `${r.left / width * 100}%`, top: `${r.top / height * 100}%`,
        width: `${r.width / width * 100}%`, height: `${r.height / height * 100}%` });
      handle.ondblclick = () => box.dispatchEvent(new CustomEvent("pick", { detail: part }));
      handle.onpointerdown = (e) => drag(e, handle, part, across * v.shell.clientWidth / width, down * v.shell.clientWidth / width);
      return handle;
    }));
  }

  // `across` and `down`: pixels on the screen for the full width and height of the photo.
  function drag(e, handle, part, across, down) {
    if (e.button || !part.box || (e.pointerType === "touch" && part !== picked)) return;
    e.preventDefault();
    const sizing = e.target.tagName === "I", start = { ...part.box };
    const size = { w: handle.offsetWidth, h: handle.offsetHeight };
    let moved = false;
    handle.setPointerCapture(e.pointerId);
    handle.classList.add("active");
    handle.onpointermove = (m) => {
      const dx = m.clientX - e.clientX, dy = m.clientY - e.clientY;
      moved ||= Math.hypot(dx, dy) > 3;
      if (!moved) return;
      if (sizing) Object.assign(handle.style, { width: `${Math.max(12, size.w + dx)}px`, height: `${Math.max(12, size.h + dy)}px` });
      else handle.style.transform = `translate(${dx}px, ${dy}px)`;
    };
    handle.onpointerup = handle.onpointercancel = (u) => {
      handle.onpointermove = handle.onpointerup = handle.onpointercancel = null;
      handle.classList.remove("active");
      if (!moved || u.type === "pointercancel") {
        if (moved) refresh();
        return;
      }
      const dx = (u.clientX - e.clientX) / across, dy = (u.clientY - e.clientY) / down, b = part.box;
      if (sizing) {
        b.w = clamp(start.w + dx, 0.03, 1 - b.x);
        b.h = clamp(start.h + dy, 0.015, 1 - b.y);
      } else {
        b.x = clamp(start.x + dx, 0, 1 - b.w);
        b.y = clamp(start.y + dy, 0, 1 - b.h);
        part.beside = true;
        doc.parts = reorder(doc.parts, part);
      }
      changed();
      box.dispatchEvent(new CustomEvent("moved"));
      refresh();
    };
  }
  draw();
  return { box, refresh };
}
