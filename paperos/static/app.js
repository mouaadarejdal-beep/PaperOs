import { editors } from "./editors.js";

const $ = (selector) => document.querySelector(selector);
const state = { file: null, doc: null, turn: 0 };

function view(name) {
  document.body.dataset.view = name;
  $("#again").hidden = name === "start" || name === "landing";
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
  const body = await answer.json().catch(() => ({}));
  throw new Error(typeof body.detail === "string" ? body.detail : "Something went wrong. Try again.");
}

async function read(file, kind) {
  const turn = ++state.turn; // a newer photo makes older answers irrelevant
  const before = document.body.dataset.view === "work" ? "work" : "start";
  showError();
  state.file = file;
  URL.revokeObjectURL($("#busy-photo").src);
  $("#busy-photo").src = URL.createObjectURL(file);
  $("#busy-text").textContent = "Reading your page\u2026 a few seconds, up to half a minute for a mixed page.";
  view("busy");
  const form = new FormData();
  form.append("file", file);
  if (kind) form.append("kind", kind);
  try {
    const { image, document: doc, formats, part_formats: partFormats } = await (await ask("/api/read", { method: "POST", body: form })).json();
    if (turn !== state.turn) return;
    state.doc = doc;
    $("#photo").src = image;
    showDocument(formats, partFormats);
    view("work");
  } catch (error) {
    if (turn !== state.turn) return;
    if (state.doc) $("#kind").value = state.doc.type;
    view(before);
    showError(error.message);
  }
}

function downloads(formats, getDocument, suffix = () => "") {
  return formats.map(({ id, label }) => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.format = id;
    button.textContent = label;
    button.onclick = () => save(getDocument(), id, button, suffix());
    return button;
  });
}

function showDocument(formats, partFormats) {
  const { doc } = state;
  $("#kind").value = doc.type;
  $("#warnings").replaceChildren(...doc.warnings.map((text) => {
    const li = document.createElement("li");
    li.textContent = text;
    return li;
  }));
  $("#review").replaceChildren();
  editors[doc.type](doc, $("#review"), showDoubts,
    (part, number) => downloads(partFormats[part.type], () => part, () => `-part${number()}`));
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
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await answer.blob());
    const extension = answer.headers.get("Content-Disposition").match(/\.(\w+)"/)[1]; // LaTeX with photos is a zip
    link.download = `${state.file.name.replace(/\.[^.]*$/, "")}${suffix}.${extension}`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
  } catch (error) {
    showError(error.message);
  } finally {
    button.disabled = false;
  }
}

function reset(to = "start") {
  state.turn++;
  state.doc = null;
  showError();
  view(to);
}

const input = $("input[type=file]");
input.onchange = () => {
  const [file] = input.files;
  input.value = ""; // so that the same file can be chosen again
  if (file) read(file);
};
const drop = $("#drop");
addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
addEventListener("dragleave", (e) => { if (!e.relatedTarget) drop.classList.remove("over"); });
addEventListener("drop", (e) => {
  e.preventDefault();
  drop.classList.remove("over");
  if (e.dataTransfer.files[0]) read(e.dataTransfer.files[0]);
});
addEventListener("paste", (e) => {
  const file = [...e.clipboardData.files].find((f) => f.type.startsWith("image/"));
  if (file) read(file);
});
$("#kind").onchange = (e) => read(state.file, e.target.value);
$("#again").onclick = () => reset("start");
$("#home").onclick = () => reset("landing");
for (const button of document.querySelectorAll(".go")) button.onclick = () => view("start");
if (location.hash === "#upload") view("start");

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
$("#photo-link").onclick = (e) => { // data: links cannot be opened directly
  e.preventDefault();
  fetch($("#photo").src).then((r) => r.blob()).then((b) => open(URL.createObjectURL(b)));
};
$("#photo-link").href = "#";
