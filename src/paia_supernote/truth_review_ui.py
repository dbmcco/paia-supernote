"""HTML for the truth review page (served by paia_supernote.truth_review)."""

PAGE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Supernote truth review</title>
<style>
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; color: #1b1b1b; background: #f5f5f3; height: 100vh; display: flex; flex-direction: column; }
header { display: flex; align-items: center; gap: 16px; padding: 10px 16px; background: #fff; border-bottom: 1px solid #ddd; flex: none; }
header h1 { font-size: 15px; margin: 0; font-weight: 600; }
#progress { font-variant-numeric: tabular-nums; color: #555; font-size: 13px; }
#saved { margin-left: auto; font-size: 12px; color: #777; }
main { flex: 1; display: flex; min-height: 0; }
nav { width: 230px; flex: none; overflow: auto; border-right: 1px solid #ddd; background: #fff; padding: 8px; }
.nb { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: #888; margin: 10px 6px 4px; }
.item { display: flex; gap: 8px; align-items: center; width: 100%; text-align: left; border: 0; background: transparent; padding: 6px 8px; border-radius: 6px; cursor: pointer; font-size: 13px; }
.item:hover { background: #f0f0ee; }
.item.cur { background: #e7eefc; }
.dot { width: 9px; height: 9px; border-radius: 50%; background: #ccc; flex: none; }
.item.done .dot { background: #2e9b57; }
#viewer { flex: 1; display: flex; flex-direction: column; min-width: 0; }
#toolbar { display: flex; align-items: center; gap: 10px; padding: 8px 14px; background: #fff; border-bottom: 1px solid #ddd; flex: none; flex-wrap: wrap; }
#toolbar button { padding: 5px 10px; border-radius: 6px; border: 1px solid #ccc; background: #fff; cursor: pointer; font-size: 13px; }
#toolbar button:hover { background: #f0f0ee; }
#pagename { font-weight: 600; font-size: 14px; }
#state { font-size: 12px; }
#split { flex: 1; display: flex; min-height: 0; }
#imgwrap { flex: 1.15; overflow: auto; padding: 12px; background: #e9e9e6; display: flex; align-items: flex-start; justify-content: center; }
#pageimg { display: block; background: #fff; box-shadow: 0 1px 6px rgba(0,0,0,.18); }
#textwrap { flex: 1; display: flex; flex-direction: column; padding: 12px; min-width: 300px; }
#hint { font-size: 12px; color: #777; margin-bottom: 6px; }
#text { flex: 1; width: 100%; resize: none; font: 15px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace; padding: 12px; border: 1px solid #ccc; border-radius: 8px; background: #fff; }
#actions { display: flex; gap: 8px; padding: 10px 14px 12px; background: #fff; border-top: 1px solid #ddd; flex: none; flex-wrap: wrap; }
#actions button { padding: 8px 14px; border-radius: 8px; border: 1px solid #bbb; background: #fff; font-size: 14px; cursor: pointer; }
#actions button.primary { background: #2457d6; color: #fff; border-color: #2457d6; }
#actions button.primary:hover { background: #1c47b3; }
#msg { font-size: 12px; color: #777; align-self: center; }
@media (max-width: 900px) {
  main { flex-direction: column; }
  nav { width: auto; height: 110px; border-right: 0; border-bottom: 1px solid #ddd; }
  #split { flex-direction: column; }
  #imgwrap { max-height: 50vh; }
}
</style>
</head>
<body>
<header>
  <h1>Supernote OCR truth — December 2026</h1>
  <span id="progress"></span>
  <span id="saved"></span>
</header>
<main>
  <nav id="list"></nav>
  <section id="viewer">
    <div id="toolbar">
      <button id="prev" type="button" title="Alt+Left">‹ Prev</button>
      <strong id="pagename"></strong>
      <button id="next" type="button" title="Alt+Right">Next ›</button>
      <span id="state"></span>
      <span style="flex:1"></span>
      <button id="zoomout" type="button" title="Smaller">−</button>
      <button id="zoomin" type="button" title="Larger">+</button>
      <button id="fit" type="button">Fit</button>
      <a id="rawlink" target="_blank" rel="noopener" style="font-size:12px">Open PNG</a>
    </div>
    <div id="split">
      <div id="imgwrap"><img id="pageimg" alt="page image"></div>
      <div id="textwrap">
        <div id="hint">Retype what you actually wrote. Keep your line breaks. Unreadable: [illegible]. Saves straight into truth/&lt;name&gt;.txt.</div>
        <textarea id="text" spellcheck="false" autocomplete="off" autocapitalize="off" autocorrect="off"></textarea>
      </div>
    </div>
    <div id="actions">
      <button id="save" class="primary" type="button" title="Cmd/Ctrl+S">Save</button>
      <button id="savenext" type="button" title="Cmd/Ctrl+Enter">Save &amp; Next</button>
      <button id="reset" type="button">Reset to draft</button>
      <span id="msg"></span>
    </div>
  </section>
</main>
<script>
(function(){
  var PLACEHOLDER = "(uncorrected draft)";
  var pages = [];
  var cur = 0;
  var zoom = 0;
  var work = {};
  var savedTimer = null;

  function $(id){ return document.getElementById(id); }
  function el(tag, cls, text){ var n = document.createElement(tag); if(cls) n.className = cls; if(text !== undefined) n.textContent = text; return n; }
  function has(o, k){ return Object.prototype.hasOwnProperty.call(o, k); }

  function corrected(p){
    var t = (p.truth || "").trim();
    return t.length > 0 && t !== PLACEHOLDER;
  }

  function setMsg(t){ $("msg").textContent = t || ""; }

  function updateProgress(){
    var done = pages.filter(corrected).length;
    $("progress").textContent = done + " / " + pages.length + " corrected";
  }

  function paintState(p){
    var ok = corrected(p);
    $("state").textContent = ok ? "corrected" : "draft (uncorrected)";
    $("state").style.color = ok ? "#2e9b57" : "#b04a00";
  }

  function buildList(){
    var nav = $("list"); nav.innerHTML = "";
    var lastNb = null;
    pages.forEach(function(p, i){
      if(p.notebook !== lastNb){ nav.appendChild(el("div", "nb", p.notebook)); lastNb = p.notebook; }
      var b = el("button", "item"); b.type = "button";
      b.appendChild(el("span", "dot"));
      b.appendChild(el("span", null, p.name + "  (p" + p.page + ")"));
      if(corrected(p)) b.classList.add("done");
      if(i === cur) b.classList.add("cur");
      b.onclick = function(){ select(i); };
      nav.appendChild(b);
    });
  }

  function applyZoom(){
    var img = $("pageimg");
    if(zoom <= 0){
      img.style.width = "100%"; img.style.maxWidth = "100%"; img.style.maxHeight = "calc(100vh - 190px)";
      img.style.height = "auto"; img.style.objectFit = "contain";
    } else {
      img.style.maxHeight = "none"; img.style.maxWidth = "none"; img.style.objectFit = "";
      img.style.width = (zoom * 100) + "%"; img.style.height = "auto";
    }
  }

  function render(){
    var p = pages[cur];
    if(!p) return;
    $("pagename").textContent = p.name + " · " + p.notebook + " p" + p.page;
    paintState(p);
    var src = "/img/" + encodeURIComponent(p.name) + ".png";
    $("pageimg").src = src;
    $("rawlink").href = src;
    $("text").value = has(work, p.name) ? work[p.name] : (corrected(p) ? p.truth : p.draft);
    applyZoom();
    updateProgress();
  }

  function select(i){
    if(i < 0 || i >= pages.length || i === cur) return;
    if(savedTimer){ clearTimeout(savedTimer); savedTimer = null; }
    var pending = pages[cur];
    if(pending && has(work, pending.name)){ saveCurrent(false); }
    cur = i;
    buildList(); render();
  }

  function saveCurrent(advance){
    var p = pages[cur];
    if(!p) return Promise.resolve();
    var text = $("text").value;
    if(!corrected(p) && !has(work, p.name)){
      if(!window.confirm("This page still shows the uncorrected draft. Save it as the correct transcript anyway?")) return Promise.resolve();
    }
    var payload = JSON.stringify({name: p.name, text: text});
    setMsg("saving…");
    return fetch("/api/save", {method: "POST", headers: {"Content-Type": "application/json"}, body: payload})
      .then(function(r){ return r.json(); })
      .then(function(res){
        if(!res.ok) throw new Error(res.error || "save failed");
        p.truth = text;
        delete work[p.name];
        $("saved").textContent = "saved " + new Date().toLocaleTimeString();
        setMsg("");
        updateProgress(); buildList();
        if(p === pages[cur]){ paintState(p); }
        if(advance){ select(cur + 1); }
      })
      .catch(function(err){ setMsg("Save failed: " + err.message); });
  }

  $("text").addEventListener("input", function(){
    var p = pages[cur]; if(!p) return;
    work[p.name] = $("text").value;
    setMsg("unsaved changes");
    if(savedTimer) clearTimeout(savedTimer);
    savedTimer = setTimeout(function(){
      savedTimer = null;
      var q = pages[cur];
      if(q && has(work, q.name)){ saveCurrent(false); }
    }, 1200);
  });

  $("save").onclick = function(){ saveCurrent(false); };
  $("savenext").onclick = function(){ saveCurrent(true); };
  $("prev").onclick = function(){ select(cur - 1); };
  $("next").onclick = function(){ select(cur + 1); };
  $("reset").onclick = function(){
    var p = pages[cur]; if(!p) return;
    $("text").value = p.draft; work[p.name] = p.draft; setMsg("reset to draft (unsaved)");
  };
  $("zoomin").onclick = function(){ zoom = (zoom <= 0 ? 1 : zoom) + 0.25; applyZoom(); };
  $("zoomout").onclick = function(){ zoom = Math.max(0.5, (zoom <= 0 ? 1 : zoom) - 0.25); applyZoom(); };
  $("fit").onclick = function(){ zoom = 0; applyZoom(); };

  document.addEventListener("keydown", function(e){
    var mod = e.metaKey || e.ctrlKey;
    if(mod && (e.key === "s" || e.key === "S")){ e.preventDefault(); saveCurrent(false); }
    else if(mod && e.key === "Enter"){ e.preventDefault(); saveCurrent(true); }
    else if(e.altKey && e.key === "ArrowLeft"){ e.preventDefault(); select(cur - 1); }
    else if(e.altKey && e.key === "ArrowRight"){ e.preventDefault(); select(cur + 1); }
  });

  window.addEventListener("beforeunload", function(e){
    if(Object.keys(work).length){ e.preventDefault(); e.returnValue = ""; }
  });

  fetch("/api/pages").then(function(r){ return r.json(); }).then(function(data){
    pages = data.pages || [];
    var first = -1;
    for(var i = 0; i < pages.length; i++){ if(!corrected(pages[i])){ first = i; break; } }
    cur = first >= 0 ? first : 0;
    buildList(); render();
  }).catch(function(err){ setMsg("Load failed: " + err.message); });
})();
</script>
</body>
</html>
"""
