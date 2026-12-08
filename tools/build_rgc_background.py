"""
Builds assets/rgc/bg.svg (and rgc-geometry.json) from the designer's sample,
"RGC Voucher Final v6 A4.pdf".

The sample is an A4 sheet of six identical vouchers. This takes the top-left
one and removes only the parts the generator draws per voucher:

  * the "Valid until ..." line (real text, removed by redaction)
  * the three barcodes and their human-readable codes (near-black vector
    marks, the only ones in that colour; deleted from the SVG, so nothing of
    the sample's codes is left in the file and nothing else changes)

Everything else (pattern, card, logo, title, coupons, 10/15/20% artwork,
numbers, terms) is the designer's vector artwork, untouched. The tile is
turned to landscape (reading orientation) and written as SVG with text as
outlines, so no fonts are needed to draw the background.

It also measures, straight from the PDF, every number the renderer needs to
put the variable parts back exactly where the designer had them, and writes
them to assets/rgc/rgc-geometry.json.

Run (needs PyMuPDF and fontTools, Python 3.9+):

    pip install pymupdf fonttools
    python3 tools/build_rgc_background.py

Only needed again if the designer sends a new sample.
"""

import json
import os
import sys

import fitz  # PyMuPDF
from fontTools.ttLib import TTFont
from fontTools.pens.boundsPen import BoundsPen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RGC = os.path.join(ROOT, "assets", "rgc")
SAMPLE = os.path.join(RGC, "RGC Voucher Final v6 A4.pdf")
MONO = os.path.join(RGC, "DejaVuSansMono.ttf")

# Sample codes, in coupon order (10%, 15%, 20%). Used to read the barcode
# geometry back out of the sample.
SAMPLE_CODES = ["044b-6331-4029", "0441-6494-431a", "044f-f632-4c60"]

# Near-black used for the barcodes and codes in the sample.
INK = (0.013, 0.019, 0.02)


def is_ink(fill):
    return fill and all(abs(a - b) < 0.005 for a, b in zip(fill, INK))


def text_bounds(font, text):
    """Bounding box of `text` set in `font`, in em, plus total advance."""
    gs = font.getGlyphSet()
    cmap = font.getBestCmap()
    upm = font["head"].unitsPerEm
    x = 0
    xmin = ymin = float("inf")
    xmax = ymax = float("-inf")
    for ch in text:
        g = cmap[ord(ch)]
        bp = BoundsPen(gs)
        gs[g].draw(bp)
        if bp.bounds:
            a, b, c, d = bp.bounds
            xmin, xmax = min(xmin, x + a), max(xmax, x + c)
            ymin, ymax = min(ymin, b), max(ymax, d)
        x += font["hmtx"][g][0]
    return xmin / upm, xmax / upm, ymin / upm, ymax / upm, x / upm


def main():
    doc = fitz.open(SAMPLE)
    page = doc[0]
    drawings = page.get_drawings()

    # --- Tile grid: the six white tiles with a 0.2pt grey cut frame --------
    frames = sorted(
        (d for d in drawings
         if d.get("color") and abs(d["color"][0] - 0.898) < 0.01 and d["rect"].width > 100),
        key=lambda d: (round(d["rect"].y0), d["rect"].x0),
    )
    if len(frames) != 6:
        sys.exit(f"Expected 6 voucher tiles, found {len(frames)}")
    tiles = [d["rect"] for d in frames]
    frame_w = frames[0]["width"]
    tile = tiles[0]
    half = frame_w / 2

    # Landscape coordinates: X runs along the tile's long side (page y),
    # Y runs from the tile's right edge (page x) — i.e. the tile turned 90°
    # counter-clockwise back to reading orientation.
    def to_land(x, y):
        return y - tile.y0, tile.x1 - x

    # --- Validity text ------------------------------------------------------
    val = None
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                t = "".join(c["c"] for c in s["chars"])
                if t.startswith("Valid until") and tile.contains(fitz.Rect(s["bbox"])):
                    val = s
    if not val:
        sys.exit("Validity text not found in the first tile")
    last = val["chars"][-1]
    ox, oy = val["chars"][0]["origin"]
    run = last["bbox"][3] - oy  # rendered length along the text direction
    vx, vy = to_land(ox, oy)
    validity = {
        "text": "".join(c["c"] for c in val["chars"]),
        "font": val["font"].split("+")[-1],
        "size": round(val["size"], 4),
        "color": "#%06x" % val["color"],
        "centerX": round(vx + run / 2, 4),
        "baselineY": round(vy, 4),
    }

    # --- Barcodes -------------------------------------------------------------
    mono = TTFont(MONO)
    ink = [d for d in drawings if is_ink(d.get("fill")) and tile.intersects(d["rect"])]
    ink.sort(key=lambda d: d["rect"].y0)
    groups = []
    for d in ink:
        r = d["rect"]
        if groups and r.y0 < groups[-1]["r"].y1 + 3:
            groups[-1]["items"].append(d)
            groups[-1]["r"] |= r
        else:
            groups.append({"r": fitz.Rect(r), "items": [d]})
    if len(groups) != 3:
        sys.exit(f"Expected 3 barcodes, found {len(groups)}")

    barcodes = []
    for code, g in zip(SAMPLE_CODES, groups):
        bars = sorted((d["rect"] for d in g["items"] if d["rect"].height > 10), key=lambda r: r.x0)
        glyphs = fitz.Rect()
        for d in g["items"]:
            if d["rect"].height <= 10:
                glyphs |= d["rect"]
        left, right = bars[0].x0, bars[-1].x1
        modules = 11 * (len(code) + 3) + 2  # Code 128 set B: start+data+check+stop
        module = (right - left) / modules
        top, bottom = bars[0].y0, bars[0].y1
        xmin, xmax, ymin, ymax, adv = text_bounds(mono, code)
        size = glyphs.width / (xmax - xmin)
        baseline = glyphs.y1 + ymin * size
        # Barcodes are upright on the page; in landscape they read bottom-to-top.
        cx, cy = to_land((left + right) / 2, top)
        barcodes.append({
            "sampleCode": code,
            "module": round(module, 5),
            "barHeight": round((bottom - top), 4),
            "fontSize": round(size, 4),
            "textGap": round(baseline - bottom, 4),
            # landscape: centre of the barcode along its length, and the X of
            # the bars' top edge (the side away from the code text)
            "centerY": round(cy, 4),
            "barsX": round(cx, 4),
        })

    # --- Terms & Conditions (for optional custom wording) -----------------------
    # The printed terms stay unless custom ones are given. Then the renderer
    # covers the printed bullets (the heading stays) and sets the new ones in
    # the same font, size, line pitch, columns and star bullet as these.
    spans = []
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if tile.contains(fitz.Rect(s["bbox"])) and s["size"] < 4 and s["chars"]:
                    spans.append(s)
    if len(spans) != 4:
        sys.exit(f"Expected 4 terms lines, found {len(spans)}")
    lines_l = []
    for s in spans:
        ox, oy = s["chars"][0]["origin"]
        x, y = to_land(ox, oy)
        bb = s["bbox"]
        lines_l.append({
            "text": "".join(c["c"] for c in s["chars"]),
            "x": x, "baseline": y,
            "box": fitz.Rect(bb[1] - tile.y0, tile.x1 - bb[2], bb[3] - tile.y0, tile.x1 - bb[0]),
        })
    lines_l.sort(key=lambda t: (round(t["x"]), t["baseline"]))  # column by column
    col_x = sorted({round(t["x"], 3) for t in lines_l})
    baselines = sorted({round(t["baseline"], 3) for t in lines_l})
    if len(col_x) != 2 or len(baselines) != 2:
        sys.exit("Expected the terms in 2 columns x 2 lines")

    def land_rect(r):
        return fitz.Rect(r.y0 - tile.y0, tile.x1 - r.x1, r.y1 - tile.y0, tile.x1 - r.x0)

    yellow = (0.993, 0.82, 0.053)
    band = fitz.Rect(min(t["box"].x0 for t in lines_l) - 8, min(t["box"].y0 for t in lines_l),
                     max(t["box"].x1 for t in lines_l), max(t["box"].y1 for t in lines_l))
    stars = [d for d in drawings
             if d.get("fill") and all(abs(a - b) < 0.01 for a, b in zip(d["fill"], yellow))
             and tile.contains(d["rect"]) and d["rect"].width < 3 and d["rect"].height < 3
             and band.contains(land_rect(d["rect"]))]
    if len(stars) != 4:
        sys.exit(f"Expected 4 star bullets, found {len(stars)}")
    # Each printed star, as drawn, relative to its own line's text origin.
    # The designer's four stars differ slightly in size and offset, so all
    # four are kept: stars[column][row].
    def star_path(star, line):
        sx, sy = line["x"], line["baseline"]

        def pt(p):
            x, y = to_land(p.x, p.y)
            return f"{x - sx:.4f} {y - sy:.4f}"
        parts, last = [], None
        for it in star["items"]:
            a = it[1]
            if last is None or abs(a.x - last.x) > 1e-6 or abs(a.y - last.y) > 1e-6:
                parts.append(f"M{pt(a)}")
            if it[0] == "l":
                parts.append(f"L{pt(it[2])}")
                last = it[2]
            elif it[0] == "c":
                parts.append(f"C{pt(it[2])} {pt(it[3])} {pt(it[4])}")
                last = it[4]
            else:
                sys.exit(f"Unexpected path item in star: {it[0]}")
        parts.append("Z")
        return " ".join(parts)

    star_grid = [[None, None], [None, None]]
    for t in lines_l:
        star = min(stars, key=lambda d: abs(land_rect(d["rect"]).x1 - t["x"])
                   + abs(land_rect(d["rect"]).y1 - t["baseline"]))
        c = col_x.index(round(t["x"], 3))
        r = baselines.index(round(t["baseline"], 3))
        star_grid[c][r] = star_path(star, t)
    star_fill = "#%02x%02x%02x" % tuple(round(v * 255) for v in stars[0]["fill"])

    # The card's white face bounds where custom terms may run.
    face = max((d for d in drawings
                if d.get("fill") == (1.0, 1.0, 1.0) and tile.contains(d["rect"]) and d["rect"].height > 300
                and not d.get("color")),  # not the tile's own stroked white background
               key=lambda d: d["rect"].height)
    face_l = land_rect(face["rect"])
    cover = fitz.Rect(lines_l[0]["box"])
    for t in lines_l:
        cover |= t["box"]
    for d in stars:
        cover |= land_rect(d["rect"])
    cover = fitz.Rect(cover.x0 - 0.5, cover.y0 - 0.4, cover.x1 + 0.5, cover.y1 + 0.5)
    terms = {
        "font": spans[0]["font"].split("+")[-1],
        "size": round(spans[0]["size"], 4),
        "color": "#%06x" % spans[0]["color"],
        "lineHeight": round(baselines[1] - baselines[0], 4),
        "firstBaseline": baselines[0],
        "columns": [{"textX": x} for x in col_x],
        "stars": star_grid,
        "starFill": star_fill,
        # white panel over the printed bullets; heading above it stays
        "cover": {k: round(v, 3) for k, v in zip(("x", "y", "width", "height"),
                                                  (cover.x0, cover.y0, cover.width, cover.height))},
        # custom lines stay inside the card face, clear of its rounded corners
        "maxRight": round(face_l.x1 - 12, 3),
        "maxBottom": round(face_l.y1 - 3, 3),
        "defaults": [t["text"] for t in lines_l],
    }

    # --- Background ------------------------------------------------------------
    ink_count = len(ink)  # every near-black mark in this tile is a barcode or code
    ink_hex = "#%02x%02x%02x" % tuple(round(v * 255) for v in ink[0]["fill"])

    crop = fitz.Rect(tile.x0 - half, tile.y0 - half, tile.x1 + half, tile.y1 + half)
    W, H = page.rect.width, page.rect.height
    # Drop the other five tiles (anything wholly outside this one) to keep
    # the SVG small, and the per-voucher text/barcodes of this one.
    for r in (
        fitz.Rect(0, 0, crop.x0, H),
        fitz.Rect(crop.x1, 0, W, H),
        fitz.Rect(crop.x0, 0, crop.x1, crop.y0),
        fitz.Rect(crop.x0, crop.y1, crop.x1, H),
    ):
        page.add_redact_annot(r, fill=False)
    page.add_redact_annot(fitz.Rect(val["bbox"]), fill=False)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_REMOVE,
        graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
        text=fitz.PDF_REDACT_TEXT_REMOVE,
    )
    page.set_cropbox(crop)
    page.set_rotation(270)
    svg = page.get_svg_image(text_as_path=True)
    # Delete the barcodes and codes outright (not paint over them), so the
    # background holds no trace of the sample's codes. They are the only
    # marks in that colour; the count must match exactly.
    lines = svg.split("\n")
    kept = [l for l in lines if not (l.startswith("<path") and f'fill="{ink_hex}"' in l)]
    removed = len(lines) - len(kept)
    if removed != ink_count or ink_hex in "\n".join(kept):
        sys.exit(f"Expected to remove {ink_count} barcode marks, removed {removed}")
    svg = "\n".join(kept)
    with open(os.path.join(RGC, "bg.svg"), "w") as f:
        f.write(svg)

    geometry = {
        "_source": os.path.basename(SAMPLE),
        "_units": "PostScript points (1/72 in). Voucher coordinates are landscape, "
                  "origin at the top-left of the tile's cut frame.",
        "page": {"width": round(W, 3), "height": round(H, 3)},
        "voucher": {"width": round(tile.height, 3), "height": round(tile.width, 3)},
        "background": {"x": -half, "y": -half,
                       "width": round(crop.height, 3), "height": round(crop.width, 3)},
        # Where each voucher sits on the sheet (page coordinates of the
        # portrait tile's top-left). Vouchers are turned 90° clockwise.
        "slots": [{"x": round(t.x0, 3), "y": round(t.y0, 3)} for t in tiles],
        "validity": validity,
        "ink": ink_hex,
        "barcodes": barcodes,
        "terms": terms,
    }
    with open(os.path.join(RGC, "rgc-geometry.json"), "w") as f:
        json.dump(geometry, f, indent=2)
        f.write("\n")
    print(f"bg.svg: {len(svg) / 1024:.0f} KB")
    print(json.dumps(geometry, indent=2))


if __name__ == "__main__":
    main()
