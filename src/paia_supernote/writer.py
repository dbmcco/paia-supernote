"""
ABOUTME: Supernote page writer module
Author: Braydon McCormick <braydon@braydondm.com>
Purpose: Renders content to PIL bitmaps, sets as MAINLAYER on pages,
         and appends pages to Supernote notebooks via supernotelib
"""

import io
import secrets
import string
from datetime import datetime
from typing import Optional

import supernotelib
from PIL import Image, ImageDraw, ImageFont

from . import page_print, ratta_rle


class SupernoteWriter:
    """Renders text content to page bitmaps for Supernote notebooks."""

    # Agent font mapping from design spec
    AGENT_FONTS = {
        "Sam": "Bradley Hand",
        "Caroline": "Noteworthy",
        "Ingrid": "Chalkduster",
    }

    # Device specs for Supernote A5X
    DEVICE_WIDTH = 1404
    DEVICE_HEIGHT = 1872
    DEVICE_DPI = 226
    PAGE_STYLE = "style_white"

    MANTA_WIDTH = 1920
    MANTA_HEIGHT = 2560
    MANTA_PAGE_STYLE = "style_white_a5x2"

    # Font size constants (calibrated from device feedback 2026-04-14: 36 was too small)
    BODY_FONT_SIZE = 52
    DATE_FONT_SIZE = 36
    SIGNATURE_FONT_SIZE = 48

    MARGIN = 80
    LINE_SPACING = 16

    # Fonts already on the Mac that carry the marks the body font lacks (★ ✗ ✓ …).
    # The first one present wins for every glyph the body font has no glyph for;
    # nothing is downloaded, and a line without such a glyph renders as it always did.
    GLYPH_FALLBACK_FONTS = (
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "/System/Library/Fonts/Apple Symbols.ttf",
    )
    # Unassigned codepoints: every font answers them with the same .notdef glyph.
    _NOTDEF_PROBES = ("\u0378", "\u0379")

    def __init__(
        self,
        *,
        device_width: int | None = None,
        device_height: int | None = None,
        page_style: str | None = None,
    ) -> None:
        self.device_width = device_width or self.DEVICE_WIDTH
        self.device_height = device_height or self.DEVICE_HEIGHT
        self.page_style = page_style or self.PAGE_STYLE
        self._glyph_cache: dict[tuple[int, str], tuple[object, bool]] = {}
        self._fallback_fonts: dict[tuple[str, int], object] = {}

    def for_notebook(self, notebook) -> "SupernoteWriter":
        """Return a writer configured for the target notebook canvas."""
        width = notebook.get_width()
        height = notebook.get_height()
        page_style = (
            self.MANTA_PAGE_STYLE
            if (width, height) == (self.MANTA_WIDTH, self.MANTA_HEIGHT)
            else self.PAGE_STYLE
        )
        return type(self)(
            device_width=width,
            device_height=height,
            page_style=page_style,
        )

    def paginate_content(self, agent: str, content: str) -> list[str]:
        """Split body content into page-sized chunks without dropping text."""
        return [page["text"] for page in self.layout_content(agent, content)]

    def layout_content(self, agent: str, content: str) -> list[dict]:
        """Paginate, and say where every physical line lands on its page.

        Each page is ``{"text": chunk, "lines": [{"line": <0-based physical line>,
        "text": <that line>, "top": y, "bottom": y}]}``, the band the renderer
        draws that line's wrapped display lines in, measured exactly as
        ``render_page`` measures them. His pen is read against these bands.
        """
        draw = ImageDraw.Draw(
            Image.new("L", (self.device_width, self.device_height), color=255)
        )
        body_font = self._load_font(agent, size=self.BODY_FONT_SIZE)
        limit = self._body_bottom_limit()
        capacity = limit - self._body_start_y()
        max_width = self.device_width - 2 * self.MARGIN
        pages: list[dict] = []
        current: list[str] = []
        lines: list[dict] = []
        y = self._body_start_y()

        def flush() -> None:
            nonlocal current, lines, y
            if current:
                pages.append({"text": "\n".join(current), "lines": lines})
                current, lines = [], []
            y = self._body_start_y()

        def place(index: int, text: str, wrapped: str, line_height: int) -> None:
            nonlocal y
            current.append(wrapped)
            if lines and lines[-1]["line"] == index:
                lines[-1]["bottom"] = y + line_height
            else:
                lines.append(
                    {"line": index, "text": text, "top": y, "bottom": y + line_height}
                )
            y += line_height

        for unit in self._indexed_units(content):
            laid = [
                (index, text, wrapped, self._body_line_height(draw, wrapped, body_font))
                for index, text in unit
                for wrapped in self._wrap_text(draw, text, body_font, max_width)
            ]
            height = sum(h for _, _, _, h in laid)
            if current and y + height > limit:
                flush()
            if height > capacity:
                # Taller than a whole page on its own: the one unit that may split.
                for index, text, wrapped, line_height in laid:
                    if current and y + line_height > limit:
                        flush()
                    place(index, text, wrapped, line_height)
                continue
            for index, text, wrapped, line_height in laid:
                place(index, text, wrapped, line_height)

        flush()
        return pages or [{"text": "", "lines": []}]

    @staticmethod
    def _units(content: str) -> list[list[str]]:
        """Group body lines into units that stay on one page.

        A unit starts at the first line, at the first line after a blank one, or at a
        line indented no deeper than the line above it; a deeper-indented line joins
        the unit above (the daily's ``rec:`` line under its numbered item). Blank lines
        close the unit above them. On the Monday page that makes each numbered item,
        each ``Landed:`` bullet and the legend a unit, and keeps the ``Landed:`` heading
        with its first bullet.
        """
        return [[text for _, text in unit] for unit in SupernoteWriter._indexed_units(content)]

    @staticmethod
    def _indexed_units(content: str) -> list[list[tuple[int, str]]]:
        """``_units`` with each line's 0-based index in the content."""
        units: list[list[tuple[int, str]]] = []
        prev_indent = 0
        for index, line in enumerate(content.split("\n")):
            if not line.strip():
                if not units:
                    units.append([])
                units[-1].append((index, line))
                continue
            indent = len(line) - len(line.lstrip())
            after_blank = bool(units) and not units[-1][-1][1].strip()
            if not units or after_blank or indent <= prev_indent:
                units.append([(index, line)])
            else:
                units[-1].append((index, line))
            prev_indent = indent
        return units or [[(0, "")]]

    def render_page(self, agent: str, content: str, content_type: str = "text") -> bytes:
        """
        Render content to RATTA_RLE encoded bytes in the agent's font.

        Returns RATTA_RLE bytes suitable for use as a MAINLAYER bitmap. Layout:
        - Date top-right in small system font (~28px)
        - Body text in agent's assigned font
        - Agent signature bottom-left (~36px)
        """
        img = Image.new("L", (self.device_width, self.device_height), color=255)
        draw = ImageDraw.Draw(img)

        body_font = self._load_font(agent, size=self.BODY_FONT_SIZE)
        small_font = self._load_font(None, size=self.DATE_FONT_SIZE)

        # Date top-right
        date_str = datetime.now().strftime("%Y-%m-%d")
        date_bbox = draw.textbbox((0, 0), date_str, font=small_font)
        date_w = date_bbox[2] - date_bbox[0]
        draw.text(
            (self.device_width - self.MARGIN - date_w, self.MARGIN),
            date_str,
            fill=0,
            font=small_font,
        )

        # Body text with word wrapping
        y = self._body_start_y()
        for line in self._iter_wrapped_body_lines(draw, content, body_font):
            line_height = self._body_line_height(draw, line, body_font)
            if y + line_height > self._body_bottom_limit():
                break
            self._draw_text(draw, (self.MARGIN, y), line, body_font)
            y += line_height

        # Agent signature bottom-left
        sig_font = self._load_font(None, size=self.SIGNATURE_FONT_SIZE)
        sig = f"— {agent}"
        draw.text(
            (self.MARGIN, self.device_height - self.MARGIN - 30),
            sig,
            fill=0,
            font=sig_font,
        )

        # Convert PIL image to RATTA_RLE encoded bytes
        return ratta_rle.encode(img)

    def build_page(
        self,
        rle_content: bytes,
        *,
        title: str = page_print.BACKGROUND_TITLE,
        page_number: int | None = None,
    ) -> supernotelib.Page:
        """Create a supernotelib Page with rle_content printed as its background.

        The page takes the device's PDF-backed form (see ``page_print``): the text is
        the background image, the main layer is blank for his pen. The returned Page
        has the metadata structure for appending via reconstruct().
        """
        page_id = self._generate_page_id()

        # MAINLAYER: empty for his pen (the device re-renders it from his strokes)
        mainlayer_info = {
            "LAYERTYPE": "NOTE",
            "LAYERPROTOCOL": "RATTA_RLE",
            "LAYERNAME": "MAINLAYER",
            "LAYERPATH": "0",
            "LAYERBITMAP": "0",  # placeholder — packer sets real address
            "LAYERVECTORGRAPH": "0",
            "LAYERRECOGN": "0",
        }

        # BGLAYER: our page, as the device keeps a PDF page (page_print fills it)
        bglayer_info = {
            "LAYERTYPE": "NOTE",
            "LAYERPROTOCOL": "RATTA_RLE",
            "LAYERNAME": "BGLAYER",
            "LAYERPATH": "0",
            "LAYERBITMAP": "0",  # placeholder — packer points at the STYLE block
            "LAYERVECTORGRAPH": "0",
            "LAYERRECOGN": "0",
        }

        # Layers 1-3 are unused (empty dicts → name=None, skipped by packer)
        layers = [mainlayer_info, {}, {}, {}, bglayer_info]

        # Layer info JSON (uses # instead of : per Supernote format)
        layer_info = (
            '[{"layerId"#3,"name"#"Layer 3","isBackgroundLayer"#false,'
            '"isAllowAdd"#false,"isCurrentLayer"#false,"isVisible"#true,'
            '"isDeleted"#true,"isAllowUp"#false,"isAllowDown"#false},'
            '{"layerId"#2,"name"#"Layer 2","isBackgroundLayer"#false,'
            '"isAllowAdd"#false,"isCurrentLayer"#false,"isVisible"#true,'
            '"isDeleted"#true,"isAllowUp"#false,"isAllowDown"#false},'
            '{"layerId"#1,"name"#"Layer 1","isBackgroundLayer"#false,'
            '"isAllowAdd"#false,"isCurrentLayer"#false,"isVisible"#true,'
            '"isDeleted"#true,"isAllowUp"#false,"isAllowDown"#false},'
            '{"layerId"#0,"name"#"Main Layer","isBackgroundLayer"#false,'
            '"isAllowAdd"#false,"isCurrentLayer"#true,"isVisible"#true,'
            '"isDeleted"#false,"isAllowUp"#false,"isAllowDown"#false},'
            '{"layerId"#-1,"name"#"Background Layer","isBackgroundLayer"#true,'
            '"isAllowAdd"#true,"isCurrentLayer"#false,"isVisible"#true,'
            '"isDeleted"#false,"isAllowUp"#false,"isAllowDown"#false}]'
        )

        page_info = {
            "PAGESTYLE": self.page_style,
            "PAGESTYLEMD5": "0",
            "LAYERINFO": layer_info,
            "LAYERSEQ": "MAINLAYER,BGLAYER",
            "MAINLAYER": "0",
            "LAYER1": "0",
            "LAYER2": "0",
            "LAYER3": "0",
            "BGLAYER": "0",
            "TOTALPATH": "0",
            "THUMBNAILTYPE": "0",
            "RECOGNSTATUS": "0",
            "RECOGNTEXT": "0",
            "RECOGNFILE": "0",
            "PAGEID": page_id,
            "RECOGNTYPE": "0",
            "RECOGNFILESTATUS": "0",
            "RECOGNLANGUAGE": "none",
            "EXTERNALLINKINFO": "0",
            "IDTABLE": "0",
            "ORIENTATION": supernotelib.Page.ORIENTATION_VERTICAL,
            supernotelib.fileformat.KEY_LAYERS: layers,
        }

        page = supernotelib.Page(page_info)
        page_print.print_page(
            page,
            rle_content,
            width=self.device_width,
            height=self.device_height,
            title=title,
            page_number=page_number,
        )
        return page

    def append_to_notebook(
        self, notebook_bytes: bytes, agent: str, content: str
    ) -> bytes:
        """Render content and append as a new page to an existing notebook.

        Args:
            notebook_bytes: Raw bytes of an existing .note file
            agent: Agent name (Sam, Caroline, Ingrid)
            content: Text content to render

        Returns:
            Modified .note bytes with the new page appended at the back.
            Caller handles persistence (writing to disk / uploading).
        """
        rle_content = self.render_page(agent, content)
        notebook = supernotelib.load(io.BytesIO(notebook_bytes))
        page = self.build_page(rle_content, page_number=notebook.get_total_pages() + 1)

        notebook.pages.append(page)
        # Update metadata total-page count so reconstruct sees the new page
        notebook.metadata.pages.append(page.metadata)

        return supernotelib.reconstruct(notebook)

    # Tasks page layout constants
    TASKS_HEADER_SIZE = 64
    TASKS_BODY_SIZE = 40
    TASKS_ID_SIZE = 26
    TASKS_LINE_SPACING = 14

    LANE_LABELS = {
        "focus": "FOCUS",
        "inbox": "INBOX",
        "orbit": "ORBIT",
        "parking": "PARKING",
    }

    def render_tasks_page(self, lane: str, tasks: list) -> bytes:
        """Render a task lane page to RATTA_RLE bytes.

        Layout:
        - Lane name as bold header at top
        - Tasks as checkbox list: □ Title  [id]  or  ☑ Title  [id]
        - Overflow indicated by "+ N more tasks" at bottom
        """
        img = Image.new("L", (self.device_width, self.device_height), color=255)
        draw = ImageDraw.Draw(img)

        header_font = self._load_font(None, size=self.TASKS_HEADER_SIZE)
        body_font = self._load_font(None, size=self.TASKS_BODY_SIZE)
        id_font = self._load_font(None, size=self.TASKS_ID_SIZE)

        # Lane header
        label = self.LANE_LABELS.get(lane, lane.upper())
        draw.text((self.MARGIN, self.MARGIN), label, fill=0, font=header_font)

        # Divider line below header
        header_bbox = draw.textbbox((0, 0), label, font=header_font)
        header_h = header_bbox[3] - header_bbox[1]
        line_y = self.MARGIN + header_h + 16
        draw.line(
            [(self.MARGIN, line_y), (self.device_width - self.MARGIN, line_y)],
            fill=0,
            width=2,
        )

        y = line_y + 24
        max_text_width = self.device_width - 2 * self.MARGIN - 160
        bottom_limit = self.device_height - self.MARGIN - 60
        rendered = 0

        for task in tasks:
            if y >= bottom_limit:
                remaining = len(tasks) - rendered
                draw.text(
                    (self.MARGIN, y),
                    f"+ {remaining} more task{'s' if remaining != 1 else ''}",
                    fill=80,
                    font=id_font,
                )
                break

            done = task.get("status") in ("done", "completed", "closed")
            checkbox = "\u2611" if done else "\u25a1"  # ☑ or □
            title = task.get("title", task.get("name", "Untitled"))
            task_id = str(task.get("id", ""))

            # Truncate title if it's very long
            line = f"{checkbox} {title}"
            wrapped = self._wrap_text(draw, line, body_font, max_text_width)
            first_line = wrapped[0] if wrapped else line

            self._draw_text(draw, (self.MARGIN, y), first_line, body_font)

            # Task ID in small grey text to the right
            if task_id:
                id_text = f"[{task_id[:12]}]"
                id_bbox = draw.textbbox((0, 0), id_text, font=id_font)
                id_x = self.device_width - self.MARGIN - (id_bbox[2] - id_bbox[0])
                id_y = y + (self.TASKS_BODY_SIZE - self.TASKS_ID_SIZE) // 2
                draw.text((id_x, id_y), id_text, fill=120, font=id_font)

            body_bbox = self._text_bbox(draw, first_line or "A", body_font)
            y += (body_bbox[3] - body_bbox[1]) + self.TASKS_LINE_SPACING
            rendered += 1

        if not tasks:
            draw.text(
                (self.MARGIN, y),
                "— empty —",
                fill=160,
                font=body_font,
            )

        return ratta_rle.encode(img)

    @staticmethod
    def _generate_page_id() -> str:
        """Generate a unique page ID in the Supernote format: P<timestamp><random>."""
        ts = datetime.now().strftime("%Y%m%d%H%M%S%f")[:20]
        chars = string.ascii_letters + string.digits
        rand = "".join(secrets.choice(chars) for _ in range(12))
        return f"P{ts}{rand}"

    # System fonts tried (in order) when no agent font is requested.
    # These have good Unicode coverage including □/☑ glyphs.
    _FALLBACK_FONTS = (
        "Arial",
        "Helvetica",
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/SFNSDisplay.ttf",
        "/System/Library/Fonts/SF-Pro-Display-Regular.otf",
    )

    def _load_font(self, agent: Optional[str], size: int) -> ImageFont.FreeTypeFont:
        """Load font for agent, falling back to system font then PIL default."""
        font_name = self.AGENT_FONTS.get(agent, "") if agent else ""
        if font_name:
            # Try name variants (e.g. "Bradley Hand" -> "Bradley Hand Bold")
            for name in (font_name, f"{font_name} Bold"):
                try:
                    return ImageFont.truetype(name, size)
                except OSError:
                    pass
                for path in (
                    f"/Library/Fonts/{name}.ttf",
                    f"/Library/Fonts/{name}.ttc",
                    f"/System/Library/Fonts/{name}.ttf",
                    f"/System/Library/Fonts/{name}.ttc",
                    f"/System/Library/Fonts/Supplemental/{name}.ttf",
                    f"/System/Library/Fonts/Supplemental/{name}.ttc",
                ):
                    try:
                        return ImageFont.truetype(path, size)
                    except OSError:
                        continue
        # No agent font (or agent font failed) — try system fonts with Unicode coverage
        for path in self._FALLBACK_FONTS:
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
        return ImageFont.load_default(size=size)

    @staticmethod
    def has_glyph(font, ch: str) -> bool:
        """True when `font` carries a real glyph for `ch`: a missing one is .notdef."""
        box, mask = font.getbbox(ch), font.getmask(ch).size
        return any(
            box != font.getbbox(p) or mask != font.getmask(p).size
            for p in SupernoteWriter._NOTDEF_PROBES
        )

    def _has_glyph(self, font, ch: str) -> bool:
        key = (id(font), ch)
        hit = self._glyph_cache.get(key)
        if hit is None or hit[0] is not font:
            hit = (font, self.has_glyph(font, ch))
            self._glyph_cache[key] = hit
        return hit[1]

    def _fallback_font(self, primary):
        """A same-size font from GLYPH_FALLBACK_FONTS, or None if there is none."""
        key = (getattr(primary, "path", ""), getattr(primary, "size", 0))
        if key not in self._fallback_fonts:
            self._fallback_fonts[key] = None
            for path in self.GLYPH_FALLBACK_FONTS:
                try:
                    self._fallback_fonts[key] = ImageFont.truetype(path, primary.size)
                except (OSError, ValueError):
                    continue
                break
        return self._fallback_fonts[key]

    def _runs(self, text: str, primary) -> list[tuple[str, object]]:
        """Split `text` into (text, font) runs: the fallback only for a missing glyph."""
        fallback = self._fallback_font(primary)
        if fallback is None:
            return [(text, primary)]
        runs: list[tuple[str, object]] = []
        for ch in text:
            font = primary
            if not self._has_glyph(primary, ch) and self._has_glyph(fallback, ch):
                font = fallback
            if runs and runs[-1][1] is font:
                runs[-1] = (runs[-1][0] + ch, font)
            else:
                runs.append((ch, font))
        return runs or [("", primary)]

    def _line_runs(
        self, draw: ImageDraw.ImageDraw, text: str, primary
    ) -> list[tuple]:
        """Runs of `text` with the whole-pixel x each starts at, measured as drawn.
        A bitmap device has no sub-pixels: every run lands on a whole-pixel x, so the
        same text renders the same bytes whatever the floating-point sums return.
        """
        out = []
        x = 0.0
        for run, font in self._runs(text, primary):
            out.append((run, font, round(x)))
            x += draw.textlength(run, font=font)
        return out

    def _text_bbox(
        self, draw: ImageDraw.ImageDraw, text: str, primary
    ) -> tuple[int, int, int, int]:
        """draw.textbbox((0, 0), text, font=primary), with fallback runs too."""
        runs = self._runs(text, primary)
        if len(runs) == 1:
            return draw.textbbox((0, 0), runs[0][0], font=runs[0][1])
        box = [None, None, None, None]
        for run, font, x in self._line_runs(draw, text, primary):
            left, top, right, bottom = draw.textbbox((x, 0), run, font=font)
            box = [
                left if box[0] is None else min(box[0], left),
                top if box[1] is None else min(box[1], top),
                right if box[2] is None else max(box[2], right),
                bottom if box[3] is None else max(box[3], bottom),
            ]
        return tuple(box)

    def _draw_text(
        self, draw: ImageDraw.ImageDraw, xy, text: str, primary, fill: int = 0
    ) -> None:
        """Draw one line, glyph by run, each with the font that measured it."""
        runs = self._runs(text, primary)
        if len(runs) == 1:
            draw.text(xy, runs[0][0], fill=fill, font=runs[0][1])
            return
        x0, y = xy
        for run, font, dx in self._line_runs(draw, text, primary):
            draw.text((x0 + dx, y), run, fill=fill, font=font)

    def _wrap_text(
        self, draw: ImageDraw.ImageDraw, text: str, font, max_width: int
    ) -> list[str]:
        """Word-wrap text to fit within max_width pixels, measuring as it will draw."""
        if not text:
            return [""]
        words = text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            test = f"{current} {word}".strip()
            bbox = self._text_bbox(draw, test, font)
            if bbox[2] - bbox[0] <= max_width:
                current = test
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [""]

    def _iter_wrapped_body_lines(
        self, draw: ImageDraw.ImageDraw, content: str, body_font
    ) -> list[str]:
        """Return wrapped body lines using the same layout rules as page rendering."""
        max_width = self.device_width - 2 * self.MARGIN
        lines: list[str] = []
        for line in content.split("\n"):
            lines.extend(self._wrap_text(draw, line, body_font, max_width))
        return lines or [""]

    def _body_line_height(self, draw: ImageDraw.ImageDraw, line: str, body_font) -> int:
        """Measure one rendered body line including spacing."""
        line_bbox = self._text_bbox(draw, line or "A", body_font)
        return (line_bbox[3] - line_bbox[1]) + self.LINE_SPACING

    def _body_start_y(self) -> int:
        """Return the first y-position used for body text rendering."""
        return self.MARGIN + 60

    def _body_bottom_limit(self) -> int:
        """Return the exclusive lower bound for body text rendering."""
        return self.device_height - self.MARGIN - 60

    def append_rle_page(self, notebook_bytes: bytes, rle_content: bytes) -> bytes:
        """Append a new page with RLE content to an existing notebook."""
        import io

        import supernotelib

        notebook = supernotelib.load(io.BytesIO(notebook_bytes))
        page = self.build_page(rle_content, page_number=notebook.get_total_pages() + 1)
        notebook.pages.append(page)
        notebook.metadata.pages.append(page.metadata)
        return supernotelib.reconstruct(notebook)
