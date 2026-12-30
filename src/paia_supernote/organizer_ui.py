from __future__ import annotations

import json
from datetime import datetime
from html import escape
from typing import Any
from urllib.parse import quote


def render_index(*, notebooks: list[dict[str, Any]], snapshot: dict[str, Any]) -> str:
    notebook_name = str(snapshot.get("notebook_name") or "")
    return (
        render_head(
            notebooks=notebooks,
            notebook_name=notebook_name,
            heading_html=_render_heading_nav(snapshot),
        )
        + render_tiles(notebook_name=notebook_name, snapshot=snapshot, notebooks=notebooks)
        + render_tail(
            notebooks=notebooks,
            notebook_name=notebook_name,
            revision=str(snapshot.get("revision") or ""),
            snapshot=snapshot,
        )
    )


def render_head(*, notebooks: list[dict[str, Any]], notebook_name: str, heading_html: str = "") -> str:
    """Everything above the tiles, with a skeleton grid.

    Sent on its own so the browser shows the shell and a skeleton while the
    notebook downloads; the tiles and the tail follow in the same response.
    """
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(notebook_name)} - Supernote Organizer</title>
  <style>{_CSS}</style>
</head>
<body>
  <aside class="drawer drawer-left" id="notebooks-drawer" aria-hidden="true" aria-label="Notebooks">
    <div class="drawer-head">
      <h2>Notebooks</h2>
      <button class="drawer-close" type="button" data-close-drawer aria-label="Close notebooks">Close</button>
    </div>
    <input id="notebook-filter" class="notebook-filter" type="search" placeholder="Filter notebooks" aria-label="Filter notebooks" autocomplete="off">
    <nav class="notebook-list">{_render_notebooks(notebooks, notebook_name)}<p class="notebook-empty" hidden>No notebooks match</p></nav>
  </aside>
  <aside class="drawer drawer-right" id="headings-drawer" aria-hidden="true" aria-label="Headings">
    <div class="drawer-head">
      <h2>Headings</h2>
      <button class="drawer-close" type="button" data-close-drawer aria-label="Close headings">Close</button>
    </div>
    <nav class="heading-nav" aria-label="Headings">{heading_html}</nav>
  </aside>
  <section class="workspace">
    <header class="toolbar">
      <div class="toolbar-title">
        <button id="open-notebooks" class="drawer-toggle" type="button" aria-controls="notebooks-drawer" aria-expanded="false">Notebooks</button>
        <h1>{escape(notebook_name)}</h1>
      </div>
      <div class="toolbar-actions">
        <button id="refresh-note" type="button">Refresh</button>
        <div class="density" role="group" aria-label="Tile size">
          <button type="button" data-density="s" aria-pressed="false" title="Small tiles">S</button>
          <button type="button" data-density="m" aria-pressed="true" title="Medium tiles">M</button>
          <button type="button" data-density="l" aria-pressed="false" title="Large tiles">L</button>
        </div>
        <button id="open-headings" class="drawer-toggle" type="button" aria-controls="headings-drawer" aria-expanded="false">Headings</button>
      </div>
    </header>
    <div id="organizer-status" class="status" role="status" aria-live="polite"></div>
    <main class="page-grid" data-notebook="{escape(notebook_name)}" data-revision="">
      {_render_skeleton()}
"""


def render_tiles(*, notebook_name: str, snapshot: dict[str, Any], notebooks: list[dict[str, Any]]) -> str:
    return _render_pages(notebook_name, snapshot, notebooks)


def render_tail(
    *,
    notebooks: list[dict[str, Any]],
    notebook_name: str,
    revision: str,
    snapshot: dict[str, Any] | None = None,
) -> str:
    """The rest of the document: closing tags, dialogs, the order bar and the script."""
    heading_html = _render_heading_nav(snapshot) if snapshot is not None else ""
    fill_headings = ""
    if heading_html:
        fill_headings = (
            '<script>var headingNav = document.querySelector(".heading-nav"); '
            f"if (headingNav && !headingNav.children.length) headingNav.innerHTML = {json.dumps(heading_html)};</script>\n  "
        )
    return f"""    </main>
    <div class="order-bar" id="order-bar" hidden>
      <span class="order-bar-text" id="order-bar-text"></span>
      <button id="undo-order" type="button">Undo</button>
      <button id="apply-order" class="primary" type="button">Apply</button>
    </div>
  </section>
  {_render_move_dialog(notebook_name, notebooks)}
  {_render_page_dialog()}
  <div class="toast" id="toast" role="status" aria-live="polite" hidden></div>
  {fill_headings}<script>document.querySelector(".page-grid").dataset.revision = {json.dumps(revision)};</script>
  <script>{_JS}</script>
</body>
</html>
"""


def _render_skeleton() -> str:
    return "\n      ".join('<div class="page-skeleton" aria-hidden="true"></div>' for _ in range(8))


def _render_notebooks(notebooks: list[dict[str, Any]], current: str) -> str:
    items = []
    for notebook in notebooks:
        name = str(notebook.get("name") or "")
        active = " active" if name == current else ""
        updated = _format_update_time(_numeric_update_time(notebook.get("update_time")))
        updated = updated.replace("Modified ", "")
        items.append(
            f'<a class="notebook{active}" href="/organizer?notebook={quote(name)}" data-drop-target="notebook" data-notebook-name="{escape(name)}" title="{escape(name)}">'
            f'<span class="notebook-name">{escape(name)}</span>'
            f'<span class="notebook-meta">{escape(updated)}</span></a>'
        )
    return "\n".join(items)


def _render_heading_nav(snapshot: dict[str, Any]) -> str:
    """One link per heading in the notebook, to jump to the page it heads."""
    pages = snapshot.get("pages") or {}
    links = []
    for index, page_id in enumerate(snapshot.get("page_order") or []):
        page = pages.get(page_id) or {}
        page_number = int(page.get("page_index", index)) + 1
        for heading in page.get("headings") or []:
            label = str(heading.get("label") or "").strip()
            label = label or f"Heading on page {page_number}"
            links.append(
                f'<button class="heading-link" type="button" data-jump-page="{escape(str(page_id))}">'
                f'<span class="heading-label">{escape(label)}</span>'
                f'<span class="heading-page">Page {page_number}</span></button>'
            )
    if not links:
        return '<p class="heading-empty">No headings in this notebook.</p>'
    return "\n      ".join(links)


def _render_pages(
    notebook_name: str, snapshot: dict[str, Any], notebooks: list[dict[str, Any]]
) -> str:
    pages = snapshot.get("pages") or {}
    page_order = snapshot.get("page_order") or []
    revision = str(snapshot.get("revision") or "")
    tiles = []
    for index, page_id in enumerate(page_order):
        page = dict(pages.get(page_id) or {})
        page_number = int(page.get("page_index", index)) + 1
        starred = bool(page.get("starred"))
        heading_count = int(page.get("heading_count") or 0)
        keyword_count = int(page.get("keyword_count") or 0)
        link_count = int(page.get("outgoing_link_count") or 0) + int(
            page.get("incoming_link_count") or 0
        )
        textbox_count = int(page.get("textbox_count") or 0)
        badges = _render_badges(
            starred=starred,
            heading_count=heading_count,
            keyword_count=keyword_count,
            link_count=link_count,
            textbox_count=textbox_count,
        )
        image_src = (
            f"/api/notebooks/{quote(notebook_name)}/pages/{quote(str(page_id))}"
            f"/image?scale=0.25&amp;revision={quote(revision)}"
        )
        tiles.append(
            f"""<article class="page-tile" draggable="true" data-page-id="{escape(str(page_id))}" data-page-width="{int(page.get('image_width') or 0)}" data-page-height="{int(page.get('image_height') or 0)}" data-position="{index + 1}" data-starred="{str(starred).lower()}" data-headings="{heading_count}" data-keywords="{keyword_count}" data-links="{link_count}">
  <div class="page-frame"><img src="{image_src}" alt="Page {page_number}" loading="lazy" decoding="async"></div>
  <div class="page-meta"><span class="page-grip" title="Drag to reorder" aria-hidden="true"></span><span class="page-number">Page {page_number}</span><span class="page-badges">{badges}</span><button class="page-menu-button" type="button" aria-haspopup="true" aria-expanded="false" aria-label="Page {page_number} actions" title="Page actions">&#8943;</button><div class="page-menu" role="menu" hidden><button class="open-page" type="button" role="menuitem">Open page</button><button class="move-page" type="button" role="menuitem">Move to another note</button></div></div>
</article>"""
        )
    return "\n".join(tiles)


def _render_badges(
    *,
    starred: bool,
    heading_count: int,
    keyword_count: int,
    link_count: int,
    textbox_count: int = 0,
) -> str:
    badges = []
    if starred:
        badges.append('<span class="badge">Star</span>')
    if heading_count:
        badges.append('<span class="badge">Heading</span>')
    if keyword_count:
        badges.append('<span class="badge">Keyword</span>')
    if link_count:
        badges.append('<span class="badge">Link</span>')
    if textbox_count:
        badges.append('<span class="badge" data-badge="text">Text</span>')
    return "".join(badges)


def _render_page_dialog() -> str:
    return (
        '<div class="page-dialog" id="page-dialog" role="dialog" aria-modal="true" '
        'aria-labelledby="page-dialog-title" hidden>'
        '<div class="page-panel">'
        '<div class="page-header">'
        '<h2 id="page-dialog-title">Page</h2>'
        '<div class="page-actions">'
        '<div class="page-pager">'
        '<button id="page-prev" type="button" aria-label="Previous page" title="Previous page">&#8249;</button>'
        '<button id="page-next" type="button" aria-label="Next page" title="Next page">&#8250;</button>'
        "</div>"
        '<div class="page-zoom">'
        '<button id="page-zoom-out" type="button" aria-label="Zoom out" title="Zoom out">&#8722;</button>'
        '<button id="page-zoom-in" type="button" aria-label="Zoom in" title="Zoom in">+</button>'
        "</div>"
        '<button id="page-text-toggle" type="button" aria-pressed="false" title="Flip the page to its text">Text</button>'
        '<button id="add-text-box" type="button" aria-pressed="false">Add text box</button>'
        "</div>"
        '<button class="page-close" type="button" aria-label="Close page">Close</button>'
        "</div>"
        '<div class="page-stage">'
        '<div class="page-canvas" id="page-canvas">'
        '<img id="page-canvas-image" alt="" draggable="false">'
        '<div class="textbox-layer" id="textbox-layer"></div>'
        "</div>"
        '<div class="page-text" id="page-text" hidden>'
        '<p class="page-text-meta" id="page-text-meta"></p>'
        '<pre class="page-text-body" id="page-text-body"></pre>'
        "</div>"
        "</div>"
        "</div>"
        "</div>"
    )


def _move_targets(current: str, notebooks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    targets = []
    for notebook in notebooks:
        name = str(notebook.get("name") or "")
        if not name or name == current:
            continue
        targets.append(
            {
                "name": name,
                "update_time": _numeric_update_time(notebook.get("update_time")),
            }
        )
    return sorted(targets, key=lambda target: target["update_time"], reverse=True)


def _render_move_dialog(current: str, notebooks: list[dict[str, Any]]) -> str:
    targets = _move_targets(current, notebooks)
    buttons = "".join(
        (
            '<button type="button" data-move-target="notebook" '
            f'data-move-notebook="{escape(name)}" '
            f'data-move-search="{escape(name.lower())}" '
            f'data-updated="{int(target["update_time"])}">'
            f'<span class="move-target-name">{escape(name)}</span>'
            f'<span class="move-target-meta">{escape(_format_update_time(target["update_time"]))}</span>'
            "</button>"
        )
        for target in targets
        for name in [str(target["name"])]
    )
    empty = '<div class="move-empty" hidden>No matching notes</div>'
    return (
        '<div class="move-dialog" role="dialog" aria-modal="true" '
        'aria-labelledby="move-dialog-title" hidden>'
        '<div class="move-panel">'
        '<div class="move-header">'
        '<h2 id="move-dialog-title">Move page</h2>'
        '<button class="move-close" type="button" aria-label="Close move dialog">Close</button>'
        "</div>"
        '<input id="move-search" class="move-search" type="search" '
        'placeholder="Search notes" autocomplete="off">'
        '<div class="move-list-heading">Recent notes</div>'
        f'<div class="move-target-list">{buttons}{empty}</div>'
        "</div>"
        "</div>"
    )


def _numeric_update_time(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0


def _format_update_time(value: float) -> str:
    if value <= 0:
        return "Modified unknown"
    timestamp = value / 1000 if value > 10_000_000_000 else value
    try:
        dt = datetime.fromtimestamp(timestamp)
    except (OverflowError, OSError, ValueError):
        return "Modified unknown"
    return f"Modified {dt:%b} {dt.day}, {dt.year}"


_CSS = """
:root {
  color-scheme: light dark;
  font-family: Inter, ui-sans-serif, system-ui, sans-serif;
  --bg: #f5f6f8;
  --surface: #ffffff;
  --surface-2: #eef1f5;
  --ink: #11161c;
  --ink-2: #46515c;
  --ink-3: #67717c;
  --line: #e4e8ec;
  --line-2: #cdd4db;
  --accent: #2f6feb;
  --accent-ink: #ffffff;
  --accent-soft: #e9f0fe;
  --paper: #ffffff;
  --r: 10px;
  --r-sm: 6px;
  --shadow: 0 1px 2px rgba(17, 22, 28, .06), 0 10px 26px rgba(17, 22, 28, .10);
  --shadow-lg: 0 18px 48px rgba(17, 22, 28, .26);
  --bar: rgba(17, 22, 28, .55);
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0f1317;
    --surface: #171c22;
    --surface-2: #1e252d;
    --ink: #e7edf3;
    --ink-2: #a8b3be;
    --ink-3: #7c8792;
    --line: #242c34;
    --line-2: #38424c;
    --accent: #7aa2ff;
    --accent-ink: #0a1020;
    --accent-soft: #1b2a46;
    --paper: #f4f5f6;
    --shadow: 0 1px 2px rgba(0, 0, 0, .5), 0 10px 26px rgba(0, 0, 0, .45);
    --shadow-lg: 0 18px 48px rgba(0, 0, 0, .6);
    --bar: rgba(5, 8, 11, .62);
  }
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; min-height: 100vh; color: var(--ink); background: var(--bg); font-size: 14px; }
button { border: 1px solid var(--line-2); background: var(--surface); color: var(--ink); min-height: 34px; padding: 0 11px; border-radius: var(--r-sm); font: inherit; cursor: pointer; }
button:hover:not(:disabled) { background: var(--surface-2); }
button:disabled { color: var(--ink-3); background: var(--surface-2); }

button.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); }
button.primary:hover:not(:disabled) { background: var(--accent); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
h1, h2 { margin: 0; font-weight: 600; letter-spacing: -.01em; }
h1 { font-size: 20px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
h2 { font-size: 12px; color: var(--ink-3); margin-bottom: 8px; }
.drawer { position: fixed; top: 0; bottom: 0; z-index: 70; width: min(300px, 86vw); background: var(--surface); padding: 12px 14px 16px; display: flex; flex-direction: column; gap: 12px; overflow: auto; transition: transform .18s ease, visibility 0s linear .18s; }
.drawer-left { left: 0; border-right: 1px solid var(--line); box-shadow: var(--shadow); transform: translateX(-105%); visibility: hidden; }
.drawer-right { right: 0; border-left: 1px solid var(--line); box-shadow: var(--shadow); transform: translateX(105%); visibility: hidden; }
.drawer.open { transform: translateX(0); visibility: visible; transition: transform .18s ease, visibility 0s; }
.drawer-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.drawer-head h2 { margin-bottom: 0; }
.drawer-close { min-height: 30px; padding: 0 9px; font-size: 12px; }
.drawer-toggle { white-space: nowrap; }
.drawer-toggle[aria-expanded="true"] { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
.notebook-filter { width: 100%; min-height: 34px; padding: 0 10px; border: 1px solid var(--line-2); border-radius: var(--r-sm); background: var(--surface); color: var(--ink); font: inherit; }
.notebook-list { display: flex; flex-direction: column; gap: 2px; }
.notebook { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--ink); text-decoration: none; padding: 8px; border-radius: var(--r-sm); white-space: nowrap; }
.notebook:hover { background: var(--surface-2); }
.notebook.active { background: var(--accent-soft); color: var(--accent); }
.notebook.drop-hover { outline: 2px solid var(--accent); outline-offset: -2px; }
.notebook-name { overflow: hidden; text-overflow: ellipsis; }
.notebook-meta { color: var(--ink-3); font-size: 12px; flex: none; }
.notebook-empty { padding: 8px; color: var(--ink-3); }
.heading-nav { display: flex; flex-direction: column; gap: 2px; margin-top: 4px; }
.heading-link { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; width: 100%; min-height: 30px; padding: 6px 8px; border: 0; border-radius: var(--r-sm); background: none; text-align: left; }
.heading-link:hover { background: var(--surface-2); }
.heading-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.heading-page { color: var(--ink-3); font-size: 12px; white-space: nowrap; }
.heading-empty { margin: 0; color: var(--ink-3); }
.page-dialog { position: fixed; inset: 0; z-index: 80; background: var(--bar); display: flex; align-items: center; justify-content: center; padding: 24px; }
.page-dialog[hidden] { display: none; }
.page-panel { background: var(--surface); border-radius: var(--r); box-shadow: var(--shadow-lg); display: flex; flex-direction: column; max-height: 94vh; max-width: 94vw; overflow: hidden; }
.page-header { display: flex; align-items: center; justify-content: flex-start; gap: 16px; padding: 10px 12px 10px 16px; border-bottom: 1px solid var(--line); }
.page-header h2 { margin: 0 auto 0 0; font-size: 14px; color: var(--ink); white-space: nowrap; }
.page-actions { display: flex; align-items: center; gap: 6px; }
.page-actions button { min-width: 32px; padding: 0 8px; }
.page-pager { display: flex; align-items: center; gap: 2px; }
.page-zoom { display: flex; align-items: center; gap: 2px; }
.page-stage { flex: 1 1 auto; min-height: 0; overflow: auto; padding: 16px; background: var(--surface-2); }
.page-canvas { position: relative; margin: 0 auto; width: fit-content; line-height: 0; border-radius: 4px; box-shadow: 0 1px 4px rgba(0, 0, 0, .18); }
.page-canvas.placing { cursor: crosshair; outline: 2px dashed var(--accent); outline-offset: 4px; }
.page-canvas img { display: block; width: 100%; height: auto; user-select: none; background: var(--paper); }
.page-text { max-width: 680px; margin: 0 auto; padding: 20px 22px 24px; background: var(--surface); border-radius: var(--r); box-shadow: 0 1px 4px rgba(0, 0, 0, .18); }
.page-text[hidden] { display: none; }
.page-text-meta { margin: 0 0 10px; font-size: 12px; color: var(--ink-3); }
.page-text-meta:empty { display: none; }
.page-text-body { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; font-size: 15px; line-height: 1.55; color: var(--ink); }
.textbox-layer { position: absolute; inset: 0; line-height: 1.25; }
.textbox-wrap { position: absolute; line-height: 1.25; }
.textbox { min-height: 1.2em; padding: 2px 4px; border-radius: 4px; background: rgba(47, 111, 235, .08); box-shadow: inset 0 0 0 1px rgba(47, 111, 235, .3); color: #111827; white-space: pre-wrap; overflow-wrap: anywhere; cursor: text; }
.textbox:focus { background: rgba(255, 255, 255, .96); box-shadow: inset 0 0 0 2px rgba(47, 111, 235, .6); outline: none; }
.textbox-remove { position: absolute; top: -12px; right: -12px; display: none; width: 24px; height: 24px; min-height: 0; padding: 0; border-radius: 50%; font-size: 12px; line-height: 1; background: #ffffff; color: #111827; border-color: #9aa6b2; }
.textbox-grip { position: absolute; top: -12px; left: -14px; display: none; width: 24px; height: 24px; min-height: 0; padding: 0; border-radius: 50%; font-size: 12px; line-height: 1; cursor: grab; background: #ffffff; color: #111827; border-color: #9aa6b2; }
.textbox-grip:active { cursor: grabbing; }
.textbox-wrap:hover .textbox-remove, .textbox-wrap:focus-within .textbox-remove { display: block; }
.textbox-wrap:hover .textbox-grip, .textbox-wrap:focus-within .textbox-grip { display: block; }
.page-tile.heading-target { animation: heading-target 1.6s ease-out; }
@keyframes heading-target { 0% { box-shadow: 0 0 0 3px var(--accent); } 100% { box-shadow: 0 0 0 3px transparent; } }
.workspace { min-width: 0; display: flex; flex-direction: column; }
.toolbar { height: 60px; border-bottom: 1px solid var(--line); background: var(--surface); display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 0 18px; }
.toolbar-title { display: flex; align-items: center; gap: 10px; min-width: 0; }
.toolbar-actions { display: flex; align-items: center; gap: 8px; }
.density { display: inline-flex; border: 1px solid var(--line-2); border-radius: var(--r-sm); overflow: hidden; }
.density button { border: 0; border-radius: 0; min-width: 36px; min-height: 32px; padding: 0 10px; background: transparent; }
.density button + button { border-left: 1px solid var(--line); }
.density button[aria-pressed="true"] { background: var(--accent-soft); color: var(--accent); }
.status { min-height: 24px; padding: 6px 18px 0; font-size: 14px; color: var(--ink-3); }
.status.error { color: #b8453a; }
.status.success { color: #2a7a55; }
.page-grid { --tile-width: 220px; position: relative; padding: 18px; display: grid; grid-template-columns: repeat(auto-fill, minmax(var(--tile-width), 1fr)); gap: 18px 14px; align-items: start; overflow: auto; }
.page-tile { position: relative; min-width: 0; overflow: visible; cursor: grab; -webkit-touch-callout: none; -webkit-user-select: none; user-select: none; }
.page-tile:active { cursor: grabbing; }
.page-grip { width: 10px; height: 15px; flex: none; background-image: radial-gradient(currentColor 1.1px, transparent 1.3px); background-size: 5px 5px; opacity: .5; }
.page-tile:hover .page-grip { opacity: .9; }
.page-tile.dragging { opacity: .4; }
.page-tile.lifted { opacity: .94; z-index: 3; }
.page-tile.lifted .page-frame { box-shadow: 0 12px 26px rgba(0, 0, 0, .28); }
.page-frame { position: relative; border-radius: var(--r-sm); border: 1px solid var(--line); background: var(--paper); overflow: hidden; box-shadow: 0 1px 2px rgba(17, 22, 28, .05); transition: box-shadow .15s ease, transform .15s ease; }
.page-tile:hover .page-frame, .page-tile:focus-within .page-frame { box-shadow: var(--shadow); transform: translateY(-1px); }
.page-frame img { display: block; width: 100%; aspect-ratio: 1404 / 1872; object-fit: contain; opacity: 0; transition: opacity .2s ease; }
.page-frame img.loaded { opacity: 1; }
.page-meta { display: flex; align-items: center; gap: 6px; padding: 6px 2px 0; font-size: 12px; color: var(--ink-3); white-space: nowrap; touch-action: none; }
.page-number { color: var(--ink-2); }
.page-badges { display: inline-flex; gap: 6px; flex: 1; min-width: 0; overflow: hidden; }
.page-menu-button { margin-left: auto; min-width: 28px; min-height: 28px; padding: 0; display: inline-flex; align-items: center; justify-content: center; font-size: 14px; line-height: 1; color: var(--ink-2); }
.page-menu { position: absolute; top: calc(100% - 2px); right: 0; z-index: 20; min-width: 190px; padding: 4px; display: flex; flex-direction: column; border: 1px solid var(--line-2); border-radius: var(--r); background: var(--surface); box-shadow: var(--shadow); }
.page-menu[hidden] { display: none; }
.page-menu button { border: 0; border-radius: var(--r-sm); min-height: 34px; padding: 6px 10px; text-align: left; background: transparent; }
.page-menu button:hover { background: var(--surface-2); }
.badge { font-size: 12px; color: var(--ink-3); }
.page-skeleton { aspect-ratio: 1404 / 1872; border-radius: var(--r-sm); background: linear-gradient(100deg, var(--surface-2) 30%, var(--line) 50%, var(--surface-2) 70%); background-size: 300% 100%; animation: skeleton 1.2s ease-in-out infinite; }
@keyframes skeleton { from { background-position: 100% 0; } to { background-position: 0 0; } }
.grid-error { grid-column: 1 / -1; color: var(--ink-3); }
.drop-line { position: absolute; width: 3px; border-radius: 2px; background: var(--accent); pointer-events: none; }
.drop-line[hidden] { display: none; }
.order-bar { position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%); z-index: 65; display: flex; align-items: center; gap: 10px; padding: 8px 10px 8px 16px; border-radius: 999px; background: var(--surface); border: 1px solid var(--line-2); box-shadow: var(--shadow); }
.order-bar[hidden] { display: none; }
.order-bar-text { font-size: 14px; color: var(--ink-2); white-space: nowrap; }
.toast { position: fixed; left: 50%; bottom: 78px; transform: translateX(-50%); z-index: 90; padding: 8px 14px; border-radius: 999px; background: var(--ink); color: var(--bg); font-size: 14px; box-shadow: var(--shadow); }
.toast[hidden] { display: none; }
.move-dialog { position: fixed; inset: 0; z-index: 60; display: flex; align-items: center; justify-content: center; padding: 24px; background: var(--bar); }
.move-dialog[hidden] { display: none; }
.move-panel { width: min(420px, 100%); max-height: min(620px, calc(100vh - 48px)); display: flex; flex-direction: column; border: 1px solid var(--line-2); border-radius: var(--r); background: var(--surface); box-shadow: var(--shadow-lg); overflow: hidden; }
.move-header { min-height: 48px; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 0 12px 0 14px; border-bottom: 1px solid var(--line); }
.move-header h2 { margin: 0; color: var(--ink); font-size: 20px; }
.move-close { min-height: 30px; padding: 0 9px; }
.move-search { margin: 12px; min-height: 36px; border: 1px solid var(--line-2); border-radius: var(--r-sm); padding: 0 10px; font: inherit; background: var(--surface); color: var(--ink); }
.move-list-heading { padding: 0 16px 7px; color: var(--ink-3); font-size: 12px; }
.move-target-list { overflow: auto; padding: 0 8px 8px; }
.move-target-list button { width: 100%; display: flex; flex-direction: column; align-items: flex-start; justify-content: center; text-align: left; border: 0; border-radius: var(--r-sm); min-height: 48px; padding: 6px 8px; background: transparent; }
.move-target-list button:hover { background: var(--surface-2); }
.move-target-name { color: var(--ink); font-size: 14px; }
.move-target-meta { color: var(--ink-3); font-size: 12px; }
.move-empty { padding: 12px 8px; color: var(--ink-3); }
@media (max-width: 760px) {
  .toolbar { height: auto; min-height: 60px; align-items: flex-start; flex-direction: column; padding: 12px; }
  .toolbar-actions { flex-wrap: wrap; }
}
@media (max-width: 560px) {
  .page-dialog { padding: 0; }
  .page-panel { width: 100%; height: 100dvh; max-height: none; max-width: none; border-radius: 0; }
  .page-header { flex-wrap: wrap; row-gap: 6px; padding: 8px 10px; padding-top: calc(8px + env(safe-area-inset-top)); }
  .page-header h2 { font-size: 16px; }
  .page-actions { order: 3; width: 100%; flex-wrap: wrap; }
  .page-stage { padding: 8px 8px calc(8px + env(safe-area-inset-bottom)); }
  .page-text { padding: 14px 12px 18px; }
  .page-text-body { font-size: 14px; }
}
@media (pointer: coarse) {
  button, .drawer-close, .heading-link, .notebook, .density button { min-height: 44px; }
  .page-menu-button, .textbox-grip, .textbox-remove, .density button, .page-actions button { min-width: 44px; min-height: 44px; }
  .page-meta { min-height: 44px; }
}
"""


_JS = """
const grid = document.querySelector('.page-grid');
const refreshNote = document.querySelector('#refresh-note');
const undoOrder = document.querySelector('#undo-order');
const applyOrder = document.querySelector('#apply-order');
const orderBar = document.querySelector('#order-bar');
const orderBarText = document.querySelector('#order-bar-text');
const toastEl = document.querySelector('#toast');
const densityButtons = [...document.querySelectorAll('[data-density]')];
const DENSITY_WIDTHS = { s: 170, m: 220, l: 320 };
const DENSITY_KEY = 'organizer.density';
const statusEl = document.querySelector('#organizer-status');
let originalOrder = currentOrder();
let draggedTile = null;
let pointerDragging = false;
let pointerTap = null;
let touchHold = null;
let dragPoint = null;
let dragScroll = null;
const SCROLL_EDGE = 90;
const SCROLL_STEP = 16;
let touchDragging = false;
const TOUCH_HOLD_MS = 320;
let movingPage = false;
let dragStartedDirty = false;
let dragSlots = [];
let pointerDropTarget = null;
let activeMoveTile = null;
let moveOpener = null;
const notebooksDrawer = document.querySelector('#notebooks-drawer');
const headingsDrawer = document.querySelector('#headings-drawer');

const drawerOpeners = new Map();

function setDrawer(drawer, open, moveFocus = true) {
  if (!drawer) return;
  const wasOpen = drawer.classList.contains('open');
  drawer.classList.toggle('open', open);
  drawer.setAttribute('aria-hidden', String(!open));
  const toggle = document.querySelector('[aria-controls="' + drawer.id + '"]');
  if (toggle) toggle.setAttribute('aria-expanded', String(open));
  if (open && !wasOpen) {
    drawerOpeners.set(drawer, document.activeElement);
    if (moveFocus) (drawer.querySelector('.drawer-close') || drawer).focus();
  } else if (!open && wasOpen) {
    const opener = drawerOpeners.get(drawer);
    drawerOpeners.delete(drawer);
    if (drawer.contains(document.activeElement) && opener && opener.isConnected) opener.focus();
  }
}

function toggleDrawer(drawer) {
  if (!drawer) return;
  setDrawer(drawer, !drawer.classList.contains('open'));
}

function closeDrawers() {
  setDrawer(notebooksDrawer, false);
  setDrawer(headingsDrawer, false);
}

function maybeOpenNotebooksDrawer(clientX) {
  if (clientX <= 72 && notebooksDrawer && !notebooksDrawer.classList.contains('open')) {
    setDrawer(notebooksDrawer, true, false);
  }
}

function applyDensity(step) {
  if (!grid) return;
  const width = DENSITY_WIDTHS[step] || DENSITY_WIDTHS.m;
  grid.style.setProperty('--tile-width', width + 'px');
  densityButtons.forEach((button) => button.setAttribute('aria-pressed', String(button.dataset.density === step)));
  try {
    window.localStorage.setItem(DENSITY_KEY, step);
  } catch (error) {
    /* storage unavailable: the choice holds for this page only */
  }
}

densityButtons.forEach((button) => button.addEventListener('click', () => applyDensity(button.dataset.density)));

try {
  const savedDensity = window.localStorage.getItem(DENSITY_KEY);
  if (savedDensity && DENSITY_WIDTHS[savedDensity]) applyDensity(savedDensity);
} catch (error) {
  /* storage unavailable */
}

document.querySelectorAll('.page-skeleton').forEach((node) => node.remove());
document.querySelectorAll('.page-tile img').forEach((img) => {
  const reveal = () => img.classList.add('loaded');
  if (img.complete) reveal();
  else {
    img.addEventListener('load', reveal, { once: true });
    img.addEventListener('error', reveal, { once: true });
  }
});

const dropLine = document.createElement('div');
dropLine.className = 'drop-line';
dropLine.hidden = true;
grid?.appendChild(dropLine);

function showDropLine() {
  if (!grid || !draggedTile || !dropLine) return;
  const rect = draggedTile.getBoundingClientRect();
  const gridRect = grid.getBoundingClientRect();
  dropLine.hidden = false;
  dropLine.style.left = rect.left - gridRect.left + grid.scrollLeft - 8 + 'px';
  dropLine.style.top = rect.top - gridRect.top + grid.scrollTop + 'px';
  dropLine.style.height = rect.height + 'px';
}

const notebookFilter = document.querySelector('#notebook-filter');

function filterNotebooks() {
  if (!notebookFilter) return;
  const query = notebookFilter.value.trim().toLowerCase();
  let shown = 0;
  document.querySelectorAll('.notebook').forEach((link) => {
    const name = (link.dataset.notebookName || '').toLowerCase();
    const visible = !query || name.includes(query);
    link.hidden = !visible;
    if (visible) shown += 1;
  });
  const empty = document.querySelector('.notebook-empty');
  if (empty) empty.hidden = shown !== 0;
}

notebookFilter?.addEventListener('input', filterNotebooks);

let toastTimer = null;

function showToast(message) {
  if (!toastEl) return;
  toastEl.textContent = message;
  toastEl.hidden = false;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastEl.hidden = true;
  }, 1800);
}

function currentOrder() {
  return [...document.querySelectorAll('.page-tile')].map((tile) => tile.dataset.pageId);
}

function orderedTiles() {
  return grid ? [...grid.querySelectorAll('.page-tile')] : [];
}

function visibleOrderTiles() {
  return orderedTiles().filter((tile) => !tile.hidden);
}

function setStatus(message, kind = '') {
  if (!statusEl) return;
  statusEl.textContent = message;
  statusEl.className = `status ${kind}`.trim();
}

function isDirty() {
  return currentOrder().join('\\u0000') !== originalOrder.join('\\u0000');
}

function movedPageCount() {
  const now = currentOrder();
  return now.filter((pageId, index) => originalOrder[index] !== pageId).length;
}

function updateOrderButtons() {
  const dirty = isDirty();
  if (undoOrder) undoOrder.disabled = !dirty;
  if (applyOrder) applyOrder.disabled = !dirty || movingPage;
  if (orderBar) orderBar.hidden = !dirty;
  if (orderBarText) {
    const moved = movedPageCount();
    orderBarText.textContent = dirty ? `Reorder — ${moved} page${moved === 1 ? '' : 's'} moved` : '';
  }
}

function refreshNotebook() {
  if (!grid) return;
  const url = new URL('/organizer', window.location.origin);
  url.searchParams.set('notebook', grid.dataset.notebook || '');
  url.searchParams.set('refresh_note', String(Date.now()));
  window.location.assign(url.toString());
}

function renumberTiles() {
  orderedTiles().forEach((tile, index) => {
    const pageNumber = index + 1;
    tile.dataset.position = String(pageNumber);
    const label = tile.querySelector('.page-number');
    const image = tile.querySelector('img');
    if (label) label.textContent = `Page ${pageNumber}`;
    if (image) image.alt = `Page ${pageNumber}`;
  });
}

function buildInsertionSlots() {
  if (!grid || !draggedTile) return;
  const tiles = visibleOrderTiles().filter((tile) => tile !== draggedTile);
  dragSlots = [];
  tiles.forEach((tile, index) => {
    const rect = tile.getBoundingClientRect();
    const y = rect.top + rect.height / 2;
    dragSlots.push({ index, x: rect.left, y });
    dragSlots.push({ index: index + 1, x: rect.right, y });
  });
}

function insertionIndexFromPointer(clientX, clientY) {
  if (!dragSlots.length) buildInsertionSlots();
  if (!dragSlots.length) return 0;
  let best = dragSlots[0];
  let bestDistance = Number.POSITIVE_INFINITY;
  dragSlots.forEach((slot) => {
    const distance = Math.hypot(clientX - slot.x, clientY - slot.y);
    if (distance < bestDistance) {
      best = slot;
      bestDistance = distance;
    }
  });
  return best.index;
}

function moveDraggedTile(clientX, clientY) {
  if (!grid || !draggedTile) return;
  const tiles = visibleOrderTiles().filter((tile) => tile !== draggedTile);
  const insertIndex = insertionIndexFromPointer(clientX, clientY);
  grid.insertBefore(draggedTile, tiles[insertIndex] || null);
  renumberTiles();
  updateOrderButtons();
  showDropLine();
}

function startDrag(tile) {
  draggedTile = tile;
  dragStartedDirty = isDirty();
  tile.classList.add('dragging');
  buildInsertionSlots();
}

function clearDrag() {
  draggedTile?.classList.remove('dragging');
  draggedTile?.classList.remove('lifted');
  draggedTile = null;
  touchDragging = false;
  dragPoint = null;
  if (dragScroll) cancelAnimationFrame(dragScroll);
  dragScroll = null;
  dragStartedDirty = false;
  dragSlots = [];
  updatePointerDropTarget(null);
  setDrawer(notebooksDrawer, false);
  if (dropLine) dropLine.hidden = true;
}

function restoreOriginalOrder() {
  if (!grid) return;
  const byId = Object.fromEntries([...grid.querySelectorAll('.page-tile')].map((tile) => [tile.dataset.pageId, tile]));
  originalOrder.forEach((pageId) => {
    if (byId[pageId]) grid.appendChild(byId[pageId]);
  });
  renumberTiles();
  setStatus('');
  updateOrderButtons();
}

function resetToOriginalOrderForMove() {
  if (!grid) return;
  const byId = Object.fromEntries([...grid.querySelectorAll('.page-tile')].map((tile) => [tile.dataset.pageId, tile]));
  originalOrder.forEach((pageId) => {
    if (byId[pageId]) grid.appendChild(byId[pageId]);
  });
  renumberTiles();
}

function endpoint(action) {
  const paths = {
    preview: '/reorder/preview',
    apply: '/reorder/apply',
  };
  return `/api/notebooks/${encodeURIComponent(grid.dataset.notebook)}${paths[action]}`;
}

async function postOrder(action) {
  const response = await fetch(endpoint(action), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      expected_revision: grid.dataset.revision,
      page_order: currentOrder(),
    }),
  });
  const payload = await response.json();
  if (!response.ok || payload.ok === false) {
    throw new Error(payload.error || payload.reason || 'reorder failed');
  }
  return payload;
}

async function applyReorder() {
  if (!isDirty()) return;
  if (applyOrder) applyOrder.disabled = true;
  setStatus('Applying...');
  try {
    await postOrder('preview');
    await postOrder('apply');
    setStatus('Applied. Refreshing...', 'success');
    window.location.assign(`/organizer?notebook=${encodeURIComponent(grid.dataset.notebook)}`);
  } catch (error) {
    setStatus(error.message, 'error');
    updateOrderButtons();
  }
}

function moveEndpoint(pageId) {
  return `/api/notebooks/${encodeURIComponent(grid.dataset.notebook)}/pages/${encodeURIComponent(pageId)}/move`;
}

async function postMove(pageId, targetNotebook) {
  const response = await fetch(moveEndpoint(pageId), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      source_revision: grid.dataset.revision,
      target_notebook: targetNotebook,
    }),
  });
  const payload = await response.json();
  if (!response.ok || payload.ok === false) {
    const message = payload.reason === 'partial_move_target_uploaded_source_failed'
      ? `Page may now exist in both notes: ${payload.error || payload.reason}`
      : payload.error || payload.reason || 'move failed';
    throw new Error(message);
  }
  return payload;
}

async function movePageToNotebook(tile, targetNotebook) {
  if (!grid || !tile || movingPage) return;
  if (targetNotebook === grid.dataset.notebook) return;
  if (isDirty() && (!draggedTile || draggedTile !== tile || dragStartedDirty)) {
    setStatus('Apply or undo the current reorder before moving pages to another note.', 'error');
    return;
  }
  movingPage = true;
  updateOrderButtons();
  setStatus(`Moving page to ${targetNotebook}...`);
  try {
    resetToOriginalOrderForMove();
    const pageId = tile.dataset.pageId;
    const payload = await postMove(pageId, targetNotebook);
    tile.remove();
    if (payload.source_revision) grid.dataset.revision = payload.source_revision;
    originalOrder = currentOrder();
    renumberTiles();
    setStatus(`Moved page to ${targetNotebook}.`, 'success');
  } catch (error) {
    setStatus(error.message, 'error');
  } finally {
    movingPage = false;
    clearDrag();
    updateOrderButtons();
  }
}

function filterMoveTargets() {
  const dialog = document.querySelector('.move-dialog');
  const query = document.querySelector('#move-search')?.value.trim().toLowerCase() || '';
  const targets = [...document.querySelectorAll('[data-move-target="notebook"]')];
  let visibleCount = 0;
  targets.forEach((target) => {
    const visible = !query || (target.dataset.moveSearch || '').includes(query);
    target.hidden = !visible;
    if (visible) visibleCount += 1;
  });
  const empty = dialog?.querySelector('.move-empty');
  if (empty) empty.hidden = visibleCount !== 0;
}

function visibleOpener(tile) {
  const focused = document.activeElement;
  const usable = focused instanceof HTMLElement && focused !== document.body && focused.getClientRects().length > 0;
  return usable ? focused : tile.querySelector('.page-menu-button');
}

function openMoveDialog(tile) {
  const dialog = document.querySelector('.move-dialog');
  if (!dialog || !tile) return;
  activeMoveTile = tile;
  moveOpener = visibleOpener(tile);
  dialog.hidden = false;
  const search = dialog.querySelector('#move-search');
  if (search) {
    search.value = '';
    filterMoveTargets();
    search.focus();
  }
}

function closeMoveDialog() {
  const dialog = document.querySelector('.move-dialog');
  const wasOpen = Boolean(dialog && !dialog.hidden);
  if (dialog) dialog.hidden = true;
  activeMoveTile = null;
  const focusLost = dialog.contains(document.activeElement) || document.activeElement === document.body;
  if (wasOpen && focusLost && moveOpener && moveOpener.isConnected) moveOpener.focus();
  moveOpener = null;
}

function notebookDropTargetFromPointer(clientX, clientY) {
  const target = document.elementFromPoint(clientX, clientY)?.closest('[data-drop-target="notebook"]');
  if (!target || target.dataset.notebookName === grid?.dataset.notebook) return null;
  return target;
}

function updatePointerDropTarget(target) {
  if (pointerDropTarget === target) return;
  pointerDropTarget?.classList.remove('drop-hover');
  pointerDropTarget = target;
  pointerDropTarget?.classList.add('drop-hover');
}

grid?.addEventListener('dragstart', (event) => {
  if (event.target.closest('.page-menu-button, .page-menu, .move-dialog')) {
    event.preventDefault();
    return;
  }
  const tile = event.target.closest('.page-tile');
  if (!tile) return;
  startDrag(tile);
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', tile.dataset.pageId || '');
});

grid?.addEventListener('dragover', (event) => {
  event.preventDefault();
  maybeOpenNotebooksDrawer(event.clientX);
  moveDraggedTile(event.clientX, event.clientY);
});

grid?.addEventListener('drop', (event) => {
  event.preventDefault();
  setStatus('');
  updateOrderButtons();
});

grid?.addEventListener('dragend', () => {
  clearDrag();
  updateOrderButtons();
});

function cancelTouchHold() {
  if (touchHold?.timer) clearTimeout(touchHold.timer);
  touchHold = null;
}

function beginTouchDrag() {
  if (!touchHold) return;
  const tile = touchHold.tile;
  touchHold = null;
  touchDragging = true;
  pointerDragging = true;
  pointerTap = null;
  startDrag(tile);
  tile.classList.add('lifted');
}

grid?.addEventListener('pointerdown', (event) => {
  if (event.button !== 0 || event.target.closest('.page-menu-button, .page-menu, .move-dialog')) return;
  const tile = event.target.closest('.page-tile');
  if (!tile) return;
  event.preventDefault();
  if (event.pointerType === 'touch') {
    touchHold = { tile, x: event.clientX, y: event.clientY, timer: setTimeout(beginTouchDrag, TOUCH_HOLD_MS) };
    event.target.setPointerCapture?.(event.pointerId);
    return;
  }
  startDrag(tile);
  pointerDragging = true;
  pointerTap = { x: event.clientX, y: event.clientY, tile };
  event.target.setPointerCapture?.(event.pointerId);
});

document.addEventListener('touchmove', (event) => {
  if (touchDragging) event.preventDefault();
}, { passive: false });

grid?.addEventListener('contextmenu', (event) => {
  if (touchHold || touchDragging) event.preventDefault();
});

function autoScrollTick() {
  dragScroll = null;
  if (!pointerDragging || !dragPoint) return;
  const y = dragPoint.y;
  let delta = 0;
  if (y < SCROLL_EDGE) delta = -SCROLL_STEP;
  else if (y > window.innerHeight - SCROLL_EDGE) delta = SCROLL_STEP;
  if (!delta) return;
  const before = window.scrollY;
  window.scrollBy(0, delta);
  if (window.scrollY !== before) {
    dragSlots = [];
    moveDraggedTile(dragPoint.x, dragPoint.y);
  }
  dragScroll = requestAnimationFrame(autoScrollTick);
}

window.addEventListener('pointermove', (event) => {
  if (touchHold) {
    if (Math.hypot(event.clientX - touchHold.x, event.clientY - touchHold.y) > 8) cancelTouchHold();
    return;
  }
  if (!pointerDragging) return;
  event.preventDefault();
  if (pointerTap && Math.hypot(event.clientX - pointerTap.x, event.clientY - pointerTap.y) > 6) pointerTap = null;
  dragPoint = { x: event.clientX, y: event.clientY };
  maybeOpenNotebooksDrawer(event.clientX);
  const target = notebookDropTargetFromPointer(event.clientX, event.clientY);
  updatePointerDropTarget(target);
  if (!target) moveDraggedTile(event.clientX, event.clientY);
  if (!dragScroll) dragScroll = requestAnimationFrame(autoScrollTick);
});

async function endPointerDrag(event) {
  if (touchHold) {
    const hold = touchHold;
    cancelTouchHold();
    if (event.type === 'pointerup' && Math.hypot(event.clientX - hold.x, event.clientY - hold.y) <= 6) await openPageView(hold.tile);
    return;
  }
  if (!pointerDragging) return;
  touchDragging = false;
  const target = pointerDropTarget || notebookDropTargetFromPointer(event.clientX, event.clientY);
  const tapped = event.type === 'pointerup' && pointerTap ? pointerTap.tile : null;
  pointerTap = null;
  pointerDragging = false;
  if (target && draggedTile) {
    await movePageToNotebook(draggedTile, target.dataset.notebookName);
    updatePointerDropTarget(null);
    return;
  }
  clearDrag();
  setStatus('');
  updateOrderButtons();
  if (tapped) await openPageView(tapped);
}

window.addEventListener('pointerup', endPointerDrag);
window.addEventListener('pointercancel', endPointerDrag);

undoOrder?.addEventListener('click', restoreOriginalOrder);
applyOrder?.addEventListener('click', applyReorder);
refreshNote?.addEventListener('click', refreshNotebook);

document.querySelector('#open-notebooks')?.addEventListener('click', () => toggleDrawer(notebooksDrawer));
document.querySelector('#open-headings')?.addEventListener('click', () => toggleDrawer(headingsDrawer));
document.querySelectorAll('[data-close-drawer]').forEach((button) => button.addEventListener('click', closeDrawers));
document.addEventListener('click', (event) => {
  closePageMenus();
  if (event.target.closest('.drawer') || event.target.closest('.drawer-toggle')) return;
  closeDrawers();
});

function closePageMenus(except) {
  document.querySelectorAll('.page-menu:not([hidden])').forEach((menu) => {
    if (menu === except) return;
    menu.hidden = true;
    const button = menu.closest('.page-tile')?.querySelector('.page-menu-button');
    if (button) button.setAttribute('aria-expanded', 'false');
  });
}

function togglePageMenu(button) {
  const menu = button.closest('.page-tile')?.querySelector('.page-menu');
  if (!menu) return;
  const opening = menu.hidden;
  closePageMenus(menu);
  menu.hidden = !opening;
  button.setAttribute('aria-expanded', String(opening));
  if (opening) menu.querySelector('button')?.focus();
}

grid?.addEventListener('click', async (event) => {
  const menuButton = event.target.closest('.page-menu-button');
  if (menuButton) {
    event.preventDefault();
    event.stopPropagation();
    togglePageMenu(menuButton);
    return;
  }
  const openItem = event.target.closest('.open-page');
  if (openItem) {
    event.preventDefault();
    event.stopPropagation();
    closePageMenus();
    await openPageView(openItem.closest('.page-tile'));
    return;
  }
  const moveItem = event.target.closest('.move-page');
  if (moveItem) {
    event.preventDefault();
    event.stopPropagation();
    closePageMenus();
    const tile = moveItem.closest('.page-tile');
    activeMoveTile = tile;
    openMoveDialog(tile);
    return;
  }
});

document.addEventListener('click', async (event) => {
  const target = event.target.closest('[data-move-target="notebook"]');
  if (!target) return;
  event.preventDefault();
  event.stopPropagation();
  await movePageToNotebook(activeMoveTile, target.dataset.moveNotebook);
  closeMoveDialog();
});

document.addEventListener('click', (event) => {
  if (event.target.closest('.move-panel') || event.target.closest('.move-page')) return;
  closeMoveDialog();
});

document.querySelector('.move-close')?.addEventListener('click', closeMoveDialog);
document.querySelector('#move-search')?.addEventListener('input', filterMoveTargets);
function openSurface() {
  if (pageDialog && !pageDialog.hidden) return pageDialog;
  const moveDialog = document.querySelector('.move-dialog');
  if (moveDialog && !moveDialog.hidden) return moveDialog;
  return document.querySelector('.drawer.open');
}

function tabbableIn(container) {
  const selector = 'a[href], button:not([disabled]), input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"]), [contenteditable="true"]';
  return [...container.querySelectorAll(selector)].filter(
    (el) => !el.hidden && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden'
  );
}

function keepFocusIn(event, container) {
  const items = tabbableIn(container);
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  const active = document.activeElement;
  if (event.shiftKey && (active === first || !container.contains(active))) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && (active === last || !container.contains(active))) {
    event.preventDefault();
    first.focus();
  }
}

document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    closePageView();
    closeMoveDialog();
    closeDrawers();
    closePageMenus();
    return;
  }
  if (pageDialog && !pageDialog.hidden && !event.target.isContentEditable && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
    event.preventDefault();
    stepPage(event.key === 'ArrowRight' ? 1 : -1);
    return;
  }
  if (event.key !== 'Tab') return;
  const surface = openSurface();
  if (surface) keepFocusIn(event, surface);
});

document.querySelectorAll('[data-drop-target="notebook"]').forEach((target) => {
  target.addEventListener('dragenter', (event) => {
    if (!draggedTile || target.dataset.notebookName === grid?.dataset.notebook) return;
    event.preventDefault();
    target.classList.add('drop-hover');
  });
  target.addEventListener('dragover', (event) => {
    if (!draggedTile || target.dataset.notebookName === grid?.dataset.notebook) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  });
  target.addEventListener('dragleave', () => {
    target.classList.remove('drop-hover');
  });
  target.addEventListener('drop', async (event) => {
    if (!draggedTile || target.dataset.notebookName === grid?.dataset.notebook) return;
    event.preventDefault();
    target.classList.remove('drop-hover');
    await movePageToNotebook(draggedTile, target.dataset.notebookName);
  });
});

document.querySelectorAll('[data-jump-page]').forEach((el) => el.addEventListener('click', () => {
  const tile = document.querySelector('.page-tile[data-page-id="' + el.dataset.jumpPage + '"]');
  if (!tile) return;
  tile.classList.remove('heading-target');
  void tile.offsetWidth;
  tile.classList.add('heading-target');
  tile.scrollIntoView({ behavior: 'smooth', block: 'center' });
}));

const pageDialog = document.querySelector('#page-dialog');
const pageCanvas = document.querySelector('#page-canvas');
const pageCanvasImage = document.querySelector('#page-canvas-image');
const textboxLayer = document.querySelector('#textbox-layer');
const pageDialogTitle = document.querySelector('#page-dialog-title');
const addTextBoxButton = document.querySelector('#add-text-box');
const pageText = document.querySelector('#page-text');
const pageTextMeta = document.querySelector('#page-text-meta');
const pageTextBody = document.querySelector('#page-text-body');
const pageTextToggle = document.querySelector('#page-text-toggle');
let pageTextMode = false;

function applyPageTextMode() {
  if (!pageCanvas || !pageText) return;
  pageCanvas.hidden = pageTextMode;
  pageText.hidden = !pageTextMode;
  pageTextToggle?.setAttribute('aria-pressed', String(pageTextMode));
  if (addTextBoxButton) addTextBoxButton.hidden = pageTextMode;
  const zoom = pageDialog?.querySelector('.page-zoom');
  if (zoom) zoom.hidden = pageTextMode;
  if (!pageTextMode) fitPageToStage();
}
const PAGE_MIN_SCALE = 0.45;
const PAGE_MAX_SCALE = 0.75;
const PAGE_STAGE_PADDING = 32;
const PAGE_NARROW_WIDTH = 700;
let activePage = null;
let activeTextBoxes = [];
let placingTextBox = false;
let pageOpener = null;
let pageZoom = 1;
const textBoxSaveTimers = new Map();

function pageScale() {
  if (!pageCanvas || !activePage) return 0.5;
  return (pageCanvas.clientWidth || 1) / activePage.width;
}

function scaleTextBoxes() {
  if (pageCanvas && activePage) pageCanvas.style.setProperty('--page-scale', String(pageScale()));
}

function pageFitWidth() {
  if (!activePage) return null;
  const header = pageDialog?.querySelector('.page-header');
  const headerHeight = header ? header.getBoundingClientRect().height : 56;
  const maxWidth = window.innerWidth * 0.94 - PAGE_STAGE_PADDING;
  const maxHeight = window.innerHeight * 0.94 - headerHeight - PAGE_STAGE_PADDING;
  const fit = Math.min(maxWidth / activePage.width, maxHeight / activePage.height);
  const floor = window.innerWidth < PAGE_NARROW_WIDTH ? PAGE_MIN_SCALE : 0;
  const scale = Math.min(PAGE_MAX_SCALE, Math.max(fit, floor)) * pageZoom;
  return Math.round(activePage.width * scale);
}

function fitPageToStage() {
  if (!pageCanvas || !activePage) return;
  const fitWidth = pageFitWidth();
  if (fitWidth) pageCanvas.style.width = fitWidth + 'px';
  scaleTextBoxes();
}

function stepPageZoom(factor) {
  if (!activePage) return;
  pageZoom = Math.max(0.5, Math.min(2.5, pageZoom * factor));
  fitPageToStage();
}

function stepPage(delta) {
  if (!activePage) return;
  const tiles = orderedTiles();
  const index = tiles.findIndex((tile) => tile.dataset.pageId === activePage.pageId);
  const next = tiles[index + delta];
  if (next) openPageView(next);
}

function positionTextBox(box) {
  const wrap = textboxLayer?.querySelector('[data-box-id="' + box.id + '"]');
  if (!wrap || !activePage) return;
  wrap.style.left = (box.x / activePage.width) * 100 + '%';
  wrap.style.top = (box.y / activePage.height) * 100 + '%';
  wrap.style.width = (box.w / activePage.width) * 100 + '%';
  wrap.style.setProperty('--box-font', String(box.font_size));
}

function drawTextBox(box) {
  if (!textboxLayer) return null;
  const wrap = document.createElement('div');
  wrap.className = 'textbox-wrap';
  wrap.dataset.boxId = box.id;
  const editor = document.createElement('div');
  editor.className = 'textbox';
  editor.contentEditable = 'true';
  editor.spellcheck = false;
  editor.style.fontSize = 'calc(var(--box-font, 34) * var(--page-scale, 0.5) * 1px)';
  editor.textContent = box.text || '';
  const grip = document.createElement('button');
  grip.type = 'button';
  grip.className = 'textbox-grip';
  grip.setAttribute('aria-label', 'Move text box');
  grip.title = 'Move text box';
  grip.textContent = '::::';
  grip.addEventListener('pointerdown', (event) => startTextBoxDrag(event, box));
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'textbox-remove';
  remove.setAttribute('aria-label', 'Delete text box');
  remove.textContent = 'x';
  remove.addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    deleteTextBox(box);
  });
  editor.addEventListener('input', () => {
    box.text = editor.innerText.trimEnd();
    scheduleTextBoxSave(box);
  });
  editor.addEventListener('blur', () => saveTextBox(box));
  wrap.append(grip, editor, remove);
  textboxLayer.appendChild(wrap);
  positionTextBox(box);
  return editor;
}

function startTextBoxDrag(event, box) {
  if (!pageCanvas || !activePage) return;
  event.preventDefault();
  event.stopPropagation();
  const rect = pageCanvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const startX = event.clientX;
  const startY = event.clientY;
  const originX = box.x;
  const originY = box.y;
  const scaleX = activePage.width / rect.width;
  const scaleY = activePage.height / rect.height;
  let moved = false;
  function onMove(moveEvent) {
    const dx = (moveEvent.clientX - startX) * scaleX;
    const dy = (moveEvent.clientY - startY) * scaleY;
    if (Math.abs(dx) + Math.abs(dy) > 2) moved = true;
    box.x = Math.max(0, Math.min(activePage.width - 40, Math.round(originX + dx)));
    box.y = Math.max(0, Math.min(activePage.height - 20, Math.round(originY + dy)));
    positionTextBox(box);
  }
  function onUp() {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
    window.removeEventListener('pointercancel', onUp);
    if (moved) saveTextBox(box);
  }
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
  window.addEventListener('pointercancel', onUp);
}

function pageTileFor(pageId) {
  return [...document.querySelectorAll('.page-tile')].find((tile) => tile.dataset.pageId === pageId) || null;
}

function updateTileTextBadge(pageId) {
  const badges = pageTileFor(pageId)?.querySelector('.page-badges');
  if (!badges) return;
  const hasBoxes = activeTextBoxes.some((box) => box.page_id === pageId && String(box.text || '').trim());
  const badge = badges.querySelector('[data-badge="text"]');
  if (hasBoxes && !badge) {
    const next = document.createElement('span');
    next.className = 'badge';
    next.dataset.badge = 'text';
    next.textContent = 'Text';
    badges.appendChild(next);
  } else if (!hasBoxes && badge) {
    badge.remove();
  }
}

function scheduleTextBoxSave(box) {
  if (textBoxSaveTimers.has(box.id)) clearTimeout(textBoxSaveTimers.get(box.id));
  textBoxSaveTimers.set(box.id, setTimeout(() => saveTextBox(box), 600));
}

async function saveTextBox(box) {
  if (!activePage) return;
  if (textBoxSaveTimers.has(box.id)) {
    clearTimeout(textBoxSaveTimers.get(box.id));
    textBoxSaveTimers.delete(box.id);
  }
  if (!String(box.text || '').trim()) {
    if (box.saved) await deleteTextBox(box);
    return;
  }
  const response = await fetch('/api/notebooks/' + encodeURIComponent(activePage.notebook) + '/textboxes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      id: box.id,
      page_id: box.page_id,
      x: box.x,
      y: box.y,
      w: box.w,
      h: box.h,
      text: box.text,
      font_size: box.font_size,
    }),
  }).catch(() => null);
  if (!response || !response.ok) {
    setStatus('Could not save the text box', 'error');
    return;
  }
  const firstSave = !box.saved;
  box.saved = true;
  updateTileTextBadge(box.page_id);
  if (firstSave) showToast('Text box saved');
}

async function deleteTextBox(box) {
  if (box.saved && activePage) {
    await fetch('/api/notebooks/' + encodeURIComponent(activePage.notebook) + '/textboxes/' + encodeURIComponent(box.id) + '/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    }).catch(() => null);
  }
  activeTextBoxes = activeTextBoxes.filter((item) => item.id !== box.id);
  const wrap = textboxLayer?.querySelector('[data-box-id="' + box.id + '"]');
  if (wrap) wrap.remove();
  updateTileTextBadge(box.page_id);
  showToast('Text box deleted');
}

function flushTextBoxSaves() {
  activeTextBoxes.forEach((box) => {
    if (textBoxSaveTimers.has(box.id)) saveTextBox(box);
  });
}

async function openPageView(tile) {
  if (!pageDialog || !pageCanvas || !pageCanvasImage || !textboxLayer || !grid) return;
  const wasOpen = !pageDialog.hidden;
  if (wasOpen) flushTextBoxSaves();
  const notebookName = grid.dataset.notebook || '';
  const pageId = tile.dataset.pageId || '';
  const width = Number(tile.dataset.pageWidth) || 1404;
  const height = Number(tile.dataset.pageHeight) || 1872;
  activePage = { notebook: notebookName, pageId: pageId, width: width, height: height };
  activeTextBoxes = [];
  placingTextBox = false;
  pageCanvas.classList.remove('placing');
  addTextBoxButton?.setAttribute('aria-pressed', 'false');
  textboxLayer.innerHTML = '';
  if (pageDialogTitle) pageDialogTitle.textContent = tile.querySelector('.page-number')?.textContent || 'Page';
  const revision = grid.dataset.revision || '';
  pageCanvasImage.src = '/api/notebooks/' + encodeURIComponent(notebookName) + '/pages/' + encodeURIComponent(pageId) + '/image?scale=0.75&revision=' + encodeURIComponent(revision);
  if (!wasOpen) pageOpener = visibleOpener(tile);
  pageDialog.hidden = false;
  fitPageToStage();
  applyPageTextMode();
  if (!wasOpen) addTextBoxButton?.focus();
  try {
    const response = await fetch('/api/notebooks/' + encodeURIComponent(notebookName) + '/textboxes');
    if (!response.ok) return;
    const all = await response.json();
    activeTextBoxes = all.filter((box) => box.page_id === pageId).map((box) => Object.assign({ saved: true }, box));
    activeTextBoxes.forEach(drawTextBox);
  } catch (error) {
    setStatus('Could not load the text boxes', 'error');
  }
  loadPageText(notebookName, pageId);
}

let pageTextView = 0;

async function loadPageText(notebookName, pageId) {
  if (!pageText || !pageTextMeta || !pageTextBody) return;
  const view = ++pageTextView;
  pageTextMeta.textContent = '';
  pageTextBody.textContent = '';
  try {
    const response = await fetch('/api/notebooks/' + encodeURIComponent(notebookName) + '/pages/' + encodeURIComponent(pageId) + '/text');
    if (!response.ok) return;
    const data = await response.json();
    if (view !== pageTextView) return;
    if (data.state === 'read') {
      const when = data.read_at ? new Date(data.read_at).toLocaleString() : '';
      pageTextMeta.textContent = 'Read by ' + (data.model || 'a model') + (when ? ' on ' + when : '');
      pageTextBody.textContent = data.text && data.text.trim() ? data.text : '(this page reads blank)';
    } else if (data.state === 'unread') {
      pageTextBody.textContent = 'Not read yet.';
    } else {
      pageTextBody.textContent = 'No reading of this page yet.';
    }
    applyPageTextMode();
  } catch (error) {
    return;
  }
}

pageTextToggle?.addEventListener('click', () => {
  pageTextMode = !pageTextMode;
  applyPageTextMode();
});

function closePageView() {
  if (!pageDialog || pageDialog.hidden) return;
  flushTextBoxSaves();
  pageDialog.hidden = true;
  activePage = null;
  activeTextBoxes = [];
  pageZoom = 1;
  pageTextView++;
  pageTextMode = false;
  applyPageTextMode();
  if (textboxLayer) textboxLayer.innerHTML = '';
  if (pageOpener && pageOpener.isConnected) pageOpener.focus();
  pageOpener = null;
}

function startTextBoxPlacement() {
  if (!activePage || !pageCanvas) return;
  placingTextBox = true;
  pageCanvas.classList.add('placing');
  addTextBoxButton?.setAttribute('aria-pressed', 'true');
  setStatus('Click the page where the text box goes.');
}

pageCanvas?.addEventListener('click', (event) => {
  if (!placingTextBox || !activePage) return;
  if (event.target.closest('.textbox-wrap')) return;
  const rect = pageCanvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const pointX = ((event.clientX - rect.left) / rect.width) * activePage.width;
  const pointY = ((event.clientY - rect.top) / rect.height) * activePage.height;
  placingTextBox = false;
  pageCanvas.classList.remove('placing');
  addTextBoxButton?.setAttribute('aria-pressed', 'false');
  setStatus('');
  const box = {
    id: Math.random().toString(16).slice(2, 14),
    page_id: activePage.pageId,
    x: Math.max(0, Math.round(pointX - 12)),
    y: Math.max(0, Math.round(pointY - 12)),
    w: Math.round(activePage.width * 0.45),
    h: 120,
    text: '',
    font_size: 34,
    saved: false,
  };
  activeTextBoxes.push(box);
  const editor = drawTextBox(box);
  if (editor) editor.focus();
});

addTextBoxButton?.addEventListener('click', startTextBoxPlacement);
document.querySelector('.page-close')?.addEventListener('click', closePageView);
document.querySelector('#page-prev')?.addEventListener('click', () => stepPage(-1));
document.querySelector('#page-next')?.addEventListener('click', () => stepPage(1));
document.querySelector('#page-zoom-out')?.addEventListener('click', () => stepPageZoom(1 / 1.25));
document.querySelector('#page-zoom-in')?.addEventListener('click', () => stepPageZoom(1.25));
window.addEventListener('resize', fitPageToStage);
"""
