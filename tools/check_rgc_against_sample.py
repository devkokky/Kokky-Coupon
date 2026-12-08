"""
Checks a generated RGC sheet against the designer's sample, element by
element. Generate a sheet with the sample's own codes and date first:

    node render_rgc.js rgc.json /tmp/rgc-check.pdf
    python3 tools/check_rgc_against_sample.py /tmp/rgc-check.pdf

(rgc.json holds the sample's codes and date; needs `pip install pymupdf numpy`.)

To check the custom-terms layout, draw the printed wording through it and
compare that instead (it must land where the artwork's terms are):

    node -e 'const r=require("./render_rgc");r.generateRgcPdf({vouchers:require("./rgc.json").vouchers,terms:r.RGC_DEFAULT_TERMS,forceTerms:true,outputPdf:"/tmp/rgc-terms.pdf"})'
    python3 tools/check_rgc_against_sample.py /tmp/rgc-terms.pdf

What it checks, on all six vouchers:
  1. every barcode bar edge, read from the vector PDFs (limit 0.02 pt)
  2. the ink bounding box of each element — validity date, the three codes,
     the barcodes and some fixed artwork — rendered at 1200 dpi (limit 0.1 pt,
     i.e. at most a pixel or two of anti-aliasing)
Exits non-zero if anything is outside its limit.
"""

import os
import sys

import fitz
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "assets", "rgc", "RGC Voucher Final v6 A4.pdf")

BAR_LIMIT = 0.02  # pt
BOX_LIMIT = 0.1   # pt
DPI = 1200

# Page coordinates of the first voucher's elements; other vouchers are
# offset by their slot position.
ELEMENTS = {
    "validity date": (169, 252, 180, 330),
    "code 1 (10%)": (88, 138.6, 133, 143.3),
    "code 2 (15%)": (88, 235.1, 133, 239.7),
    "code 3 (20%)": (88, 332.4, 133, 337.0),
    "barcode 1": (69.5, 122.3, 151.5, 138.2),
    "barcode 2": (69.2, 218.6, 151.4, 234.6),
    "barcode 3": (68.8, 315.9, 151.4, 331.9),
    "title (artwork)": (150, 60, 200, 200),
    "terms col 1 line 1 + star": (47.4, 52, 53, 218),
    "terms col 1 line 2 + star": (42.9, 52, 48.5, 218),
    "terms col 2 line 1 + star": (47.4, 216, 53, 341),
    "terms col 2 line 2 + star": (42.9, 216, 48.5, 341),
    "perforations (artwork)": (60, 117, 160, 121.5),
}


def slots(page):
    frames = [d["rect"] for d in page.get_drawings()
              if d.get("color") and abs(d["color"][0] - 0.898) < 0.01 and d["rect"].width > 100]
    return sorted(frames, key=lambda r: (round(r.y0), r.x0))


def bars(page, tile):
    """Every barcode bar inside `tile` as a rect, whether the PDF draws it as
    a rectangle (the sample) or as 4-line subpaths of one big path (Chrome)."""
    out = []
    for d in page.get_drawings():
        f = d.get("fill")
        if not f or max(f) > 0.05 or not tile.intersects(d["rect"]):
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
    out = [r for r in out if r.height > 14 and r.width < 2 and tile.contains(r)]
    return sorted(out, key=lambda r: (round(r.y0), r.x0))


def ink_box(page, rect):
    pix = page.get_pixmap(dpi=DPI, clip=rect, alpha=False)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, 3).min(axis=2)
    ys, xs = np.where(a < 128)
    if not len(xs):
        return None
    sc = DPI / 72
    return np.array([rect.x0 + xs.min() / sc, rect.y0 + ys.min() / sc,
                     rect.x0 + (xs.max() + 1) / sc, rect.y0 + (ys.max() + 1) / sc])


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    ref = fitz.open(SAMPLE)[0]
    out = fitz.open(sys.argv[1])[0]
    ref_tiles = slots(ref)
    first = ref_tiles[0]
    failures = 0

    print("Barcode bars (vector):")
    for i, tile in enumerate(ref_tiles):
        a, b = bars(ref, tile), bars(out, tile)
        if len(a) != len(b) or not a:
            print(f"  voucher {i + 1}: FAIL — {len(a)} bars in sample, {len(b)} generated")
            failures += 1
            continue
        dev = max(max(abs(p.x0 - q.x0), abs(p.x1 - q.x1), abs(p.y0 - q.y0), abs(p.y1 - q.y1))
                  for p, q in zip(a, b))
        ok = dev <= BAR_LIMIT
        failures += not ok
        print(f"  voucher {i + 1}: {len(a)} bars, worst edge {dev:.4f} pt — {'ok' if ok else 'FAIL'}")

    print(f"Element positions (ink bounding box at {DPI} dpi):")
    for i, tile in enumerate(ref_tiles):
        dx, dy = tile.x0 - first.x0, tile.y0 - first.y0
        worst_name, worst = None, 0.0
        for name, (x0, y0, x1, y1) in ELEMENTS.items():
            r = fitz.Rect(x0 + dx, y0 + dy, x1 + dx, y1 + dy)
            a, b = ink_box(ref, r), ink_box(out, r)
            if a is None or b is None:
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
