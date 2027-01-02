"""HTML for the page flip viewer (served by paia_supernote.page_flip)."""

FLIP_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Supernote page flip</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; color: #1b1b1b; background: #f5f5f3; height: 100vh; display: flex; flex-direction: column; }
header { display: flex; align-items: center; gap: 16px; padding: 10px 16px; background: #fff; border-bottom: 1px solid #ddd; flex: none; }
header h1 { font-size: 15px; margin: 0; font-weight: 600; }
#count { font-size: 13px; color: #555; font-variant-numeric: tabular-nums; }
#saved { margin-left: auto; font-size: 12px; color: #777; }
main { flex: 1; display: flex; min-height: 0; }
nav { width: 250px; flex: none; overflow: auto; border-right: 1px solid #ddd; background: #fff; padding: 8px; }
.nb { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #888; margin: 10px 6px 4px; }
.item { display: block; width: 100%; text-align: left; border: 0; background: transparent; padding: 5px 8px; border-radius: 6px; cursor: pointer; font-size: 12px; line-height: 1.3; }
.item:hover { background: #f0f0ee; }
.item.cur { background: #e7eefc; }
.item small { color: #888; }
#viewer { flex: 1; display: flex; flex-direction: column; min-width: 0; }
#toolbar { display: flex; align-items: center; gap: 10px; padding: 8px 14px; background: #fff; border-bottom: 1px solid #ddd; flex: none; flex-wrap: wrap; }
#toolbar button { padding: 5px 10px; border-radius: 6px; border: 1px solid #ccc; background: #fff; cursor: pointer; font-size: 13px; }
#toolbar button:hover { background: #f0f0ee; }
#toolbar button:disabled { opacity: .5; cursor: default; }
#pagename { font-weight: 600; font-size: 14px; }
#meta { font-size: 12px; color: #777; }
#split { flex: 1; display: flex; min-height: 0; }
#imgwrap { flex: 1.2; overflow: auto; padding: 12px; background: #e9e9e6; display: flex; align-items: flex-start; justify-content: center; }
#pagebox { position: relative; display: inline-block; }
#pageimg { display: block; background: #fff; box-shadow: 0 1px 6px rgba(0,0,0,.18); max-width: 100%; height: auto; }
#overlay { position: absolute; inset: 0; pointer-events: none; }
#overlay.hidden { display: none; }
.box { position: absolute; pointer-events: auto; background: rgba(255,255,255,.82); border: 1px solid #2457d6; border-radius: 3px; color: #111; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; line-height: 1.15; padding: 0 2px; overflow: hidden; white-space: pre; outline: none; }
.box:focus { background: #fff; border-color: #d64524; z-index: 5; }
#textwrap { flex: 1; display: flex; flex-direction: column; padding: 12px; min-width: 280px; }
#hint { font-size: 12px; color: #777; margin-bottom: 6px; }
#text { flex: 1; width: 100%; resize: none; font: 15px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace; padding: 12px; border: 1px solid #ccc; border-radius: 8px; background: #fff; }
</style>
</head>
<body>
<header>
  <h1>Supernote page flip</h1>
  <span id="count"></span>
  <span id="saved"></span>
</header>
<main>
  <nav id="nav"></nav>
  <section id="viewer">
    <div id="toolbar">
      <span id="pagename">Pick a page</span>
      <span id="meta"></span>
      <button id="flip" disabled>Show text layer</button>
      <button id="prev" disabled>Prev</button>
      <button id="next" disabled>Next</button>
      <button id="reread" disabled>Re-read page</button>
      <button id="save" disabled>Save</button>
    </div>
    <div id="split">
      <div id="imgwrap"><div id="pagebox"><img id="pageimg" alt=""><div id="overlay" class="hidden"></div></div></div>
      <div id="textwrap">
        <div id="hint">The reading as it stands. Edit here or in the boxes over the ink; Save appends a hand-edited reading to the record.</div>
        <textarea id="text" spellcheck="false" disabled></textarea>
      </div>
    </div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
let pages = [], cur = -1, data = null, lines = [], textOff = false;

function linesOf(text) { return text.split("\n").filter((l) => l.trim().length); }

function renderNav() {
  const nav = $("nav"); nav.innerHTML = "";
  let nb = null;
  pages.forEach((p, i) => {
    if (p.notebook !== nb) {
      nb = p.notebook;
      const h = document.createElement("div"); h.className = "nb"; h.textContent = nb; nav.appendChild(h);
    }
    const b = document.createElement("button");
    b.className = "item" + (i === cur ? " cur" : "");
    b.textContent = "p" + p.page + " · " + (p.preview || "(empty)");
    b.title = p.preview || "";
    b.addEventListener("click", () => select(i));
    nav.appendChild(b);
  });
  $("count").textContent = pages.length + " read pages";
}

async function loadList() {
  const r = await fetch("/api/pages");
  const j = await r.json();
  pages = j.pages || [];
  renderNav();
}

async function select(i) {
  cur = i;
  const p = pages[i];
  $("pagename").textContent = p.notebook + " · page " + p.page;
  $("meta").textContent = (p.model || "") + " · " + (p.read_at || "").slice(0, 16);
  $("text").disabled = false; $("save").disabled = false; $("reread").disabled = false;
  $("flip").disabled = false; $("prev").disabled = i === 0; $("next").disabled = i === pages.length - 1;
  $("saved").textContent = "";
  const q = "notebook=" + encodeURIComponent(p.notebook) + "&page_id=" + encodeURIComponent(p.page_id);
  const r = await fetch("/api/page?" + q);
  const j = await r.json();
  if (!j.ok && j.error) { $("saved").textContent = "error: " + j.error; return; }
  data = j;
  $("text").value = data.text || "";
  lines = linesOf(data.text || "");
  const img = $("pageimg");
  img.src = "/img/" + encodeURIComponent(p.notebook) + "/" + encodeURIComponent(p.page_id) + ".png";
  img.onload = () => buildOverlay();
  $("meta").textContent += " · " + data.bands + " bands, " + data.lines + " lines, " + data.boxes.length + " boxed";
  renderNav();
}

function buildOverlay() {
  const ov = $("overlay"); ov.innerHTML = "";
  const img = $("pageimg");
  if (!data || !img.clientWidth) return;
  lines = linesOf($("text").value);
  const s = img.clientWidth / data.width;
  for (const b of data.boxes) {
    const d = document.createElement("div");
    d.className = "box";
    d.contentEditable = "true";
    d.spellcheck = false;
    d.dataset.line = b.line;
    const x0 = Math.max(0, b.band.x0 - 6), y0 = Math.max(0, b.band.y0 - 4);
    d.style.left = (x0 * s) + "px";
    d.style.top = (y0 * s) + "px";
    d.style.width = Math.max(30, (b.band.w + 14) * s) + "px";
    d.style.height = Math.max(10, (b.band.h + 8) * s) + "px";
    d.style.fontSize = Math.max(9, b.band.h * s * 0.85) + "px";
    d.textContent = lines[b.line] !== undefined ? lines[b.line] : b.text;
    d.addEventListener("input", () => {
      const i = Number(d.dataset.line);
      const cur = linesOf($("text").value);
      cur[i] = d.textContent;
      $("text").value = cur.join("\n");
      lines = cur;
    });
    d.addEventListener("blur", () => buildOverlay());
    ov.appendChild(d);
  }
  ov.classList.toggle("hidden", !textOff);
}

$("text").addEventListener("input", () => { lines = linesOf($("text").value); if (textOff) buildOverlay(); });
$("flip").addEventListener("click", () => {
  textOff = !textOff;
  $("flip").textContent = textOff ? "Hide text layer" : "Show text layer";
  $("overlay").classList.toggle("hidden", !textOff);
  if (textOff) buildOverlay();
});
$("prev").addEventListener("click", () => { if (cur > 0) select(cur - 1); });
$("next").addEventListener("click", () => { if (cur < pages.length - 1) select(cur + 1); });
$("reread").addEventListener("click", async () => {
  if (!data) return;
  const b = $("reread"); const label = b.textContent; b.disabled = true; b.textContent = "Reading…";
  $("saved").textContent = "reading again with the 3-shot reader…";
  try {
    const r = await fetch("/api/reread", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ notebook: data.notebook, page_id: data.page_id }) });
    const j = await r.json();
    if (j.ok) {
      const q = "notebook=" + encodeURIComponent(data.notebook) + "&page_id=" + encodeURIComponent(data.page_id);
      const r2 = await fetch("/api/page?" + q); const j2 = await r2.json();
      if (j2 && j2.boxes) data = j2;
      $("text").value = j.text || ""; lines = linesOf(j.text || "");
      $("meta").textContent = (j.model || "") + " · " + (j.read_at || "").slice(0, 16) + " · " + data.bands + " bands, " + data.lines + " lines, " + data.boxes.length + " boxed";
      buildOverlay();
      $("saved").textContent = "re-read " + (j.read_at || "").slice(0, 19) + " · " + j.chars + " chars";
    } else { $("saved").textContent = "error: " + (j.error || "?"); }
  } catch (e) { $("saved").textContent = "error: " + e; }
  b.disabled = false; b.textContent = label;
});
$("save").addEventListener("click", async () => {
  if (!data) return;
  const body = JSON.stringify({ notebook: data.notebook, page_id: data.page_id, text: $("text").value });
  const r = await fetch("/api/save", { method: "POST", headers: { "Content-Type": "application/json" }, body });
  const j = await r.json();
  $("saved").textContent = j.ok ? ("saved " + (j.read_at || "").slice(0, 19) + " · " + j.chars + " chars") : ("error: " + (j.error || "?"));
});
window.addEventListener("resize", () => { if (textOff) buildOverlay(); });
loadList().then(() => { if (pages.length) select(0); });
</script>
</body>
</html>
"""

