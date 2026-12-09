# Kokky Voucher Generator - New

A standalone copy of the original coupon generator, restyled to the Kokky rebrand. 
xlsx/csv import, gift and discount vouchers, Code 128 barcodes, two
print sizes, the live HTML review page, and the CLI path all work as before.

Runs on **port 3001** by default so it can sit alongside the original
generator on port 3000.

## Running it

```bash
cd coupon-gen-v2
npm install          # only needed if node_modules is missing
npm start            # http://localhost:3001
```

Playwright's Chromium is shared with the v1 project, so if v1 already works
there is nothing extra to install. If it complains, run
`npx playwright install chromium`.

CLI, same as before:

```bash
node render_pdf.js coupons.json output.pdf
```

## The artwork is untouched

`assets/bg.png` is the supplied Illustrator PDF rendered at 600dpi and cropped
to its bounding box. **Nothing has been painted out or redrawn.** Every fixed
element is exactly as designed:

| Part of `bg.png` (never changes) | Generated on top |
|---|---|
| Candy pattern, red strip, dashed cut line | Gift value / discount text (rotated on the strip) |
| White card and its navy outline | Validity date (inside the yellow bar) |
| Kokky logo | Barcode |
| "Gift Voucher" title | Human-readable code |
| **Terms & Conditions — heading and bullets 1–3** | 4th T&C bullet (discount / promotion rule) |
| Yellow bar | |

The 4th bullet ("The discount applies to regular priced items and items which
are not a part of an on-going promotion") is drawn on top in Skynight, using
`assets/tc-star.png` — the star cropped from the artwork — so it matches the
printed bullets. It appears on every voucher. Its wording is `TC_EXTRA_TEXT` in
`render_pdf.js`; position/size are the `--tc-*` variables in `template.html`.

### Editing the terms (optional)

By default the terms are exactly as printed. To change them for a batch, tick
**Edit Terms & Conditions** on the form: a box opens, prefilled with the
current wording (all four bullets), one bullet per line. When it is on:

- a white panel (`.tc-cover`) covers the printed bullets — the yellow heading
  stays — and your lines are drawn in Skynight with the artwork's star, at the
  same position and line pitch as the originals
- up to 8 bullets; a long list shrinks (to the usual 55% floor) so it always
  ends above the barcode
- **Reset to default wording** refills the box; unticking goes back to the
  printed artwork

The setting carries over to the review page. From the CLI, add a `terms`
array to the JSON (omit it to keep the printed terms):

```json
{ "terms": ["First bullet", "Second bullet"], "coupons": [ ... ] }
```

The default wording lives in `DEFAULT_TERMS` in `render_pdf.js`. To change
the *printed* default permanently, edit the Illustrator file and rebuild
`bg.png` (see below).

**Both voucher types show the same "Gift Voucher" title** — it is part of the
artwork. The only difference between them is the red strip: gift vouchers show
the value (`MVR 350`), discount vouchers show the discount text (`20% OFF`).

## How the layout works

The old template used a three-column mm-based grid. This one anchors every
element **absolutely, in percentages of the coupon box**. The artwork has a
locked aspect ratio of 2.2217 (197.23 × 88.77 mm), so the same percentages are
correct at any print size — `small` and `large` differ only in the value of
`--cw`, the coupon width. Font sizes are `calc(var(--cw) * fraction)` and scale
with it.

All anchors live in one `:root` block at the top of `template.html`:

| Variable | Value | What it pins |
|---|---|---|
| `--strip-w` | 17.5% | Red strip width |
| `--bar-l` … `--bar-b` | 30.50–53.73%, 62.71–70.14% | Yellow bar (validity date) |
| `--barcode-l` … `--barcode-b` | 59.42–90%, 71–80.5% | Barcode block (below the 4th T&C bullet) |
| `--fs-strip` | 0.0400 | Strip value size (7.89mm at large) |
| `--fs-validity` | 0.0170 | Validity date size (3.35mm at large) |
| `--fs-code` | 0.0150 | Code size (2.96mm at large) |
| `--stroke-strip` | 0.0045 | Navy outline on the strip value (0.89mm at large) |

### Strip value styling

White fill with a chunky navy outline, matching the Kokky logo's lettering.
`paint-order: stroke fill` keeps the stroke behind the fill, so the white stays
at full weight and the outline grows outwards rather than eating into the
letterforms. Thickness is adjustable via `stripStrokeWidth`.

### Auto-fit

`autoFitText()` in `render_pdf.js` is inlined into every generated page and
runs once the embedded fonts are ready. It shrinks — never grows — any text
that would spill out of its box, down to a floor of 55%:

- validity date vs the yellow bar
- rotated strip value vs the strip length
- code vs the barcode width

If something hits the 55% floor it is genuinely too long and should be
shortened by hand.

### Date format

Validity renders as `22 Feb 2026`, not `February 22, 2026`. The yellow bar is
only 23.2% of the coupon width; the long form forces the type down to ~2.7mm
at print size where the short form sits comfortably at ~3.4mm. Change `month`
to `"long"` in `formatDisplayDate` if you prefer the full name.

## Sizes

| Size | Coupon | Per A4 page |
|---|---|---|
| `small` | 100 × 45.02 mm | 12 (2 × 6) |
| `large` | 197.23 × 88.77 mm | 3 |

## Fonts

- **Bestime** (`assets/Voucher fonts/Bestime.ttf`) — the artwork's display font
- **Skynight** (`assets/Voucher fonts/Skynight.otf`) — the artwork's body font

Both are embedded in every generated page, so either can be chosen for any of
the three generated elements via the font pickers. Only names in
`FONT_FAMILIES` are ever emitted into CSS — anything else is ignored, so a
malformed value cannot break the stylesheet.

## Micro-adjustments

15 controls, grouped by element. They appear as **number-only boxes** on the
main form, and on the review page as a **slider paired with a number box** so
you can either drag roughly or type an exact value — the two stay in sync.
Distances are mm; negative moves up or left. Blank means "use the default".

**Gift value / discount text (red strip)**

| Key | Default | Effect |
|-----|---------|--------|
| `stripShiftVertical` | 0 | Move along the strip |
| `stripShiftHorizontal` | 0 | Move across the strip |
| `stripFontSize` | 7.89mm | Text size |
| `stripStrokeWidth` | 0.89mm | Navy outline thickness |
| `stripFontFamily` | Bestime | Font |

**Validity date (yellow bar)**

| Key | Default | Effect |
|-----|---------|--------|
| `validityShiftDown` | 0 | Move up / down |
| `validityShiftHorizontal` | 0 | Move left / right |
| `validityFontSize` | 3.35mm | Text size |
| `validityFontFamily` | Bestime | Font |

**Barcode & code**

| Key | Default | Effect |
|-----|---------|--------|
| `barcodeShiftDown` | 0 | Move up / down |
| `barcodeShiftHorizontal` | 0 | Move left / right |
| `barcodeWidth` | 60.3mm | Barcode width |
| `barcodeHeight` | auto | Barcode height (opts the bar out of flex stretch; above ~5mm on large it will overlap the 4th T&C bullet) |
| `codeFontSize` | 2.96mm | Code text size |
| `codeFontFamily` | Skynight | Code font |

Defaults shown are at `large`; they scale proportionally at `small`.

`LAYOUT_KEYS` in `render_pdf.js` is the single source of truth — the fields in
`public/index.html` and the controls in `public/review.html` must stay in sync
with it. `RAW_LAYOUT_KEYS` marks the values that are passed through without
`mm` being appended (currently the three font pickers).

They also work from the CLI:

```json
{
  "size": "large",
  "layout": { "stripStrokeWidth": "1.2mm", "barcodeHeight": "12mm", "codeFontFamily": "Bestime" },
  "coupons": [ ... ]
}
```

## Regenerating the background

If the artwork changes, re-export it to PDF and rebuild `assets/bg.png`:

```bash
pdftoppm -r 600 -png "gift voucher_print_new.pdf" out
# then crop to the non-white bounding box and save as assets/bg.png
```

Keep the 2.2217 aspect ratio, or update `SIZES` in `render_pdf.js` to match.
If elements move within the design, re-measure and update the `:root` anchors.

## Known cosmetic difference

Strip text reads bottom-to-top. Swap `rotate(-90deg)` to `rotate(90deg)` in
`.strip-text` for top-to-bottom.

---

# Report Giving Celebration '27 voucher (3-in-1)

A second variant: one voucher (121.13 × 64.49 mm) with three tear-off
coupons, **10%, 15% and 20% off**, each with its own code and barcode. Six
vouchers per A4, turned 90° on the sheet. The voucher is exactly the
designer's `assets/rgc/RGC Voucher v7.pdf`; the sheet layout (positions of the
six) is from the earlier `RGC Voucher Final v6 A4.pdf`.

Open **http://localhost:3001/rgc.html** (linked from the main page), pick the
Valid From and Valid Until dates, upload the codes and press **Generate PDF**. **See sample
sheet** shows the designer's codes and dates.

## Code file

Either layout works (`.xlsx` or `.csv`):

| Layout | Meaning |
|---|---|
| Three columns `10%`, `15%`, `20%` (or `Code1`/`Code2`/`Code3`) | one row = one voucher |
| One `Code` column (or no header) | codes used three at a time, in order: 1st → 10%, 2nd → 15%, 3rd → 20%, 4th starts the next voucher. The count must be a multiple of 3. |

Codes are printed exactly as given (case kept). From the CLI:

```bash
node render_rgc.js rgc.json rgc-vouchers.pdf
```

```json
{ "vouchers": [ { "codes": ["044b-6331-4029", "0441-6494-431a", "044f-f632-4c60"], "validFrom": "2026-12-16", "validUntil": "2027-01-17" } ] }
```

## Editing the terms (optional)

The terms are printed as designed. To change them for a batch, tick **Edit
Terms & Conditions** on the page: the box prefills with the printed wording,
one bullet per line (up to 8). **Reset to printed wording** refills it.

When the wording is changed, a white panel covers the printed bullets (the
"Terms & Conditions" heading stays) and the new bullets are drawn in the same
Skynight size, colour, line pitch and two columns, with the artwork's own
star bullets — the first half of the bullets in the left column, the rest on
the right. Long wording wraps within its column, and if it still runs past
the card everything shrinks together (down to 55%). If even that is not
enough, generating stops with "too long to fit" rather than printing off the
card. Ticking the box and changing nothing keeps the printed artwork.

The custom layout is checked against the artwork: drawing the printed wording
through it lands every line and star within 0.06 pt of the printed ones (see
`tools/check_rgc_against_sample.py`). From the CLI, add `"terms": [...]` to
the JSON.

## What is generated, and what is artwork

| Fixed (the designer's vector artwork, `assets/rgc/bg.svg`) | Generated per voucher |
|---|---|
| Pattern, card, logo, title, coupons, 10/15/20% art, "1st/2nd/3rd visit" tags, perforations, terms, the grey cut frame | "Valid from 16 Dec 2026" / "to 17 Jan 2027" — two centred lines, Skynight 6.731 pt, `#092d4c` |
| | 3 × Code 128 barcode + code — DejaVu Sans Mono |
| | Custom terms, only when edited (see above) |

`bg.svg` is cut straight out of the sample by `tools/build_rgc_background.py`:
the voucher, with only the date text and the barcode marks deleted, text as
outlines. The date baselines are read from the drawn ink (Illustrator draws
the second line 0.075 pt below its reported origin). The same tool measures every position
and size from the PDF into `assets/rgc/rgc-geometry.json` — `render_rgc.js`
has no hand-typed coordinates. Each page is one SVG in PDF points, so those
numbers land on the page unchanged.

Barcodes match the sample's encoding exactly: Code 128 kept in code set B
(bwip-js `newencoder` + `suppressc`), so a 14-character code is 189 modules,
like the sample. Each coupon keeps the sample's own module width (they differ
very slightly — 0.4277 / 0.4290 / 0.4310 pt — as the designer placed them). A
longer code is narrowed to fit the same length; a shorter one stays at that
width, centred. The date always uses three-letter months (`30 Sep 2027`,
never `Sept`).

## Tests

```bash
npm test
```

Checks the barcodes bar-for-bar against widths read from the sample
(`test/fixtures/rgc-sample-barcodes.json`), the sheet geometry, dates,
escaping, paging (6 per page) and that a PDF renders.

For a full comparison of a generated sheet against the sample itself:

```bash
pip install pymupdf numpy
node render_rgc.js rgc.json /tmp/rgc-check.pdf
python3 tools/check_rgc_against_sample.py /tmp/rgc-check.pdf
```

It compares every barcode bar edge (vector, limit 0.02 pt) and the ink box of
each element on all six vouchers at 2400 dpi, edges read to a fraction of a
pixel (limit 0.1 pt). The sample is a single landscape voucher, so each
voucher on the sheet is compared in its own coordinates. Current result: bars
within 0.01 pt, every element within 0.06 pt (0.02 mm), for both the printed
and the custom-terms layout.

## New sample from the designer

Put the new PDF in `assets/rgc/`, point `SAMPLE` at it in
`tools/build_rgc_background.py` (and in `tools/check_rgc_against_sample.py`),
update `SAMPLE_CODES` in
`tools/build_rgc_background.py` if the codes on it changed, then:

```bash
pip install pymupdf fonttools numpy
python3 tools/build_rgc_background.py
```

`assets/rgc/DejaVuSansMono.ttf` is the code font used on the sample (the
default of common barcode tools); its licence is `assets/rgc/LICENSE_DEJAVU`.
