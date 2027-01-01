// "My pages": every page that was read, with its corrections, kept in this browser only (IndexedDB). Nothing is sent anywhere.
const DB = "paperos", STORE = "pages";

let opening = null;
function database() {
  opening ||= new Promise((done, fail) => {
    const ask = indexedDB.open(DB, 1);
    ask.onupgradeneeded = () => ask.result.createObjectStore(STORE, { keyPath: "id" });
    ask.onsuccess = () => {
      ask.result.onversionchange = () => { ask.result.close(); opening = null; };
      done(ask.result);
    };
    ask.onerror = () => { opening = null; fail(ask.error); };
  });
  return opening;
}
async function run(mode, work) {
  const db = await database();
  return new Promise((done, fail) => {
    const step = db.transaction(STORE, mode);
    const ask = work(step.objectStore(STORE));
    step.oncomplete = () => done(ask.result);
    step.onerror = step.onabort = () => fail(step.error || ask.error);
  });
}
export const put = (page) => run("readwrite", (s) => s.put(page));
export const get = (id) => run("readonly", (s) => s.get(id));
export const remove = (id) => run("readwrite", (s) => s.delete(id));
export const clear = () => run("readwrite", (s) => s.clear());

// For the list: everything but the document and the photos, so that hundreds of pages stay light.
export async function list() {
  const db = await database();
  return new Promise((done, fail) => {
    const out = [], ask = db.transaction(STORE).objectStore(STORE).openCursor();
    ask.onsuccess = () => {
      const at = ask.result;
      if (!at) return done(out.sort((a, b) => b.updated - a.updated));
      const { id, title, kind, updated, created, thumb, words } = at.value;
      out.push({ id, title, kind, updated, created, thumb, words });
      at.continue();
    };
    ask.onerror = () => fail(ask.error);
  });
}

// "Énergie" is found by "energie", and Arabic words with or without their vowel signs.
export const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").replace(/[\u0640]/g, "").toLowerCase();

const WORDS = new Set(["text", "label", "latex", "title", "name", "x_label", "y_label", "categories"]);
export function wordsOf(doc) {
  const out = [];
  (function walk(value, key) {
    if (typeof value === "string") { if (WORDS.has(key)) out.push(value); }
    else if (Array.isArray(value)) for (const v of value) walk(v, typeof v === "string" ? key : null);
    else if (value) for (const [k, v] of Object.entries(value)) if (k !== "runs" && k !== "picture") walk(v, k);
  })(doc, null);
  return out;
}

export function titleOf(doc, fallback) {
  const parts = [doc, ...(doc.parts || [])];
  const blocks = parts.flatMap((p) => p.text?.blocks || []);
  const found = blocks.find((b) => b.kind === "heading" && b.text.trim()) || blocks.find((b) => b.text.trim());
  const text = found?.text || parts.find((p) => p.chart?.title)?.chart.title || fallback || "Page";
  return text.trim().replace(/\s+/g, " ").slice(0, 80);
}

export async function thumbnail(src) {
  const image = new Image();
  image.src = src;
  await image.decode();
  const scale = Math.min(1, 360 / Math.max(image.naturalWidth, image.naturalHeight));
  const canvas = Object.assign(document.createElement("canvas"), {
    width: Math.max(1, Math.round(image.naturalWidth * scale)), height: Math.max(1, Math.round(image.naturalHeight * scale)) });
  canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.7);
}

const KINDS = { table: "Table", diagram: "Diagram", math: "Equations", chart: "Chart", text: "Text", code: "Code", mixed: "Mixed page" };

function make(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

// The list on the "My pages" view. `open(id)` shows a page, `failed(message)` reports a problem.
export async function show(box, open, failed) {
  let pages;
  try {
    pages = await list();
  } catch {
    box.replaceChildren(make("p", { className: "hint", textContent: "This browser does not let PaperOS keep pages (a private window, perhaps)." }));
    return;
  }
  const cards = make("ul", { className: "cards" });
  const count = make("p", { className: "hint" });
  const search = make("input", { type: "search", placeholder: "Search your pages", ariaLabel: "Search your pages", oninput: () => draw() });
  const attempt = (work) => work().catch(() => failed("That did not work. Your browser may be out of space."));

  function card(page) {
    const title = make("input", { type: "text", value: page.title, ariaLabel: "Name", className: "name" });
    title.onchange = () => attempt(async () => {
      const whole = await get(page.id);
      if (!whole) return;
      page.title = title.value.trim() || page.title;
      title.value = page.title;
      await put({ ...whole, title: page.title, named: true });
    });
    title.onkeydown = (e) => { if (e.key === "Enter") title.blur(); };
    const gone = make("button", { type: "button", textContent: "Delete", onclick: () => {
      if (!confirm(`Delete "${page.title}"? This cannot be undone.`)) return;
      attempt(async () => { await remove(page.id); pages = pages.filter((p) => p !== page); draw(); });
    } });
    return make("li", {},
      make("button", { type: "button", className: "picture", ariaLabel: `Open ${page.title}`, onclick: () => open(page.id) },
        make("img", { src: page.thumb, alt: "", loading: "lazy" })),
      title,
      make("p", { className: "hint" }, `${KINDS[page.kind] || ""} \u00b7 ${new Date(page.updated).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`, gone));
  }
  function draw() {
    const wanted = plain(search.value).split(/\s+/).filter(Boolean);
    const found = pages.filter((p) => { const all = plain(`${p.title} ${p.words}`); return wanted.every((w) => all.includes(w)); });
    cards.replaceChildren(...found.map(card));
    count.textContent = !pages.length ? "Nothing here yet. Every page you read is kept here, with your corrections."
      : !found.length ? "No page has these words." : "";
    count.hidden = !count.textContent;
    everything.hidden = search.hidden = !pages.length;
  }
  const everything = make("button", { type: "button", textContent: "Delete all", onclick: () => {
    if (!confirm(`Delete all ${pages.length} pages from this browser? This cannot be undone.`)) return;
    attempt(async () => { await clear(); pages = []; draw(); });
  } });
  box.replaceChildren(make("h2", { textContent: "My pages" }),
    make("p", { className: "hint", textContent: "Kept in this browser only. On a shared computer, delete them when you are done." }),
    make("div", { className: "bar" }, search, everything), count, cards);
  draw();
}
