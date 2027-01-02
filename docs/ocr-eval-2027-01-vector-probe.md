# Vector stroke probe — Quick pages, 2 Jan 2027

Braydon: "What if we turned a page into high resolution JavaScript ... we could flip
it over and see the text and write it ... and we could mine the strokes." Probe run on
Quick.note (22 pages, ~10 MB) and the three Quick pages of the 2026-12 eval corpus.

## TOTALPATH decode — works

Format per philips/supernote-typescript `plans/vector-format-spec.md` (and
Walnut356/snlib): buffer = u32 strokeCount, then per stroke u32 len + record.
Record = 208-byte StrokeConfig (pen 0, color 4, thickness 8, page_num 28,
record_class 40, layer 44, stroke_kind 48 (17 bytes "others"), bbox tl 100,
br 116, screen_height 128 (scale), screen_width 132, doc_kind 136), then
disable list, then points: u32 count + count × (rawY, rawX) u32; pressures
u16; etc. Pixel transform: scale = screen_height / page_h (1872);
pixelX = page_w - rawX/scale; pixelY = rawY/scale. Stroke width =
thickness/100 px.

Quick page 0: 327 strokes, 9,240 points, end offset == buffer end (311,887 B).
All 22 Quick pages decode exactly (stroke count 55-690, end offset exact).
Stroke kinds: "others" freehand ink + one "0001" rect record per page.

## Vector render matches the device bitmap

Rasterising the decoded strokes at thickness/100 (PIL lines) against
ImageConverter page PNG 1404×1872:
- vector ink on page ink: 100.00% (2 px tolerance)
- page ink covered by vector ink: 99.97%

## Line / word boxes from strokes

Bands: line_corpus.segment_bands on the stroke-rendered mask, strokes
assigned by centre, words split by x-gap (threshold in px):

| page | truth lines | truth words | bands | words @14 | @18 |
|---|---|---|---|---|---|
| Quick-p00 | 9 | 61 | 8 | 36 | 30 |
| Quick-p07 | 13 | 81 | 13 | 86 | 78 |
| Quick-p13 | 10 | 59 | 13 | 77 | 67 |

Naive banding merges close lines (p00 band 1 spans 3 lines) and splits
others (p13 gives 13 bands for 10 lines); word counts with one fixed gap
are within ~10% on p07 and p13 but not p00. Segmentation needs real work
(line clustering, gap threshold from stroke width) before word boxes are
usable as edit anchors.

## Line crops read worse than the whole page

Quick-p13: 13 band crops (2× upscale, whole-page few-shot reader
`SupernoteReader(vision_backend="lunaroute")`) read one at a time, joined
in band order: **WER 39.29%** vs **25.00%** for the cached whole-page 3-shot
read of the same page. Two bands returned empty. The whole-page read stays
the reader.

## What this means

- Stroke decode and vector render are solid: a stroke→SVG page is a true
  vector copy of the ink (zoom any amount; same geometry as the tablet's
  render). Good for a flip viewer and for exact line/word anchoring.
- The text still comes from the 3-shot VLM on the whole page. Handing it
  crops (or higher resolution) does not improve reading — measured worse
  here and in the Dec upscale/tile tests.
- Paper scans: no strokes. The iPhone document scanner (Notes/Files/Shortcut)
  gives rectified pages; LiDAR adds nothing (depth at 0.3-5 m, ~30k points;
  the 12 MP camera already has the ink).

