"""
Builds assets/rgc/bg.svg (and rgc-geometry.json) from the designer's sample,
"RGC Voucher v7.pdf".

The sample shows one voucher. This cuts it out and removes only the parts the
generator draws per voucher:

  * the "Valid from ... / to ..." lines (real text, removed by redaction)
  * the three barcodes and their human-readable codes (near-black vector
    marks, the only ones in that colour; deleted from the SVG, so nothing of
    the sample's codes is left in the file and nothing else changes)

Everything else (pattern, card, logo, title, coupons, 10/15/20% artwork,
"1st/2nd/3rd visit" tags, terms) is the designer's vector artwork, untouched.
The voucher is written in landscape (reading orientation) as SVG with text as
outlines, so no fonts are needed to draw the background. The tool accepts a
sample with the voucher either landscape (v7) or turned 90° (v6's sheet).

It also measures, straight from the PDF, every number the renderer needs to
put the variable parts back exactly where the designer had them, and writes
them to assets/rgc/rgc-geometry.json.

Run (needs PyMuPDF and fontTools, Python 3.9+):

    pip install pymupdf fonttools numpy
    python3 tools/build_rgc_background.py

Only needed again if the designer sends a new sample.
"""

import json
import os
import sys

import fitz  # PyMuPDF
import numpy as np
from fontTools.ttLib import TTFont
from fontTools.pens.boundsPen import BoundsPen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RGC = os.path.join(ROOT, "assets", "rgc")
SAMPLE = os.path.join(RGC, "RGC Voucher v7.pdf")
MONO = os.path.join(RGC, "DejaVuSansMono.ttf")

# Sample codes, in coupon order (10%, 15%, 20%). Used to read the barcode
# geometry back out of the sample.
SAMPLE_CODES = ["044b-6331-4029", "0441-6494-431a", "044f-f632-4c60"]

# The A4 sheet: six vouchers turned 90° clockwise, 3 across x 2 down. Page
# coordinates (pt) of each portrait tile's top-left, measured from the
# designer's sheet layout ("RGC Voucher Final v6 A4.pdf"); the v7 sample
# shows a single voucher of the same size.
SHEET_SLOTS = [
    (23.239, 27.076), (206.239, 27.076), (389.239, 27.076),
    (23.239, 371.076), (206.239, 371.076), (389.239, 371.076),
]

# The "1st/2nd/3rd visit" tags, enlarged on request so they read more easily
# in print (1 = as designed). Each tag (its two pill shapes and its glyphs) is
# scaled about its own centre and moved down a little, into the clear yellow
# below it; nothing else in the artwork moves.
VISIT_TAG_SCALE = 1.4
VISIT_TAG_TOP_SHIFT = -0.75  # pt the tag's top edge moves (negative = up)

# Near-black used for the barcodes and codes in the sample.
INK = (0.013, 0.019, 0.02)
YELLOW = (0.993, 0.82, 0.053)


def close(fill, ref, tol):
    return fill and all(abs(a - b) < tol for a, b in zip(fill, ref))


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


def ink_rows(page, rect, dpi=1200):
    """Top and bottom of the dark ink in a page area, to a fraction of a
    pixel (read from the anti-aliasing)."""
    pix = page.get_pixmap(dpi=dpi, clip=rect, alpha=False)
    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3).astype(float)
    lum = rgb @ np.array([0.299, 0.587, 0.114])
    cov = np.clip((lum.max() - lum) / (lum.max() - lum.min()), 0, 1).max(axis=1)
    on = np.where(cov > 0.02)[0]
    sc = dpi / 72
    return rect.y0 + (on[0] + 1 - cov[on[0]]) / sc, rect.y0 + (on[-1] + cov[on[-1]]) / sc


def enlarge_visit_tags(svg, spans, to_land):
    """Scales each "Nth visit" tag in the exported SVG by VISIT_TAG_SCALE.
    A tag is a navy pill ring, a white pill and its glyphs (<use> elements at
    the tag's font size); each gets the same scale-about-centre transform put
    in front of its own."""
    if VISIT_TAG_SCALE == 1:
        return svg
    import re
    tags = [s for s in spans if "visit" in "".join(c["c"] for c in s["chars"])]
    if len(tags) != 3:
        sys.exit(f"Expected 3 visit tags, found {len(tags)}")
    size = tags[0]["size"]
    lines = svg.split("\n")
    ring_re = re.compile(r'^<path transform="matrix\(1,0,0,-1,([-\d.]+),([-\d.]+)\)" d="M0 0H-16C-18.068 0-19.75-1.682')
    white_re = re.compile(r'^<path transform="matrix\(1,0,0,-1,([-\d.]+),([-\d.]+)\)" d="M0 0C-1.861 0-3.375 1.514')
    glyph_re = re.compile(r'^<use data-text="[^"]*" xlink:href="[^"]+" transform="matrix\(%s,0,0,-%s,([-\d.]+),([-\d.]+)\)"'
                          % (re.escape(f"{size:.4f}".rstrip("0")), re.escape(f"{size:.4f}".rstrip("0"))))
    rings = [(i, float(m.group(1)), float(m.group(2))) for i, l in enumerate(lines) if (m := ring_re.match(l))]
    whites = [i for i, l in enumerate(lines) if white_re.match(l)]
    glyphs = [(i, float(m.group(1))) for i, l in enumerate(lines) if (m := glyph_re.match(l))]
    if len(rings) != 3 or len(whites) != 3 or len(glyphs) != 3 * len("1st visit"):
        sys.exit(f"Visit tags: found {len(rings)} rings, {len(whites)} pills, {len(glyphs)} glyphs")
    S = VISIT_TAG_SCALE
    done = 0
    for ri, rx, ry in rings:
        # ring path: x from rx-19.75 to rx+3.75, y from ry to ry+7.5 (flipped)
        x0, x1, y0, y1 = rx - 19.75, rx + 3.75, ry, ry + 7.5
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        h = y1 - y0
        ncy = y0 + VISIT_TAG_TOP_SHIFT + S * h / 2  # new centre: top edge shifted
        pre = f"matrix({S},0,0,{S},{cx - S * cx:.4f},{ncy - S * cy:.4f}) "
        members = [ri] + [w for w in whites if abs(w - ri) < 3] + [g for g, gx in glyphs if x0 < gx < x1]
        if len(members) != 2 + len("1st visit"):
            sys.exit(f"Visit tag at x {cx:.1f}: {len(members)} parts")
        for k in members:
            lines[k] = lines[k].replace('transform="', 'transform="' + pre, 1)
        done += len(members)
    return "\n".join(lines)


def main():
    doc = fitz.open(SAMPLE)
    page = doc[0]
    drawings = page.get_drawings()

    # --- The voucher: a white tile with a 0.2pt grey cut frame --------------
    frames = sorted(
        (d for d in drawings
         if d.get("color") and abs(d["color"][0] - 0.898) < 0.01 and d["rect"].width > 100),
        key=lambda d: (round(d["rect"].y0), d["rect"].x0),
    )
    if not frames:
        sys.exit("No voucher tile (grey cut frame) found")
    tile = frames[0]["rect"]
    half = frames[0]["width"] / 2
    rotated = tile.height > tile.width  # v6: turned 90° clockwise on the sheet

    # Landscape voucher coordinates, origin at the tile's top-left.
    def to_land(x, y):
        if rotated:
            return y - tile.y0, tile.x1 - x
        return x - tile.x0, y - tile.y0

    def land_rect(r):
        a = to_land(r.x0, r.y0)
        b = to_land(r.x1, r.y1)
        return fitz.Rect(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))

    spans = []
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s["chars"] and tile.contains(fitz.Rect(s["bbox"])):
                    spans.append(s)

    def span_text(s):
        return "".join(c["c"] for c in s["chars"])

    def span_line(s):
        ox, oy = s["chars"][0]["origin"]
        x, y = to_land(ox, oy)
        box = land_rect(fitz.Rect(s["bbox"]))
        return {"text": span_text(s), "x": x, "baseline": y, "box": box}

    # --- Validity: "Valid from <date>" over "to <date>", both centred ---------
    val_spans = [s for s in spans if span_text(s).startswith("Valid from")]
    if len(val_spans) != 1:
        sys.exit("'Valid from' line not found")
    v1 = span_line(val_spans[0])
    to_spans = [s for s in spans if span_text(s).startswith("to ")
                and abs(span_line(s)["baseline"] - v1["baseline"]) < 12]
    if len(to_spans) != 1:
        sys.exit("'to <date>' line not found")
    v2 = span_line(to_spans[0])
    # Baselines from the drawn ink, not the reported text origin: in v7
    # Illustrator draws the second line 0.075pt below its origin. The font's
    # own glyph bounds turn the ink's top and bottom into a baseline.
    sky = TTFont(os.path.join(ROOT, "assets", "Voucher fonts", "Skynight.otf"))
    size = val_spans[0]["size"]

    def ink_baseline(s, line):
        ox, oy = s["chars"][0]["origin"]
        glyphs = fitz.Rect(s["bbox"][0], oy - 0.85 * size, s["bbox"][2], oy + 0.3 * size)
        top, bottom = ink_rows(page, glyphs)
        _, _, ymin, ymax, _ = text_bounds(sky, line["text"])
        page_y = ((top + ymax * size) + (bottom + ymin * size)) / 2
        return to_land(ox, page_y)[1]
    if rotated:
        sys.exit("Measuring validity baselines from ink needs a landscape sample")
    v1["baseline"] = ink_baseline(val_spans[0], v1)
    v2["baseline"] = ink_baseline(to_spans[0], v2)
    c1 = (v1["box"].x0 + v1["box"].x1) / 2
    c2 = (v2["box"].x0 + v2["box"].x1) / 2
    if abs(c1 - c2) > 0.3:
        sys.exit(f"Validity lines are not centred on each other ({c1:.3f} vs {c2:.3f})")
    validity = {
        "lines": [v1["text"], v2["text"]],
        "font": val_spans[0]["font"].split("+")[-1],
        "size": round(val_spans[0]["size"], 4),
        "color": "#%06x" % val_spans[0]["color"],
        # each line's own centre: the designer's two lines differ by a hair
        "centerX": [round(c1, 4), round(c2, 4)],
        "baselines": [round(v1["baseline"], 4), round(v2["baseline"], 4)],
    }

    # --- Barcodes (landscape: bars run across X, stack along Y) --------------
    mono = TTFont(MONO)
    ink = [d for d in drawings if close(d.get("fill"), INK, 0.005) and tile.intersects(d["rect"])]
    ink_l = sorted(((land_rect(d["rect"]), d) for d in ink), key=lambda t: t[0].x0)
    groups = []
    for r, d in ink_l:
        if groups and r.x0 < groups[-1]["r"].x1 + 3:
            groups[-1]["items"].append(r)
            groups[-1]["r"] |= r
        else:
            groups.append({"r": fitz.Rect(r), "items": [r]})
    if len(groups) != 3:
        sys.exit(f"Expected 3 barcodes, found {len(groups)}")

    barcodes = []
    for code, g in zip(SAMPLE_CODES, groups):
        bars = [r for r in g["items"] if r.width > 10]
        glyphs = fitz.Rect()
        for r in g["items"]:
            if r.width <= 10:
                glyphs |= r
        y0 = min(r.y0 for r in bars)
        y1 = max(r.y1 for r in bars)
        x0 = min(r.x0 for r in bars)
        x1 = max(r.x1 for r in bars)
        modules = 11 * (len(code) + 3) + 2  # Code 128 set B: start+data+check+stop
        xmin, xmax, ymin, _, _ = text_bounds(mono, code)
        size = glyphs.height / (xmax - xmin)  # the code reads bottom-to-top
        # Upright, the code sits below the bars; turned, "below" is +X.
        baseline = glyphs.x1 + ymin * size  # distance along +X
        barcodes.append({
            "sampleCode": code,
            "module": round((y1 - y0) / modules, 5),
            "barHeight": round(x1 - x0, 4),
            "fontSize": round(size, 4),
            "textGap": round(baseline - x1, 4),
            # centre of the barcode along its length, and the X of the bars'
            # edge away from the code text
            "centerY": round((y0 + y1) / 2, 4),
            "barsX": round(x0, 4),
        })

    # --- Terms & Conditions (for optional custom wording) -----------------------
    # The printed terms stay unless custom ones are given. Then the renderer
    # covers the printed bullets (the heading stays) and sets the new ones in
    # the same font, size, line pitch, columns and star bullets as these.
    term_lines = [span_line(s) for s in spans if s["size"] < 4]
    stars = [d for d in drawings
             if close(d.get("fill"), YELLOW, 0.01) and tile.contains(d["rect"])
             and d["rect"].width < 3 and d["rect"].height < 3]
    # only the stars beside the terms lines
    def star_for(line):
        cands = [d for d in stars
                 if 0 < line["x"] - land_rect(d["rect"]).x1 < 3
                 and abs(land_rect(d["rect"]).y1 - line["baseline"]) < 1.5]
        return cands[0] if cands else None

    col_x = sorted({round(t["x"], 3) for t in term_lines})
    if len(col_x) != 2:
        sys.exit(f"Expected the terms in 2 columns, found {len(col_x)}")
    baselines = sorted({round(t["baseline"], 3) for t in term_lines})
    pitch = baselines[1] - baselines[0]

    # Bullets: a line with a star starts one; lines below it without a star
    # continue it (the designer's own wrapping).
    columns = []
    for cx in col_x:
        col = sorted((t for t in term_lines if round(t["x"], 3) == cx), key=lambda t: t["baseline"])
        bullets = []
        for t in col:
            s = star_for(t)
            if s is not None:
                bullets.append({"lines": [t], "star": s})
            elif bullets and abs(t["baseline"] - bullets[-1]["lines"][-1]["baseline"] - pitch) < 0.05:
                bullets[-1]["lines"].append(t)
            else:
                sys.exit(f"Terms line without a star: {t['text']!r}")
        columns.append(bullets)
    n_stars = sum(len(b) for b in columns)
    if n_stars != 4 or any(len(b) != 2 for b in columns):
        sys.exit("Expected 2 bullets in each terms column")

    # Each printed star, as drawn, relative to its bullet's first line. The
    # designer's stars differ slightly in size and offset, so all are kept:
    # stars[column][bullet].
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

    star_grid = [[star_path(b["star"], b["lines"][0]) for b in col] for col in columns]
    star_fill = "#%02x%02x%02x" % tuple(round(v * 255) for v in columns[0][0]["star"]["fill"])
    defaults = [" ".join(t["text"].strip() for t in b["lines"]) for col in columns for b in col]

    # The card's white face bounds where custom terms may run.
    face = max((d for d in drawings
                if d.get("fill") == (1.0, 1.0, 1.0) and tile.contains(d["rect"])
                and land_rect(d["rect"]).height > 150
                and not d.get("color")),  # not the tile's own stroked white background
               key=lambda d: d["rect"].width * d["rect"].height)
    face_l = land_rect(face["rect"])
    cover = fitz.Rect(term_lines[0]["box"])
    for t in term_lines:
        cover |= t["box"]
    for col in columns:
        for b in col:
            cover |= land_rect(b["star"]["rect"])
    cover = fitz.Rect(cover.x0 - 0.5, cover.y0 - 0.4, cover.x1 + 0.5, cover.y1 + 0.5)
    first_term = next(s for s in spans if s["size"] < 4)
    terms = {
        "font": first_term["font"].split("+")[-1],
        "size": round(first_term["size"], 4),
        "color": "#%06x" % first_term["color"],
        "lineHeight": round(pitch, 4),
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
        "defaults": defaults,
    }

    # --- Background ------------------------------------------------------------
    ink_count = len(ink)  # every near-black mark in this tile is a barcode or code
    ink_hex = "#%02x%02x%02x" % tuple(round(v * 255) for v in ink[0]["fill"])

    crop = fitz.Rect(tile.x0 - half, tile.y0 - half, tile.x1 + half, tile.y1 + half)
    W, H = page.rect.width, page.rect.height
    # Drop anything wholly outside the voucher, and its per-voucher text.
    for r in (
        fitz.Rect(0, 0, crop.x0, H),
        fitz.Rect(crop.x1, 0, W, H),
        fitz.Rect(crop.x0, 0, crop.x1, crop.y0),
        fitz.Rect(crop.x0, crop.y1, crop.x1, H),
    ):
        page.add_redact_annot(r, fill=False)
    for s in val_spans + to_spans:
        page.add_redact_annot(fitz.Rect(s["bbox"]), fill=False)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_REMOVE,
        graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
        text=fitz.PDF_REDACT_TEXT_REMOVE,
    )
    left = [s for b in page.get_text("rawdict")["blocks"] for l in b.get("lines", [])
            for s in l["spans"] if "".join(c["c"] for c in s["chars"]).startswith(("Valid from", "to "))]
    if left:
        sys.exit("Validity text still present after redaction")
    page.set_cropbox(crop)
    page.set_rotation(270 if rotated else 0)
    svg = page.get_svg_image(text_as_path=True)
    # Delete the barcodes and codes outright (not paint over them), so the
    # background holds no trace of the sample's codes. They are the only
    # marks in that colour; the count must match exactly.
    lines = svg.split("\n")
    kept = [l for l in lines if not (l.startswith("<path") and f'fill="{ink_hex}"' in l)]
    removed = len(lines) - len(kept)
    if removed != ink_count or ink_hex in "\n".join(kept):
        sys.exit(f"Expected to remove {ink_count} barcode marks, removed {removed}")
    svg = enlarge_visit_tags("\n".join(kept), spans, to_land)
    with open(os.path.join(RGC, "bg.svg"), "w") as f:
        f.write(svg)

    vw, vh = (tile.height, tile.width) if rotated else (tile.width, tile.height)
    geometry = {
        "_source": os.path.basename(SAMPLE),
        "_units": "PostScript points (1/72 in). Voucher coordinates are landscape, "
                  "origin at the top-left of the tile's cut frame.",
        "page": {"width": 595.276, "height": 841.89},
        "voucher": {"width": round(vw, 3), "height": round(vh, 3)},
        "background": {"x": -half, "y": -half,
                       "width": round(vw + 2 * half, 3), "height": round(vh + 2 * half, 3)},
        # Where each voucher sits on the sheet (page coordinates of the
        # portrait tile's top-left). Vouchers are turned 90° clockwise.
        "slots": [{"x": x, "y": y} for x, y in SHEET_SLOTS],
        "validity": validity,
        "ink": ink_hex,
        "barcodes": barcodes,
        "terms": terms,
    }
    with open(os.path.join(RGC, "rgc-geometry.json"), "w") as f:
        json.dump(geometry, f, indent=2)
        f.write("\n")
    print(f"bg.svg: {len(svg) / 1024:.0f} KB")
    print(json.dumps({k: v for k, v in geometry.items() if k != "terms"}, indent=2))
    print(json.dumps({k: v for k, v in terms.items() if k != "stars"}, indent=2))


if __name__ == "__main__":
    main()
