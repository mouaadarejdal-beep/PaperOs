// draw.io (diagrams.net), in two ways: its editor in a frame over this page, or a new tab with the diagram in it.
// Nothing is loaded from there until the user clicks. draw.io runs in the browser; the diagram is not uploaded.
const EDITOR = "https://embed.diagrams.net";

async function post(url, body) {
  const answer = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .catch(() => { throw new Error("PaperOS is not answering. Check that it is still running."); });
  if (!answer.ok) {
    const { detail } = await answer.json().catch(() => ({}));
    throw new Error(typeof detail === "string" ? detail : "Something went wrong. Try again.");
  }
  return answer;
}
const toXml = async (d) => (await post("/api/export/drawio", { type: "diagram", diagram: d })).text();

export function openDrawio(diagram, done) {
  if (document.querySelector(".drawio")) return;
  const message = Object.assign(document.createElement("p"), { textContent: "Opening draw.io\u2026 it needs the internet." });
  const close = Object.assign(document.createElement("button"), { type: "button", textContent: "Close without saving" });
  const frame = Object.assign(document.createElement("iframe"), { title: "draw.io editor",
    src: `${EDITOR}/?embed=1&proto=json&spin=1&saveAndExit=1&noSaveBtn=1&libraries=1` });
  const bar = Object.assign(document.createElement("div"), { className: "drawio-bar" });
  bar.append(message, close);
  const box = Object.assign(document.createElement("div"), { className: "drawio" });
  box.append(bar, frame);
  const slow = setTimeout(() => { message.textContent = "draw.io is not answering. Close this and use \u201cOpen in draw.io\u201d under the diagram instead."; }, 25_000);
  const end = () => { clearTimeout(slow); removeEventListener("message", hear); box.remove(); };
  const say = (what) => frame.contentWindow.postMessage(JSON.stringify(what), EDITOR);
  async function hear(event) {
    if (event.origin !== EDITOR || event.source !== frame.contentWindow) return;
    let news;
    try { news = JSON.parse(event.data); } catch { return; }
    try {
      if (news.event === "init") {
        clearTimeout(slow);
        say({ action: "load", xml: await toXml(diagram), title: "PaperOS" });
        message.textContent = "Save & Exit brings your changes back.";
      } else if (news.event === "save") {
        const { diagram: edited, lost } = await (await post("/api/from-drawio", { xml: news.xml })).json();
        if (lost && !confirm(`${lost} line(s) are not attached to a shape at both ends and will be left out. Continue?`)) return;
        end();
        done(edited);
      } else if (news.event === "exit") end();
    } catch (error) {
      message.textContent = error.message;
    }
  }
  addEventListener("message", hear);
  close.onclick = end;
  document.body.append(box);
}

// The diagram travels after the # of the address, which browsers never send to a server.
export async function drawioLink(diagram) {
  const value = JSON.stringify({ type: "xml", data: await toXml(diagram) });
  return `https://app.diagrams.net/?pv=0&grid=0#create=${encodeURIComponent(value)}`;
}
