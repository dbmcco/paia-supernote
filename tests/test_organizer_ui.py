from __future__ import annotations

import pytest


def _ui_module():
    try:
        from paia_supernote import organizer_ui
    except ImportError as exc:
        pytest.fail(f"expected organizer_ui module to exist: {exc}")
    return organizer_ui


def _snapshot_payload() -> dict:
    return {
        "notebook_name": "LFW",
        "revision": "rev-1",
        "page_order": ["page-a", "page-b"],
        "pages": {
            "page-a": {
                "page_id": "page-a",
                "page_index": 0,
                "starred": True,
                "image_width": 1404,
                "image_height": 1872,
                "heading_count": 1,
                "headings": [
                    {
                        "label": "THE WORK VS TOOLS FOR WORK",
                        "page_index": 0,
                        "level": "1",
                        "rect": "455,116,527,46",
                    }
                ],
                "keyword_count": 0,
                "outgoing_link_count": 0,
                "incoming_link_count": 1,
            },
            "page-b": {
                "page_id": "page-b",
                "page_index": 1,
                "starred": False,
                "image_width": 1404,
                "image_height": 1872,
                "heading_count": 0,
                "headings": [],
                "keyword_count": 2,
                "outgoing_link_count": 1,
                "incoming_link_count": 0,
            },
        },
    }


def test_render_index_includes_page_grid_and_density_steps() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick"}],
        snapshot=_snapshot_payload(),
    )

    assert '<main class="page-grid"' in html
    assert 'type="range"' not in html
    for step in ("s", "m", "l"):
        assert f'data-density="{step}"' in html
    assert 'aria-label="Tile size"' in html
    assert 'type="checkbox"' not in html
    assert html.count('class="page-tile"') == 2


def test_render_index_sidebar_links_select_notebooks_through_organizer_route() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick Note"}],
        snapshot=_snapshot_payload(),
    )

    assert 'href="/organizer?notebook=LFW"' in html
    assert 'href="/organizer?notebook=Quick%20Note"' in html
    assert 'data-drop-target="notebook"' in html
    assert 'data-notebook-name="LFW"' in html
    assert 'data-notebook-name="Quick Note"' in html
    assert 'href="/notebooks/' not in html


def test_render_index_marks_metadata_badges_per_page() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    assert 'data-page-id="page-a"' in html
    assert 'data-starred="true"' in html
    assert '>Star<' in html
    assert '>Heading<' in html
    assert '>Keyword<' in html
    assert '>Link<' in html
    assert 'src="/api/notebooks/LFW/pages/page-a/image?scale=0.25&amp;revision=rev-1"' in html
    assert 'loading="lazy"' in html
    assert 'decoding="async"' in html


def test_render_index_includes_drag_apply_controls_and_contract() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    assert 'id="undo-order"' in html
    assert 'id="apply-order"' in html
    assert 'id="organizer-status"' in html
    assert 'draggable="true"' in html
    assert html.count('draggable="true"') == 2
    assert html.count('class="drag-handle"') == 0
    assert html.count('class="page-menu-button"') == 2
    assert html.count('class="page-menu"') == 2
    assert "touch-action: none" in html
    assert "/reorder/preview" in html
    assert "/reorder/apply" in html
    assert "Applied. Refreshing..." in html
    assert "expected_revision" in html
    assert "page_order" in html
    assert "dragstart" in html
    assert "pointerdown" in html
    assert "pointermove" in html
    assert "setPointerCapture" in html
    assert "closest('.page-tile')" in html
    assert "drop" in html


def test_render_index_refresh_button_reloads_current_notebook() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick"}],
        snapshot=_snapshot_payload(),
    )

    assert 'id="refresh-note"' in html
    assert "function refreshNotebook" in html
    assert "refresh_note" in html
    assert "window.location.assign" in html
    assert "grid.dataset.notebook" in html


def test_render_index_includes_cross_note_move_drop_contract() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick"}],
        snapshot=_snapshot_payload(),
    )

    assert "movePageToNotebook" in html
    assert "/move" in html
    assert "Moving page to" in html
    assert "Moved page to" in html
    assert "Apply or undo the current reorder before moving pages to another note." in html
    assert "partial_move_target_uploaded_source_failed" in html
    assert "dragover" in html
    assert "dragenter" in html
    assert "dragleave" in html


def test_render_index_supports_pointer_drop_to_sidebar_notebook() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick"}],
        snapshot=_snapshot_payload(),
    )

    assert "function notebookDropTargetFromPointer" in html
    assert "function updatePointerDropTarget" in html
    assert "pointerDropTarget" in html
    assert "await movePageToNotebook(draggedTile, target.dataset.notebookName)" in html
    assert "target.classList.add('drop-hover')" in html
    assert "target.classList.remove('drop-hover')" in html


def test_render_index_includes_shared_searchable_move_picker_for_other_notes() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[
            {"name": "LFW", "update_time": 30},
            {"name": "Project Notes", "update_time": 10},
            {"name": "Quick", "update_time": 20},
        ],
        snapshot=_snapshot_payload(),
    )

    assert html.count('class="move-dialog"') == 1
    assert html.count('id="move-search"') == 1
    assert "Search notes" in html
    assert ">Recent notes<" in html
    assert html.count('class="move-target-list"') == 1
    assert html.count('class="move-page"') == 2
    assert html.count('>Move to another note<') == 2
    assert html.count('<button type="button" data-move-target="notebook"') == 2
    assert 'data-move-notebook="Quick"' in html
    assert 'data-move-notebook="Project Notes"' in html
    assert 'data-move-notebook="LFW"' not in html
    assert '>Quick</span>' in html
    assert '>Project Notes</span>' in html
    assert 'class="move-target-name">Quick</span>' in html
    assert 'class="move-target-meta">Modified' in html
    assert html.index('data-move-notebook="Quick"') < html.index(
        'data-move-notebook="Project Notes"'
    )


def test_render_index_move_picker_uses_existing_cross_note_move_flow() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick"}],
        snapshot=_snapshot_payload(),
    )

    assert "closest('[data-move-target=\"notebook\"]')" in html
    assert "movePageToNotebook(activeMoveTile, target.dataset.moveNotebook)" in html
    assert "activeMoveTile = tile" in html
    assert "event.stopPropagation()" in html
    assert "openMoveDialog" in html
    assert "closeMoveDialog" in html
    assert "filterMoveTargets" in html


def test_render_index_cross_note_moves_block_preexisting_unapplied_reorder() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick"}],
        snapshot=_snapshot_payload(),
    )

    assert "if (isDirty() && (!draggedTile || draggedTile !== tile || dragStartedDirty))" in html
    assert "Apply or undo the current reorder before moving pages to another note." in html


def test_render_index_uses_deterministic_drag_slots_and_live_page_numbers() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    assert html.count('class="page-number"') == 2
    assert "function insertionIndexFromPointer" in html
    assert "function renumberTiles" in html
    assert "renumberTiles();" in html
    assert "clientX > rect.left + rect.width / 2" not in html


def test_render_index_allows_dragging_from_card_except_move_menu() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick"}],
        snapshot=_snapshot_payload(),
    )

    assert "event.target.closest('.page-tile')" in html
    assert "event.target.closest('.page-menu-button, .page-menu, .move-dialog')" in html
    assert "event.target.closest('.drag-handle')" not in html
    assert "cursor: grab" in html


def test_render_index_escapes_notebook_and_page_values() -> None:
    organizer_ui = _ui_module()
    snapshot = _snapshot_payload()
    snapshot["notebook_name"] = 'LFW"><script>'

    html = organizer_ui.render_index(
        notebooks=[{"name": 'LFW"><script>'}],
        snapshot=snapshot,
    )

    assert 'LFW"><script>' not in html
    assert "LFW&quot;&gt;&lt;script&gt;" in html


def test_render_index_puts_the_notebook_select_in_a_left_drawer() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}, {"name": "Quick Note"}],
        snapshot=_snapshot_payload(),
    )

    assert 'id="notebooks-drawer"' in html
    assert 'class="drawer drawer-left"' in html
    assert 'id="open-notebooks"' in html
    assert 'aria-controls="notebooks-drawer"' in html
    left = html.split('id="notebooks-drawer"')[1].split("</aside>")[0]
    assert 'data-notebook-name="LFW"' in left
    assert 'data-notebook-name="Quick Note"' in left
    assert 'data-filter="headings"' not in left


def test_render_index_puts_the_headings_in_a_right_drawer() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    assert 'id="headings-drawer"' in html
    assert 'class="drawer drawer-right"' in html
    assert 'id="open-headings"' in html
    assert 'aria-controls="headings-drawer"' in html
    assert 'id="open-headers"' not in html
    assert '>Headers<' not in html
    right = html.split('id="headings-drawer"')[1].split("</aside>")[0]
    assert ">Headings<" in right
    assert 'data-filter' not in right
    assert 'class="notebook-list"' not in right


def test_render_index_drawers_open_and_close_from_the_toolbar() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    assert "function setDrawer" in html
    assert "function toggleDrawer" in html
    assert "notebooksDrawer" in html
    assert "headingsDrawer" in html
    assert "drawerOpeners" in html
    assert "drawer.querySelector('.drawer-close')" in html
    assert "classList.toggle('open'" in html
    assert "aria-expanded" in html
    assert "Escape" in html


def test_render_index_lists_headings_in_the_headers_drawer_to_navigate_by() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    right = html.split('id="headings-drawer"')[1].split("</aside>")[0]
    assert 'class="heading-nav"' in right
    assert 'data-jump-page="page-a"' in right
    assert "THE WORK VS TOOLS FOR WORK" in right
    assert "Page 1" in right
    assert 'data-jump-page="page-b"' not in right


def test_render_index_heading_link_scrolls_to_its_page_tile() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    assert "[data-jump-page]" in html
    assert "scrollIntoView" in html
    assert "heading-target" in html


def test_render_index_heading_nav_says_so_when_a_notebook_has_none() -> None:
    organizer_ui = _ui_module()
    snapshot = _snapshot_payload()
    snapshot["pages"]["page-a"]["headings"] = []
    snapshot["pages"]["page-a"]["heading_count"] = 0

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=snapshot)

    right = html.split('id="headings-drawer"')[1].split("</aside>")[0]
    assert "No headings in this notebook." in right



def test_render_index_gives_each_page_a_menu_and_a_page_view_dialog() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    assert 'class="page-menu-button"' in html
    assert html.count('class="open-page"') == 2
    assert 'role="menu"' in html
    assert 'id="page-dialog"' in html
    assert 'id="add-text-box"' in html
    assert 'id="textbox-layer"' in html
    assert 'id="page-canvas-image"' in html
    assert 'data-page-width="1404"' in html
    assert "function openPageView" in html
    assert "function saveTextBox" in html
    assert "/textboxes" in html


def test_render_index_text_boxes_have_a_drag_grip_to_move_them() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW"}],
        snapshot=_snapshot_payload(),
    )

    assert "textbox-grip" in html
    assert "startTextBoxDrag" in html
    assert "pointerdown" in html
    assert "Move text box" in html


def test_render_index_marks_a_page_that_carries_text_boxes() -> None:
    organizer_ui = _ui_module()
    snapshot = _snapshot_payload()
    snapshot["pages"]["page-a"]["textbox_count"] = 2

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=snapshot)

    tiles = html.split('<article class="page-tile"')
    first = tiles[1].split("</article>")[0]
    second = tiles[2].split("</article>")[0]
    assert 'data-badge="text"' in first
    assert ">Text<" in first
    assert 'data-badge="text"' not in second
    assert "function updateTileTextBadge" in html


def test_render_index_page_view_fits_the_stage_not_the_viewport_width() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert "function pageFitWidth" in html
    assert "function fitPageToStage" in html
    assert "const PAGE_MIN_SCALE = 0.45;" in html
    assert "window.innerWidth * 0.72" not in html
    assert "window.addEventListener('resize', fitPageToStage);" in html


def test_render_index_focus_moves_into_what_opens_and_comes_back() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert "function openSurface" in html
    assert "function keepFocusIn" in html
    assert "addTextBoxButton?.focus()" in html
    assert "if (pageOpener && pageOpener.isConnected) pageOpener.focus();" in html
    assert "if (wasOpen && focusLost && moveOpener && moveOpener.isConnected) moveOpener.focus();" in html


def test_render_index_tapping_a_tile_opens_its_page() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert "pointerTap" in html
    assert "if (tapped) await openPageView(tapped);" in html


def test_render_index_touch_drags_after_a_long_press_and_the_mouse_at_once() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert 'class="page-grip" title="Drag to reorder"' in html
    assert "event.pointerType === 'touch'" in html
    assert "function beginTouchDrag" in html
    assert "TOUCH_HOLD_MS" in html
    assert "tile.classList.add('lifted')" in html
    assert "window.addEventListener('pointermove'" in html
    assert "window.addEventListener('pointerup', endPointerDrag)" in html
    assert "function autoScrollTick" in html
    assert "if (touchDragging) event.preventDefault();" in html


def test_render_index_tile_menu_opens_the_page_and_the_move_picker() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert "function togglePageMenu" in html
    assert "event.target.closest('.open-page')" in html
    assert "event.target.closest('.move-page')" in html
    assert "aria-haspopup=\"true\"" in html


def test_render_index_touch_targets_reach_forty_four_px() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert "@media (pointer: coarse)" in html
    assert "min-width: 44px; min-height: 44px;" in html
    assert "font-size: 11px" not in html
    assert "font-size: 13px" not in html


def test_render_index_arms_the_add_text_box_button_visibly() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert 'id="add-text-box" type="button" aria-pressed="false"' in html
    assert "addTextBoxButton?.setAttribute('aria-pressed', 'true')" in html
    assert "Click the page where the text box goes." in html


def test_render_index_has_tokens_and_a_dark_scheme() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert "@media (prefers-color-scheme: dark)" in html
    assert "--accent:" in html
    assert "color-scheme: light dark" in html
    assert ":focus-visible" in html
    assert "text-transform: uppercase" not in html


def test_render_index_shows_the_reorder_bar_only_when_dirty() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert 'id="order-bar"' in html
    assert 'id="order-bar-text"' in html
    assert 'id="undo-order"' in html
    assert 'id="apply-order"' in html
    assert "orderBar.hidden = !dirty" in html
    assert "Reorder —" in html
    toolbar = html.split('<div class="toolbar-actions">')[1].split("</header>")[0]
    assert 'id="undo-order"' not in toolbar
    assert 'id="apply-order"' not in toolbar


def test_render_index_flattens_the_tile_with_the_meta_under_the_page() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    tile = html.split('<article class="page-tile"')[1].split("</article>")[0]
    assert tile.index('class="page-frame"') < tile.index('class="page-meta"')
    assert 'class="page-badges"' in tile
    assert "page-menu-button" in tile


def test_render_index_density_is_remembered_and_images_fade_in() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert "ACM" not in html
    assert "organizer.density" in html
    assert "localStorage" in html
    assert "applyDensity" in html
    assert "img.classList.add('loaded')" in html
    assert ".page-frame img.loaded" in html


def test_render_index_hides_the_artifact_notes_and_filters_the_list() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(
        notebooks=[{"name": "LFW", "update_time": 30}, {"name": "Quick Note"}],
        snapshot=_snapshot_payload(),
    )

    assert 'id="notebook-filter"' in html
    assert "function filterNotebooks" in html
    assert 'class="notebook-name"' in html
    assert 'title="Quick Note"' in html
    assert 'class="notebook-empty"' in html
    assert "[hidden] { display: none !important; }" in html


def test_render_index_streams_a_skeleton_before_the_tiles() -> None:
    organizer_ui = _ui_module()

    snapshot = _snapshot_payload()
    head = organizer_ui.render_head(
        notebooks=[{"name": "LFW"}],
        notebook_name="LFW",
        heading_html=organizer_ui._render_heading_nav(snapshot),
    )
    tiles = organizer_ui.render_tiles(
        notebook_name="LFW", snapshot=snapshot, notebooks=[{"name": "LFW"}]
    )
    tail = organizer_ui.render_tail(
        notebooks=[{"name": "LFW"}], notebook_name="LFW", revision="rev-1", snapshot=snapshot
    )
    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=snapshot)

    assert html == head + tiles + tail
    assert head.count('class="page-skeleton"') == 8
    assert '<article class="page-tile"' not in head
    assert html.count("page-skeleton") >= 9
    assert "headingNav.innerHTML" in tail
    assert 'dataset.revision = "rev-1"' in tail
    assert "classList.add('loaded')" in tail


def test_render_index_page_view_pages_and_zooms() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    for control in ("page-prev", "page-next", "page-zoom-in", "page-zoom-out"):
        assert f'id="{control}"' in html
    assert "function stepPage" in html
    assert "function stepPageZoom" in html
    assert "ArrowLeft" in html
    assert "pageZoom = Math.max(0.5" in html


def test_render_index_saves_show_a_toast_and_drag_shows_a_line() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert 'id="toast"' in html
    assert "function showToast" in html
    assert "Text box saved" in html
    assert "Text box deleted" in html
    assert "function showDropLine" in html
    assert "drop-line" in html


def test_render_index_page_view_shows_the_pages_text() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert 'id="page-text"' in html
    assert 'id="page-text-body"' in html
    assert "function loadPageText" in html
    assert "'/text'" in html
    assert "Not read yet." in html
    assert "Read by " in html


def test_render_index_page_view_flips_between_the_page_and_its_text() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert 'id="page-text-toggle"' in html
    assert "let pageTextMode = false;" in html
    assert "function applyPageTextMode" in html
    assert "pageCanvas.hidden = pageTextMode" in html
    assert "pageText.hidden = !pageTextMode" in html
    assert "addTextBoxButton.hidden = pageTextMode" in html
    assert "pageTextToggle?.addEventListener('click'" in html


def test_render_index_page_view_fits_a_phone_and_a_tablet() -> None:
    organizer_ui = _ui_module()

    html = organizer_ui.render_index(notebooks=[{"name": "LFW"}], snapshot=_snapshot_payload())

    assert "@media (max-width: 560px)" in html
    assert ".page-dialog { padding: 0; }" in html
    assert "height: 100dvh" in html
    assert "env(safe-area-inset-top)" in html
    assert "env(safe-area-inset-bottom)" in html
    assert ".page-actions { order: 3; width: 100%; flex-wrap: wrap; }" in html
    assert ".page-actions button { min-width: 44px; min-height: 44px; }" in html
    # Close sits beside the title, not inside the action row that wraps
    assert "Add text box</button></div><button class=\"page-close\"" in html
