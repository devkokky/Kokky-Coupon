"""
Checks a generated RGC sheet against the designer's sample, element by
element. Generate a sheet with the sample's own codes and dates first:

    node render_rgc.js rgc.json /tmp/rgc-check.pdf
    python3 tools/check_rgc_against_sample.py /tmp/rgc-check.pdf

(rgc.json holds the sample's codes and dates; needs `pip install pymupdf numpy`.)

To check the custom-terms layout, draw the printed wording through it and
compare that instead (it must land where the artwork's terms are):

    node -e 'const r=require("./render_rgc");r.generateRgcPdf({vouchers:require("./rgc.json").vouchers,terms:r.RGC_DEFAULT_TERMS,forceTerms:true,outputPdf:"/tmp/rgc-terms.pdf"})'
    python3 tools/check_rgc_against_sample.py /tmp/rgc-terms.pdf

The sample ("RGC Voucher v7.pdf") shows one voucher, landscape. The sheet
has six, turned 90° clockwise. Every voucher on the sheet is compared with
the sample in the voucher's own (landscape) coordinates:

  1. every barcode bar edge, read from the vector PDFs (limit 0.02 pt)
  2. the ink bounding box of each element — both validity lines, the three
     codes, the three barcodes, each terms line with its star, and some
     fixed artwork — rendered at 2400 dpi with edges read to a fraction of
     a pixel (limit 0.1 pt)
Exits non-zero if anything is outside its limit.
"""

import json
import os
import sys

import fitz
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "assets", "rgc", "RGC Voucher v7.pdf")
GEOMETRY = json.load(open(os.path.join(ROOT, "assets", "rgc", "rgc-geometry.json")))

BAR_LIMIT = 0.02  # pt
BOX_LIMIT = 0.1   # pt
DPI = 2400
PAD = 0.6         # pt around each element's ink when cutting its clip
VW = GEOMETRY["voucher"]["width"]
VH = GEOMETRY["voucher"]["height"]
INK = (0.013, 0.019, 0.02)
YELLOW = (0.993, 0.82, 0.053)


def close(fill, ref, tol):
    return fill and all(abs(a - b) < tol for a, b in zip(fill, ref))


class Frame:
    """Maps landscape voucher coordinates to page coordinates and back."""

    def __init__(self, x0, y0, turned):
        self.x0, self.y0, self.turned = x0, y0, turned

    def to_page(self, r):
        if self.turned:  # translate(slot.x + VH, slot.y) rotate(90)
            return fitz.Rect(self.x0 + VH - r.y1, self.y0 + r.x0, self.x0 + VH - r.y0, self.y0 + r.x1)
        return fitz.Rect(self.x0 + r.x0, self.y0 + r.y0, self.x0 + r.x1, self.y0 + r.y1)

    def to_land(self, r):
        if self.turned:
            return fitz.Rect(r.y0 - self.y0, self.x0 + VH - r.x1, r.y1 - self.y0, self.x0 + VH - r.x0)
        return fitz.Rect(r.x0 - self.x0, r.y0 - self.y0, r.x1 - self.x0, r.y1 - self.y0)


def sample_frame(page):
    tile = next(d["rect"] for d in page.get_drawings()
                if d.get("color") and abs(d["color"][0] - 0.898) < 0.01 and d["rect"].width > 100)
    return Frame(tile.x0, tile.y0, False)


def bars(page, frame):
    """Every barcode bar of one voucher, in landscape coordinates, whether the
    PDF draws it as a rectangle or as 4-line subpaths of one path (Chrome)."""
    area = frame.to_page(fitz.Rect(0, 0, VW, VH))
    out = []
    for d in page.get_drawings():
        f = d.get("fill")
        if not f or max(f) > 0.05 or not area.intersects(d["rect"]):
            continue
        quad = []
        for it in d["items"]:
            if it[0] == "re":
                out.append(fitz.Rect(it[1]))
            elif it[0] == "qu":
                out.append(it[1].rect)
            elif it[0] == "l":
                quad.append(it)
                if len(quad) == 4:
                    pts = [p for q in quad for p in q[1:3]]
                    out.append(fitz.Rect(min(p.x for p in pts), min(p.y for p in pts),
                                         max(p.x for p in pts), max(p.y for p in pts)))
                    quad = []
    out = [frame.to_land(r) for r in out if area.contains(r)]
    out = [r for r in out if r.width > 14 and r.height < 2]
    return sorted(out, key=lambda r: (round(r.x0), r.y0))


def ink_box(page, frame, land):
    """Bounding box of the dark ink (luminance < 50%) in a landscape area."""
    rect = frame.to_page(land)
    pix = page.get_pixmap(dpi=DPI, clip=rect, alpha=False)
    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3).astype(float)
    lum = rgb @ np.array([0.299, 0.587, 0.114])
    # The sample is upright and the sheet's vouchers are turned, so the two
    # sit on different pixel-grid phases. Edges are therefore read to a
    # fraction of a pixel from the anti-aliasing: each edge column/row's
    # coverage (0..1, between the clip's background and its darkest ink)
    # says how far into that pixel the ink reaches.
    bg, inkl = lum.max(), lum.min()
    if bg - inkl < 60 or inkl > 128:
        return None
    cov = np.clip((bg - lum) / (bg - inkl), 0, 1)
    cx, cy = cov.max(axis=0), cov.max(axis=1)
    on_x, on_y = np.where(cx > 0.02)[0], np.where(cy > 0.02)[0]
    l, r, t, b = on_x[0], on_x[-1], on_y[0], on_y[-1]
    sc = DPI / 72
    box = fitz.Rect(rect.x0 + (l + 1 - cx[l]) / sc, rect.y0 + (t + 1 - cy[t]) / sc,
                    rect.x0 + (r + cx[r]) / sc, rect.y0 + (b + cy[b]) / sc)
    lb = frame.to_land(box)
    return np.array([lb.x0, lb.y0, lb.x1, lb.y1])


def elements(page, frame):
    """Clips (landscape) around each element of the sample, cut from its ink."""
    els = {}
    spans = [s for b in page.get_text("rawdict")["blocks"] for l in b.get("lines", [])
             for s in l["spans"] if s["chars"]]

    def glyph_rect(s):
        r = fitz.Rect()
        for c in s["chars"]:
            if c["c"].strip():
                oy = c["origin"][1]
                r |= fitz.Rect(c["bbox"][0], oy - 0.8 * s["size"], c["bbox"][2], oy + 0.25 * s["size"])
        return frame.to_land(r)

    for s in spans:
        t = "".join(c["c"] for c in s["chars"])
        if t.startswith("Valid from"):
            els["validity line 1"] = glyph_rect(s)
        elif t.startswith("to "):
            els["validity line 2"] = glyph_rect(s)
    terms = sorted((s for s in spans if s["size"] < 4),
                   key=lambda s: (round(s["chars"][0]["origin"][0]), s["chars"][0]["origin"][1]))
    stars = [frame.to_land(d["rect"]) for d in page.get_drawings()
             if close(d.get("fill"), YELLOW, 0.01) and d["rect"].width < 3 and d["rect"].height < 3]
    for n, s in enumerate(terms, 1):
        r = glyph_rect(s)
        base = r.y1 - 0.25 * s["size"]
        for st in stars:
            if 0 < r.x0 - st.x1 < 3 and abs(st.y1 - base) < 1.5:
                r |= st
        els[f"terms line {n}"] = r

    ink = sorted((frame.to_land(d["rect"]) for d in page.get_drawings() if close(d.get("fill"), INK, 0.005)),
                 key=lambda r: r.x0)
    groups = []
    for r in ink:
        if groups and r.x0 < groups[-1][-1].x1 + 3:
            groups[-1].append(r)
        else:
            groups.append([r])
    for n, g in enumerate(groups, 1):
        b, c = fitz.Rect(), fitz.Rect()
        for r in g:
            if r.width > 10:
                b |= r
            else:
                c |= r
        els[f"barcode {n}"] = b
        els[f"code {n}"] = c
    return {k: fitz.Rect(r.x0 - PAD, r.y0 - PAD, r.x1 + PAD, r.y1 + PAD) for k, r in els.items()}


# Fixed artwork, as a check that the background sits right. Areas wider than
# the element; compared as-is.
ARTWORK = {
    "title (artwork)": fitz.Rect(80, 8, 220, 44),
    # (not the "visit" tags: those are enlarged on purpose, see
    # VISIT_TAG_SCALE in build_rgc_background.py)
    "logo (artwork)": fitz.Rect(26, 10, 72, 46),
}


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    ref = fitz.open(SAMPLE)[0]
    rf = sample_frame(ref)
    out = fitz.open(sys.argv[1])[0]
    frames = [Frame(s["x"], s["y"], True) for s in GEOMETRY["slots"]]
    clips = elements(ref, rf)

    # each clip must hold its element alone: ink clear of the clip's edges
    for name, clip in clips.items():
        a = ink_box(ref, rf, clip)
        if a is None or min(a[0] - clip.x0, a[1] - clip.y0, clip.x1 - a[2], clip.y1 - a[3]) < 0.05:
            sys.exit(f"Checker clip for {name!r} is not clean in the sample: {clip} vs ink {a}")
    clips.update(ARTWORK)
    failures = 0

    ref_bars = bars(ref, rf)
    print("Barcode bars (vector):")
    for i, fr in enumerate(frames):
        b = bars(out, fr)
        if len(ref_bars) != len(b) or not b:
            print(f"  voucher {i + 1}: FAIL — {len(ref_bars)} bars in sample, {len(b)} generated")
            failures += 1
            continue
        dev = max(max(abs(p.x0 - q.x0), abs(p.x1 - q.x1), abs(p.y0 - q.y0), abs(p.y1 - q.y1))
                  for p, q in zip(ref_bars, b))
        ok = dev <= BAR_LIMIT
        failures += not ok
        print(f"  voucher {i + 1}: {len(b)} bars, worst edge {dev:.4f} pt — {'ok' if ok else 'FAIL'}")

    print(f"Element positions (ink bounding box at {DPI} dpi), {len(clips)} elements each:")
    ref_boxes = {name: ink_box(ref, rf, clip) for name, clip in clips.items()}
    for i, fr in enumerate(frames):
        worst_name, worst = None, 0.0
        for name, clip in clips.items():
            a, b = ref_boxes[name], ink_box(out, fr, clip)
            if b is None:
                print(f"  voucher {i + 1}: FAIL — {name} missing")
                failures += 1
                continue
            d = float(np.abs(a - b).max())
            if d > worst:
                worst_name, worst = name, d
            if d > BOX_LIMIT:
                print(f"  voucher {i + 1}: FAIL — {name} off by {d:.3f} pt")
                failures += 1
        print(f"  voucher {i + 1}: worst {worst:.3f} pt ({worst_name or 'all exact'})")

    if failures:
        sys.exit(f"{failures} check(s) failed")
    print("PASS — matches the sample")


if __name__ == "__main__":
    main()
