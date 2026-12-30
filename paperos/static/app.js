import { drawioLink } from "./drawio.js";
import { editors } from "./editors.js";
import * as library from "./library.js";
import { readAll } from "./notebook.js";

const $ = (selector) => document.querySelector(selector);
const state = { files: [], doc: null, turn: 0, page: null };

// An access code can stand in front of the app (access.py). My pages open without it: they are in this browser.
const access = { needed: false, open: true, back: "start" };
fetch("/api/session").then((answer) => answer.json()).then((now) => {
  Object.assign(access, now);
  if (!access.open && document.body.dataset.view === "start") signIn();
}).catch(() => {}); // no connection: the app itself says so when it is needed
function signIn() {
  const from = document.body.dataset.view;
  if (from === "login") return;
  Object.assign(access, { needed: true, open: false, back: from === "busy" ? "busy" : from });
  state.turn++; // what was being read cannot go on
  view("login");
  $("#login input").focus();
}
$("#login form").onsubmit = async (e) => {
  e.preventDefault();
  showError();
  const button = $("#login button");
  button.disabled = true;
  try {
    await ask("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: $("#login input").value }) });
    access.open = true;
    $("#login input").value = "";
    if (access.back === "busy") read(state.files); // the photos that were waiting
    else view(access.back);
  } catch (error) {
    showError(error.message);
    $("#login input").select();
  } finally {
    button.disabled = false;
  }
};

function view(name) {
  if (name === "start" && !access.open) return signIn();
  document.body.dataset.view = name;
  $("#again").hidden = name === "start" || name === "landing" || name === "library" || name === "login";
  if (name !== "work") scrollTo({ top: 0 });
}

function showError(message) {
  $("#error").textContent = message || "";
  $("#error").hidden = !message;
}

async function ask(url, options) {
  let answer;
  try {
    answer = await fetch(url, options);
  } catch {
    throw new Error("PaperOS is not answering. Check that it is still running.");
  }
  if (answer.ok) return answer;
  if (answer.status === 401) signIn();
  const body = await answer.json().catch(() => ({}));
  throw new Error(typeof body.detail === "string" ? body.detail : "Something went wrong. Try again.");
}

const MAX_PHOTOS = 40;
// Vercel refuses uploads over 4.5 MB. On the user's own computer photos are sent as they are.
const MAX_UPLOAD = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname) ? Infinity : 4_000_000;

// A copy of the photo that fits in the given bytes. PaperOS never looks at more than 4096 pixels a side.
async function shrink(file, bytes) {
  if (file.size <= bytes) return file;
  let photo;
  try {
    photo = await createImageBitmap(file);
  } catch {
    return file; // the server says what is wrong with it
  }
  const canvas = document.createElement("canvas");
  for (let side = 4096; side > 500; side *= 0.8) {
    const scale = Math.min(1, side / Math.max(photo.width, photo.height));
    canvas.width = Math.round(photo.width * scale);
    canvas.height = Math.round(photo.height * scale);
    const pen = canvas.getContext("2d");
    pen.fillStyle = "#fff"; // JPEG has no transparency
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.drawImage(photo, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.88));
    if (blob && blob.size <= bytes) return new File([blob], file.name, { type: "image/jpeg" });
  }
  return file;
}

// One photo, or several that become one document.
async function read(files, kind) {
  if (kind === "mixed" && files.length > 1) kind = null; // several photos always make a mixed document
  const tooMany = files.length - MAX_PHOTOS;
  files = files.slice(0, MAX_PHOTOS);
  const turn = ++state.turn; // a newer photo makes older answers irrelevant
  const before = document.body.dataset.view === "work" ? "work" : "start";
  showError(tooMany > 0 ? `PaperOS reads up to ${MAX_PHOTOS} photos at once, so the last ${tooMany} are left out.` : "");
  state.files = files;
  view("busy");
  const progress = (i, file, again) => {
    URL.revokeObjectURL($("#busy-photo").src);
    $("#busy-photo").src = URL.createObjectURL(file);
    $("#busy-text").textContent = files.length < 2 ? "Reading your page\u2026 a few seconds, up to half a minute for a mixed page."
      : again ? `Trying page ${i + 1} again\u2026` : `Reading page ${i + 1} of ${files.length}\u2026`;
    $("#busy progress").hidden = files.length < 2;
    $("#busy progress").max = files.length;
    $("#busy progress").value = again ? files.length : i;
  };
  const readOne = async (file) => {
    const form = new FormData();
    form.append("file", await shrink(file, MAX_UPLOAD));
    if (kind) form.append("kind", kind);
    return (await ask("/api/read", { method: "POST", body: form })).json();
  };
  try {
    const answer = await readAll(files, readOne, progress, () => turn === state.turn);
    if (!answer) return;
    const { images, document: doc } = answer;
    const formats = answer.formats[doc.type], partFormats = answer.formats;
    await finishSaving();
    state.doc = doc;
    showPhotos(images);
    showDocument(formats, partFormats);
    view("work");
    keep(images, formats, partFormats);
  } catch (error) {
    if (turn !== state.turn) return;
    if (state.doc) $("#kind").value = state.doc.type;
    view(before);
    showError(error.message);
  }
}

// ---------------------------------------------------------------- my pages (library.js)

// A new page goes in the library as soon as it is read.
function keep(images, formats, partFormats) {
  const now = Date.now(), { doc } = state;
  const name = state.files[0]?.name.replace(/\.[^.]*$/, "") || "Page";
  state.page = { id: crypto.randomUUID(), title: "", file: name, created: now, updated: now, images, formats, partFormats, thumb: "", written: "",
    original: JSON.stringify(doc) };
  history.replaceState(null, "", `#page-${state.page.id}`);
  const { page } = state;
  page.ready = library.thumbnail(images[0]).catch(() => "").then((thumb) => { page.thumb = thumb; });
  navigator.storage?.persist?.().catch(() => {});
  saveSoon(0);
}

let saving = null;
function saveSoon(wait = 600) {
  clearTimeout(saving);
  if (state.page) saving = setTimeout(store, wait);
}
async function store() {
  clearTimeout(saving);
  saving = null;
  const { page, doc } = state;
  if (!page || !doc) return;
  const written = JSON.stringify(doc);
  if (written === page.written) return;
  try {
    await page.ready;
    const { ready, written: _, ...rest } = page;
    const known = await library.get(page.id); // it may have been renamed in the list
    const title = known?.named ? known.title : library.titleOf(doc, page.file);
    await library.put({ ...rest, title, named: known?.named || false, kind: doc.type, updated: page.written ? Date.now() : page.updated,
      doc: JSON.parse(written), words: library.wordsOf(doc).join(" ") });
    page.written = written;
    if (state.page === page) $("#saved").textContent = "Saved in this browser";
  } catch {
    if (state.page === page) $("#saved").textContent = "Not saved: this browser has no room for it";
  }
}
const finishSaving = () => (saving ? store() : Promise.resolve());

async function openPage(id) {
  const page = await library.get(id).catch(() => null);
  if (!page) return false;
  await finishSaving();
  state.turn++;
  showError();
  const { doc, ...rest } = page;
  // Another type can still be chosen: the kept photos are read again.
  state.files = await Promise.all(page.images.map(async (src, i) =>
    new File([await (await fetch(src)).blob()], `${page.file || page.title}${i ? `-${i + 1}` : ""}.jpg`, { type: "image/jpeg" })));
  state.doc = doc;
  state.page = { ...rest, written: JSON.stringify(doc), ready: null };
  history.replaceState(null, "", `#page-${id}`);
  $("#saved").textContent = "Saved in this browser";
  showPhotos(page.images);
  showDocument(page.formats, page.partFormats);
  view("work");
  return true;
}
async function showLibrary() {
  await finishSaving();
  reset("library");
  history.replaceState(null, "", "#pages");
  await library.show($("#library"), openPage, showError);
  if (access.needed && access.open) {
    const out = Object.assign(document.createElement("button"), { type: "button", textContent: "Sign out" });
    out.onclick = async () => {
      await ask("/api/logout", { method: "POST" }).catch((error) => showError(error.message));
      access.open = false;
      out.remove();
    };
    $("#library .bar").append(out);
  }
}
$("#mine").onclick = showLibrary;
for (const event of ["input", "change", "click", "keyup", "pointerup"]) $("#review").addEventListener(event, () => saveSoon());
document.addEventListener("visibilitychange", () => { if (document.hidden) finishSaving(); });
addEventListener("pagehide", finishSaving);

// The cleaned photos next to the result; the first one is #photo. Data URLs cannot be opened directly, so a click opens a copy.
function showPhotos(images) {
  for (const extra of document.querySelectorAll("#work figure a.extra")) extra.remove();
  $("#photo").src = images[0];
  for (const [i, src] of images.slice(1).entries()) {
    const img = Object.assign(document.createElement("img"), { src, alt: `Photo ${i + 2}, cleaned up` });
    const link = Object.assign(document.createElement("a"), { className: "extra", href: "#", title: "Open full size" });
    link.append(img);
    $("#work figure").append(link);
  }
  for (const link of document.querySelectorAll("#work figure a")) {
    link.onclick = (e) => {
      e.preventDefault();
      fetch(link.querySelector("img").src).then((r) => r.blob()).then((b) => open(URL.createObjectURL(b)));
    };
  }
  $("#work figure").classList.toggle("several", images.length > 1);
}

function downloads(formats, getDocument, suffix = () => "") {
  const buttons = formats.map(({ id, label }) => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.format = id;
    button.textContent = label;
    button.onclick = () => save(getDocument(), id, button, suffix());
    return button;
  });
  return formats.some((f) => f.id === "drawio") ? [...buttons, openInDrawio(getDocument)] : buttons;
}

function openInDrawio(getDocument) {
  const button = Object.assign(document.createElement("button"), { type: "button", className: "drawio-open",
    textContent: "Open in draw.io", title: "Opens the diagram at app.diagrams.net in a new tab, ready to edit" });
  button.dataset.format = "open-drawio";
  button.onclick = async () => {
    showError();
    const tab = open("", "_blank"); // now, while the click still allows it
    if (tab) tab.opener = null;
    try {
      const link = await drawioLink(getDocument().diagram);
      if (tab) tab.location.replace(link);
      else showError("Your browser blocked the new tab. Allow pop-ups for PaperOS and try again.");
    } catch (error) {
      tab?.close();
      showError(error.message);
    }
  };
  return button;
}

function showDocument(formats, partFormats) {
  $("#learn").hidden = true;
  const { doc } = state;
  $("#kind").value = doc.type;
  $("#warnings").replaceChildren(...doc.warnings.map((text) => {
    const li = document.createElement("li");
    li.textContent = text;
    return li;
  }));
  $("#review").replaceChildren();
  editors[doc.type](doc, $("#review"), showDoubts,
    (part, number) => downloads(partFormats[part.type] || [], () => part, () => `-part${number()}`));
  showDoubts();
  const overleaf = formats.some((f) => f.id === "tex") ? [openInOverleaf(() => doc)] : [];
  $("#exports").replaceChildren(doc.type === "mixed" ? "Download the whole page as" : "Download as", ...downloads(formats, () => doc),
    ...overleaf);
}

// Overleaf opens a project from a form posted to it; the LaTeX file (or the .zip with its photos) goes as a data URL.
// Nothing is sent until the user clicks, and then only to Overleaf.
function openInOverleaf(getDocument) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "overleaf";
  button.dataset.format = "overleaf";
  button.textContent = "Open in Overleaf";
  button.title = "Sends the LaTeX file to overleaf.com and opens it there as a new project";
  button.onclick = async () => {
    document.activeElement?.blur();
    showError();
    button.disabled = true;
    try {
      const answer = await ask("/api/export/tex", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(getDocument()),
      });
      const zip = /\.zip"/.test(answer.headers.get("Content-Disposition")); // a page with photos
      const blob = await answer.blob();
      const data = await new Promise((done, fail) => {
        const reader = new FileReader();
        reader.onload = () => done(reader.result.split(",")[1]);
        reader.onerror = fail;
        reader.readAsDataURL(blob);
      });
      const fields = zip
        ? { snip_uri: `data:application/zip;base64,${data}`, main_document: "page.tex" }
        : { snip_uri: `data:application/x-tex;base64,${data}`, snip_name: "main.tex" };
      if (/[\u0590-\u08ff]/.test(JSON.stringify(getDocument()))) fields.engine = "xelatex"; // Arabic
      const form = Object.assign(document.createElement("form"), {
        method: "post", action: "https://www.overleaf.com/docs", target: "_blank", hidden: true,
      });
      for (const [name, value] of Object.entries(fields)) {
        form.append(Object.assign(document.createElement("input"), { type: "hidden", name, value }));
      }
      document.body.append(form);
      form.submit();
      form.remove();
    } catch (error) {
      showError(error.message);
    } finally {
      button.disabled = false;
    }
  };
  return button;
}

function showDoubts() {
  const count = $("#review").querySelectorAll(".unsure, .unsure-yes").length;
  $("#doubts").textContent = count ? `${count} to check` : "";
  saveSoon();
}

// PDF when the server has no browser to make it: this browser prints the page, and "Save as PDF" is one of its printers.
function print(html) {
  document.querySelector("iframe.print")?.remove();
  const frame = Object.assign(document.createElement("iframe"), { className: "print", srcdoc: html });
  frame.setAttribute("sandbox", "allow-same-origin allow-modals"); // no scripts
  frame.style.cssText = "position:fixed;width:0;height:0;border:0;visibility:hidden";
  frame.onload = () => frame.contentWindow.print();
  document.body.append(frame);
}

async function save(doc, format, button, suffix) {
  document.activeElement?.blur(); // commits the edit in progress
  showError();
  button.disabled = true;
  try {
    const answer = await ask(`/api/export/${format}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(doc),
    });
    offerTest();
    if (answer.headers.get("Content-Type").startsWith("text/html")) return print(await answer.text());
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await answer.blob());
    const extension = answer.headers.get("Content-Disposition").match(/\.(\w+)"/)[1]; // LaTeX with photos is a zip
    link.download = `${state.files[0].name.replace(/\.[^.]*$/, "")}${suffix}.${extension}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  } catch (error) {
    showError(error.message);
  } finally {
    button.disabled = false;
  }
}

// ---------------------------------------------------------------- learning from corrections (corrections.py)

// What the page says, without how it looks or how sure the reader was.
const LOOKS = new Set(["confidence", "box", "arrange", "sheets", "runs", "x", "y", "w", "h", "width", "height", "fill", "stroke", "color", "dashed",
  "via", "beside", "picture", "note", "warnings"]);
const says = (doc) => JSON.stringify(doc, (key, value) => (LOOKS.has(key) ? undefined : value));

// After a download, once per page: may the photo and the corrected page be kept as a test? Nothing is kept without a yes.
async function offerTest() {
  const { page, doc } = state, box = $("#learn");
  if (!page?.original || page.asked || state.files.length !== 1 || localStorage.getItem("paperos-tests") === "never") return;
  if (says(JSON.parse(page.original)) === says(doc)) return;
  const answer = await fetch("/api/corrections").then((r) => r.json()).catch(() => null);
  if (!answer?.possible || state.page !== page) return;
  const button = (label, onclick, className = "") => Object.assign(document.createElement("button"), { type: "button", textContent: label, onclick, className });
  const done = () => { page.asked = true; page.written = ""; saveSoon(0); };
  box.replaceChildren(Object.assign(document.createElement("p"), {
    textContent: "You corrected this page. Keep it as a test, so that PaperOS can measure if it reads better? "
      + "The photo and your corrected page are then saved on the computer that runs PaperOS." }),
    button("Keep as a test", async () => {
      const form = new FormData();
      form.append("file", await shrink(state.files[0], MAX_UPLOAD));
      form.append("read", page.original);
      form.append("expected", JSON.stringify(state.doc));
      try {
        await ask("/api/corrections", { method: "POST", body: form });
        done();
        box.replaceChildren("Kept as a test. Thank you.");
      } catch (error) {
        showError(error.message);
      }
    }, "dark"),
    button("No", () => { done(); box.hidden = true; }),
    button("Never ask", () => { localStorage.setItem("paperos-tests", "never"); box.hidden = true; }));
  box.hidden = false;
}

function reset(to = "start") {
  finishSaving(); // takes what it needs before the page is let go
  state.turn++;
  state.doc = state.page = null;
  history.replaceState(null, "", to === "start" ? "#upload" : location.pathname);
  showError();
  view(to);
}

const input = $("#drop input");
// Windows does not know what an iPhone photo (.heic) is, so its type is empty there.
const images = (files) => [...files].filter((f) => f.type.startsWith("image/") || /\.hei[cf]$/i.test(f.name));

// Phone camera: one shot at a time, so the pages wait in a tray until they are all there.
const shots = [];
function showTray() {
  $("#tray").hidden = !shots.length;
  $("#tray ul").replaceChildren(...shots.map((shot, i) => {
    const img = Object.assign(document.createElement("img"), { src: URL.createObjectURL(shot), alt: `Page ${i + 1}` });
    img.onload = () => URL.revokeObjectURL(img.src);
    const gone = Object.assign(document.createElement("button"), { type: "button", textContent: "\u00d7", ariaLabel: `Remove page ${i + 1}` });
    gone.onclick = () => { shots.splice(i, 1); showTray(); };
    const li = document.createElement("li");
    li.append(img, gone);
    return li;
  }));
  $("#tray > button").textContent = shots.length > 1 ? `Read ${shots.length} pages` : "Read this page";
  $("#camera").firstChild.textContent = shots.length ? "Take the next page" : "Take a photo";
  $("#camera").classList.toggle("dark", !shots.length);
  $("#camera").hidden = shots.length >= MAX_PHOTOS;
}
$("#camera input").onchange = (e) => {
  shots.push(...images(e.target.files));
  e.target.value = "";
  showTray();
};
$("#tray > button").onclick = () => { read(shots.splice(0)); showTray(); };
$("#busy-photo").onerror = () => { $("#busy-photo").hidden = true; }; // not every browser can show .heic
$("#busy-photo").onload = () => { $("#busy-photo").hidden = false; };
if ("serviceWorker" in navigator && isSecureContext) navigator.serviceWorker.register("sw.js").catch(() => {});
input.onchange = () => {
  const files = images(input.files);
  input.value = ""; // so that the same file can be chosen again
  if (files.length) read(files);
};
const drop = $("#drop");
addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
addEventListener("dragleave", (e) => { if (!e.relatedTarget) drop.classList.remove("over"); });
addEventListener("drop", (e) => {
  e.preventDefault();
  drop.classList.remove("over");
  const files = images(e.dataTransfer.files);
  if (files.length) read(files);
});
addEventListener("paste", (e) => {
  const files = images(e.clipboardData.files);
  if (files.length) read(files);
});
$("#kind").onchange = (e) => read(state.files, e.target.value);
$("#again").onclick = () => reset("start");
$("#home").onclick = () => reset("landing");
for (const button of document.querySelectorAll(".go")) button.onclick = () => view("start");
function route() {
  if (location.hash === "#upload") view("start");
  else if (location.hash === "#pages") showLibrary();
  else if (location.hash.startsWith("#page-")) openPage(location.hash.slice(6)).then((found) => { if (!found) showLibrary(); });
}
addEventListener("hashchange", route);
route();

// Landing page: the chips take turns, and sections fade in once they scroll into view.
const SAYS = { text: "Notes become Word", table: "Tables become Excel", chart: "Charts become Excel and Python",
  diagram: "Diagrams become draw.io", math: "Equations become LaTeX", code: "Code becomes a .py file or a notebook" };
const chips = [...document.querySelectorAll(".chips button")];
let chip = 3, paused = false;
function pick(i) {
  chip = i;
  chips.forEach((c, k) => c.setAttribute("aria-selected", String(k === i)));
  $("#demo-caption").textContent = SAYS[chips[i].dataset.kind];
  $(".demo").dataset.kind = chips[i].dataset.kind;
}
chips.forEach((c, i) => { c.onclick = () => { paused = true; pick(i); }; });
pick(chip);
setInterval(() => { if (!paused && document.body.dataset.view === "landing") pick((chip + 1) % chips.length); }, 2600);
const seen = new IntersectionObserver((entries) => entries.forEach((e) => {
  if (e.isIntersecting) { e.target.classList.add("in"); seen.unobserve(e.target); }
}), { threshold: 0.15 });
for (const el of document.querySelectorAll(".showcase, .formats, .cta")) { el.classList.add("reveal"); seen.observe(el); }
$("#photo-link").href = "#";
