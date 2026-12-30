// The equation editor: click an equation and change it as it looks (vendor/mathlive), or change its LaTeX.
const UNSURE_BELOW = 0.8;

function make(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

let loading = null; // 850 KB, so only once there is an equation
function mathlive() {
  loading ||= import("./vendor/mathlive/mathlive.min.mjs").then(({ MathfieldElement }) => {
    MathfieldElement.fontsDirectory = new URL("./vendor/mathlive/fonts", import.meta.url).href;
    MathfieldElement.soundsDirectory = null;
    return MathfieldElement;
  });
  return loading;
}

// MathLive has a few commands of its own; the exported files need ordinary LaTeX.
export function plainLatex(latex) {
  return latex.replace(/\\(?:differentialD|exponentialE|imaginaryI|imaginaryJ)(?![a-zA-Z])\s*/g,
    (name) => ({ d: "d", e: "e", I: "i", J: "j" })[name.trim().startsWith("\\imaginary") ? name.trim().at(-1) : name[1]])
    .replace(/\\placeholder(\[[^\]]*\])?\{[^{}]*\}/g, "{}")
    .replace(/\\mleft(?![a-zA-Z])/g, "\\left").replace(/\\mright(?![a-zA-Z])/g, "\\right");
}

export function math(doc, box, changed) {
  const list = make("div", { className: "list equations" });
  const problem = make("p", { className: "hint status bad", hidden: true });
  let timer, turn = 0;
  const check = () => { // says at once what an export would refuse
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const mine = ++turn;
      const answer = await fetch("/api/preview", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(doc) }).then((r) => (r.ok ? r.text() : "")).catch(() => "");
      if (mine !== turn) return;
      const page = new DOMParser().parseFromString(answer, "application/xml");
      problem.textContent = [...page.querySelectorAll("p")].map((p) => p.textContent).join(" ");
      problem.hidden = !problem.textContent;
    }, 300);
  };

  function draw(focusLast = false) {
    list.replaceChildren(...doc.math.equations.map((equation) => {
      const row = make("div");
      const written = (latex) => {
        equation.latex = latex;
        equation.confidence = 1;
        row.classList.remove("unsure");
        changed();
        check();
      };
      const source = make("textarea", { value: equation.latex, rows: 2, spellcheck: false, ariaLabel: "LaTeX", hidden: true });
      const slot = make("div", { className: "slot" });
      const toggle = make("button", { type: "button", textContent: "LaTeX", title: "Show or hide the LaTeX", onclick: () => {
        source.hidden = !source.hidden;
        if (!source.hidden) source.focus();
      } });
      row.append(make("div", { className: "field" }, slot, source), toggle,
        make("button", { type: "button", title: "Delete", ariaLabel: "Delete", textContent: "\u00d7", onclick: () => {
          doc.math.equations = doc.math.equations.filter((x) => x !== equation);
          draw(); changed(); check();
        } }));
      row.classList.toggle("unsure", equation.confidence < UNSURE_BELOW);
      mathlive().then((MathfieldElement) => {
        const field = new MathfieldElement();
        field.ariaLabel = "Equation";
        slot.append(field);
        field.menuItems = [];
        field.smartFence = true;
        field.setValue(equation.latex, { silenceNotifications: true });
        field.addEventListener("input", () => { written(plainLatex(field.value)); source.value = equation.latex; });
        source.oninput = () => { written(source.value); field.setValue(source.value, { silenceNotifications: true }); };
        if (field.errors.length) source.hidden = false; // something MathLive cannot draw: its LaTeX is still there
        if (focusLast && equation === doc.math.equations.at(-1)) field.focus();
      }).catch(() => { source.hidden = false; source.oninput = () => written(source.value); });
      return row;
    }));
  }
  draw();
  check();
  box.append(list, problem, make("div", { className: "tools" }, make("button", { type: "button", textContent: "Add equation", onclick: () => {
    doc.math.equations.push({ latex: "", confidence: 1 });
    draw(true);
    changed();
  } })));
}
