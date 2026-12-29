from __future__ import annotations

from datetime import datetime
from html import escape
from typing import Any
from urllib.parse import quote


def render_index(*, notebooks: list[dict[str, Any]], snapshot: dict[str, Any]) -> str:
    notebook_name = str(snapshot.get("notebook_name") or "")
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
    <nav class="notebook-list">{_render_notebooks(notebooks, notebook_name)}</nav>
  </aside>
  <aside class="drawer drawer-right" id="headings-drawer" aria-hidden="true" aria-label="Headings">
    <div class="drawer-head">
      <h2>Headings</h2>
      <button class="drawer-close" type="button" data-close-drawer aria-label="Close headings">Close</button>
    </div>
    <nav class="heading-nav" aria-label="Headings">
      {_render_heading_nav(snapshot)}
    </nav>
  </aside>
  <section class="workspace">
    <header class="toolbar">
      <div class="toolbar-title">
        <button id="open-notebooks" class="drawer-toggle" type="button" aria-controls="notebooks-drawer" aria-expanded="false">Notebooks</button>
        <h1>{escape(notebook_name)}</h1>
      </div>
      <div class="toolbar-actions">
        <button id="refresh-note" type="button">Refresh</button>
        <button id="undo-order" type="button" disabled>Undo</button>
        <button id="apply-order" type="button" disabled>Apply</button>
        <label class="zoom">Zoom <input type="range" min="160" max="420" value="220"></label>
        <button id="open-headings" class="drawer-toggle" type="button" aria-controls="headings-drawer" aria-expanded="false">Headings</button>
      </div>
    </header>
    <div id="organizer-status" class="status" role="status" aria-live="polite"></div>
    <main class="page-grid" data-notebook="{escape(notebook_name)}" data-revision="{escape(str(snapshot.get("revision") or ""))}">
      {_render_pages(notebook_name, snapshot, notebooks)}
    </main>
  </section>
  {_render_move_dialog(notebook_name, notebooks)}
  {_render_page_dialog()}
  <script>{_JS}</script>
</body>
</html>
"""


def _render_notebooks(notebooks: list[dict[str, Any]], current: str) -> str:
    items = []
    for notebook in notebooks:
        name = str(notebook.get("name") or "")
        active = " active" if name == current else ""
        items.append(
            f'<a class="notebook{active}" href="/organizer?notebook={quote(name)}" data-drop-target="notebook" data-notebook-name="{escape(name)}">{escape(name)}</a>'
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
  <div class="page-meta"><span class="page-number">Page {page_number}</span>{badges}<button class="page-menu-button" type="button" aria-haspopup="true" aria-expanded="false" aria-label="Page {page_number} actions" title="Page actions">&#8943;</button><div class="page-menu" role="menu" hidden><button class="open-page" type="button" role="menuitem">Open page</button><button class="move-page" type="button" role="menuitem">Move to another note</button></div></div>
  <img src="{image_src}" alt="Page {page_number}" loading="lazy" decoding="async">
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
    if textbox_count:
        badges.append('<span class="badge" data-badge="text">Text</span>')
    if keyword_count:
        badges.append('<span class="badge">Keyword</span>')
    if link_count:
        badges.append('<span class="badge">Link</span>')
    return "".join(badges)


def _render_page_dialog() -> str:
    return (
        '<div class="page-dialog" id="page-dialog" role="dialog" aria-modal="true" '
        'aria-labelledby="page-dialog-title" hidden>'
        '<div class="page-panel">'
        '<div class="page-header">'
        '<h2 id="page-dialog-title">Page</h2>'
        '<div class="page-actions">'
        '<button id="add-text-box" type="button" aria-pressed="false">Add text box</button>'
        '<button class="page-close" type="button" aria-label="Close page">Close</button>'
        "</div>"
        "</div>"
        '<div class="page-stage">'
        '<div class="page-canvas" id="page-canvas">'
        '<img id="page-canvas-image" alt="" draggable="false">'
        '<div class="textbox-layer" id="textbox-layer"></div>'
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
:root { color-scheme: light; font-family: Inter, ui-sans-serif, system-ui, sans-serif; }
* { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; color: #1f2933; background: #f6f7f8; font-size: 14px; }
.drawer { position: fixed; top: 0; bottom: 0; z-index: 70; width: min(300px, 86vw); background: #ffffff; padding: 12px 14px 16px; display: flex; flex-direction: column; gap: 14px; overflow: auto; transition: transform .18s ease, visibility 0s linear .18s; }
.drawer-left { left: 0; border-right: 1px solid #d6d9dd; box-shadow: 6px 0 18px rgba(31, 41, 51, .12); transform: translateX(-105%); visibility: hidden; }
.drawer-right { right: 0; border-left: 1px solid #d6d9dd; box-shadow: -6px 0 18px rgba(31, 41, 51, .12); transform: translateX(105%); visibility: hidden; }
.drawer.open { transform: translateX(0); visibility: visible; transition: transform .18s ease, visibility 0s; }
.drawer-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.drawer-head h2 { margin-bottom: 0; }
.drawer-close { min-height: 30px; padding: 0 9px; font-size: 12px; }
.drawer-toggle { white-space: nowrap; }
h1, h2 { margin: 0; font-weight: 650; letter-spacing: 0; }
h1 { font-size: 20px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
h2 { font-size: 12px; text-transform: uppercase; color: #69717c; margin-bottom: 10px; }
.notebook-list { display: flex; flex-direction: column; gap: 8px; }
.heading-nav { display: flex; flex-direction: column; gap: 2px; margin: 12px 0 14px; padding-bottom: 10px; border-bottom: 1px solid #e3e6ea; }
.heading-link { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; width: 100%; min-height: 30px; padding: 5px 8px; border: 0; border-radius: 6px; background: none; text-align: left; cursor: pointer; }
.heading-link:hover, .heading-link:focus-visible { background: #eef1f4; }
.heading-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.heading-page { color: #69717c; font-size: 12px; white-space: nowrap; }
.heading-empty { margin: 0; color: #69717c; font-size: 14px; }
.page-dialog { position: fixed; inset: 0; z-index: 80; background: rgba(31, 41, 51, .55); display: flex; align-items: center; justify-content: center; padding: 24px; }
.page-dialog[hidden] { display: none; }
.page-panel { background: #ffffff; border-radius: 10px; box-shadow: 0 12px 40px rgba(15, 23, 42, .28); display: flex; flex-direction: column; max-height: 94vh; max-width: 94vw; overflow: hidden; }
.page-header { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 12px 16px; border-bottom: 1px solid #d6d9dd; }
.page-header h2 { margin: 0; font-size: 12px; text-transform: uppercase; color: #69717c; }
.page-actions { display: flex; align-items: center; gap: 8px; }
.page-stage { overflow: auto; padding: 16px; background: #e9edf1; }
.page-canvas { position: relative; margin: 0 auto; width: fit-content; line-height: 0; }
.page-canvas.placing { cursor: crosshair; outline: 2px dashed #2f6feb; outline-offset: 4px; }
.page-canvas img { display: block; width: 100%; height: auto; user-select: none; }
.textbox-layer { position: absolute; inset: 0; line-height: 1.25; }
.textbox-wrap { position: absolute; line-height: 1.25; }
.textbox { min-height: 1.2em; padding: 2px 4px; border-radius: 3px; outline: 1px dashed #9db7cf; outline-offset: 2px; background: rgba(255, 255, 255, .82); color: #111827; white-space: pre-wrap; overflow-wrap: anywhere; cursor: text; }
.textbox:focus { outline: 2px solid #2f6feb; background: #ffffff; }
.textbox-remove { position: absolute; top: -12px; right: -12px; display: none; width: 24px; height: 24px; min-height: 0; padding: 0; border-radius: 50%; font-size: 12px; line-height: 1; }
.textbox-grip { position: absolute; top: -12px; left: -14px; display: none; width: 24px; height: 24px; min-height: 0; padding: 0; border-radius: 50%; font-size: 12px; line-height: 1; cursor: grab; }
.textbox-grip:active { cursor: grabbing; }
.textbox-wrap:hover .textbox-remove, .textbox-wrap:focus-within .textbox-remove { display: block; }
.textbox-wrap:hover .textbox-grip, .textbox-wrap:focus-within .textbox-grip { display: block; }
.page-tile.heading-target { animation: heading-target 1.6s ease-out; }
@keyframes heading-target { 0% { box-shadow: 0 0 0 3px #2f6feb; } 100% { box-shadow: 0 0 0 3px rgba(47, 111, 235, 0); } }
.notebook { color: #26313d; text-decoration: none; padding: 7px 8px; border-radius: 6px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.notebook.active { background: #e8edf2; }
.notebook.drop-hover { outline: 2px solid #6b8fab; outline-offset: 2px; background: #eef5f8; }
label { display: flex; align-items: center; gap: 8px; font-size: 14px; }
.workspace { min-width: 0; display: flex; flex-direction: column; }
.toolbar { height: 64px; border-bottom: 1px solid #d6d9dd; background: #ffffff; display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 0 18px; }
.toolbar-title { display: flex; align-items: center; gap: 10px; min-width: 0; }
.toolbar-actions { display: flex; align-items: center; gap: 10px; }
button { border: 1px solid #b8c0c9; background: #ffffff; color: #1f2933; min-height: 34px; padding: 0 11px; border-radius: 6px; font: inherit; }
button:disabled { color: #8b949e; background: #f0f2f4; }
.zoom { min-width: 190px; }
.zoom input { min-height: 24px; }
.status { min-height: 28px; padding: 6px 18px 0; font-size: 14px; color: #43505c; }
.status.error { color: #9f2d20; }
.status.success { color: #266947; }
.page-grid { --tile-width: 220px; padding: 18px; display: grid; grid-template-columns: repeat(auto-fill, minmax(var(--tile-width), 1fr)); gap: 14px; align-items: start; overflow: auto; }
.page-tile { position: relative; background: #ffffff; border: 1px solid #d6d9dd; border-radius: 8px; min-width: 0; overflow: visible; cursor: grab; }
.page-tile:active { cursor: grabbing; }
.page-tile.dragging { opacity: .55; border-color: #6b8fab; }
.page-meta { height: 34px; padding: 0 9px; display: flex; align-items: center; gap: 6px; border-bottom: 1px solid #e2e5e8; font-size: 14px; white-space: nowrap; background: #ffffff; border-radius: 8px 8px 0 0; touch-action: none; }
.page-menu-button { margin-left: auto; min-width: 28px; min-height: 28px; padding: 0; display: inline-flex; align-items: center; justify-content: center; font-size: 14px; line-height: 1; color: #43505c; cursor: pointer; }
.page-menu { position: absolute; top: 34px; right: 8px; z-index: 20; min-width: 180px; padding: 4px; display: flex; flex-direction: column; border: 1px solid #b8c0c9; border-radius: 8px; background: #ffffff; box-shadow: 0 10px 26px rgba(31, 41, 51, .18); }
.page-menu[hidden] { display: none; }
.page-menu button { border: 0; border-radius: 6px; min-height: 34px; padding: 6px 10px; text-align: left; background: transparent; }
.page-menu button:hover, .page-menu button:focus-visible { background: #eef1f4; }
.badge { border: 1px solid #bac4cc; border-radius: 999px; padding: 2px 6px; font-size: 12px; color: #43505c; }
.move-dialog { position: fixed; inset: 0; z-index: 60; display: flex; align-items: center; justify-content: center; padding: 24px; background: rgba(31, 41, 51, .28); }
.move-dialog[hidden] { display: none; }
.move-panel { width: min(420px, 100%); max-height: min(620px, calc(100vh - 48px)); display: flex; flex-direction: column; border: 1px solid #b8c0c9; border-radius: 8px; background: #ffffff; box-shadow: 0 18px 40px rgba(31, 41, 51, .22); overflow: hidden; }
.move-header { min-height: 48px; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 0 12px 0 14px; border-bottom: 1px solid #e2e5e8; }
.move-header h2 { margin: 0; text-transform: none; color: #1f2933; font-size: 20px; }
.move-close { min-height: 30px; padding: 0 9px; }
.move-search { margin: 12px 12px 8px; min-height: 36px; border: 1px solid #b8c0c9; border-radius: 6px; padding: 0 10px; font: inherit; }
.move-list-heading { padding: 0 16px 7px; color: #69717c; font-size: 12px; text-transform: uppercase; }
.move-target-list { overflow: auto; padding: 0 8px 8px; }
.move-target-list button { width: 100%; display: flex; flex-direction: column; align-items: flex-start; justify-content: center; text-align: left; border: 0; border-radius: 4px; min-height: 48px; padding: 6px 8px; background: transparent; }
.move-target-list button:hover { background: #eef5f8; }
.move-target-name { color: #1f2933; font-size: 14px; }
.move-target-meta { color: #69717c; font-size: 12px; }
.move-empty { padding: 12px 8px; color: #69717c; font-size: 14px; }
.page-tile img { display: block; width: 100%; aspect-ratio: 1404 / 1872; object-fit: contain; background: #f9fafb; border-radius: 0 0 8px 8px; }
@media (max-width: 760px) {
  .toolbar { height: auto; min-height: 64px; align-items: flex-start; flex-direction: column; padding: 12px; }
  .toolbar-actions { flex-wrap: wrap; }
}
@media (pointer: coarse) {
  button, .drawer-close, .heading-link, .notebook { min-height: 44px; }
  .notebook { display: flex; align-items: center; }
  .page-menu-button, .textbox-grip, .textbox-remove { min-width: 44px; min-height: 44px; }
  .page-meta { height: auto; min-height: 44px; }
  .page-menu { top: 44px; }
  .zoom input { min-height: 44px; }
}
"""


_JS = """
const grid = document.querySelector('.page-grid');
const zoom = document.querySelector('.zoom input');
const refreshNote = document.querySelector('#refresh-note');
const undoOrder = document.querySelector('#undo-order');
const applyOrder = document.querySelector('#apply-order');
const statusEl = document.querySelector('#organizer-status');
let originalOrder = currentOrder();
let draggedTile = null;
let pointerDragging = false;
let pointerTap = null;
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

zoom?.addEventListener('input', () => {
  grid?.style.setProperty('--tile-width', `${zoom.value}px`);
});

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

function updateOrderButtons() {
  const dirty = isDirty();
  if (undoOrder) undoOrder.disabled = !dirty;
  if (applyOrder) applyOrder.disabled = !dirty || movingPage;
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
}

function startDrag(tile) {
  draggedTile = tile;
  dragStartedDirty = isDirty();
  tile.classList.add('dragging');
  buildInsertionSlots();
}

function clearDrag() {
  draggedTile?.classList.remove('dragging');
  draggedTile = null;
  dragStartedDirty = false;
  dragSlots = [];
  updatePointerDropTarget(null);
  setDrawer(notebooksDrawer, false);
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

grid?.addEventListener('pointerdown', (event) => {
  if (event.button !== 0 || event.target.closest('.page-menu-button, .page-menu, .move-dialog')) return;
  const tile = event.target.closest('.page-tile');
  if (!tile) return;
  event.preventDefault();
  startDrag(tile);
  pointerDragging = true;
  pointerTap = { x: event.clientX, y: event.clientY, tile };
  event.target.setPointerCapture?.(event.pointerId);
});

grid?.addEventListener('pointermove', (event) => {
  if (!pointerDragging) return;
  event.preventDefault();
  if (pointerTap && Math.hypot(event.clientX - pointerTap.x, event.clientY - pointerTap.y) > 6) pointerTap = null;
  maybeOpenNotebooksDrawer(event.clientX);
  const target = notebookDropTargetFromPointer(event.clientX, event.clientY);
  updatePointerDropTarget(target);
  if (target) return;
  moveDraggedTile(event.clientX, event.clientY);
});

async function endPointerDrag(event) {
  if (!pointerDragging) return;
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

grid?.addEventListener('pointerup', endPointerDrag);
grid?.addEventListener('pointercancel', endPointerDrag);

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
const PAGE_MIN_SCALE = 0.45;
const PAGE_MAX_SCALE = 0.75;
const PAGE_STAGE_PADDING = 32;
const PAGE_NARROW_WIDTH = 700;
let activePage = null;
let activeTextBoxes = [];
let placingTextBox = false;
let pageOpener = null;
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
  const scale = Math.min(PAGE_MAX_SCALE, Math.max(fit, floor));
  return Math.round(activePage.width * scale);
}

function fitPageToStage() {
  if (!pageCanvas || !activePage) return;
  const fitWidth = pageFitWidth();
  if (fitWidth) pageCanvas.style.width = fitWidth + 'px';
  scaleTextBoxes();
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
  const meta = pageTileFor(pageId)?.querySelector('.page-meta');
  const menuButton = meta?.querySelector('.page-menu-button');
  if (!meta || !menuButton) return;
  const hasBoxes = activeTextBoxes.some((box) => box.page_id === pageId && String(box.text || '').trim());
  const badge = meta.querySelector('[data-badge="text"]');
  if (hasBoxes && !badge) {
    const next = document.createElement('span');
    next.className = 'badge';
    next.dataset.badge = 'text';
    next.textContent = 'Text';
    meta.insertBefore(next, menuButton);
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
  box.saved = true;
  updateTileTextBadge(box.page_id);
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
}

async function openPageView(tile) {
  if (!pageDialog || !pageCanvas || !pageCanvasImage || !textboxLayer || !grid) return;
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
  pageOpener = visibleOpener(tile);
  pageDialog.hidden = false;
  fitPageToStage();
  addTextBoxButton?.focus();
  try {
    const response = await fetch('/api/notebooks/' + encodeURIComponent(notebookName) + '/textboxes');
    if (!response.ok) return;
    const all = await response.json();
    activeTextBoxes = all.filter((box) => box.page_id === pageId).map((box) => Object.assign({ saved: true }, box));
    activeTextBoxes.forEach(drawTextBox);
  } catch (error) {
    setStatus('Could not load the text boxes', 'error');
  }
}

function closePageView() {
  if (!pageDialog || pageDialog.hidden) return;
  activeTextBoxes.forEach((box) => {
    if (textBoxSaveTimers.has(box.id)) saveTextBox(box);
  });
  pageDialog.hidden = true;
  activePage = null;
  activeTextBoxes = [];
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
window.addEventListener('resize', fitPageToStage);
"""
