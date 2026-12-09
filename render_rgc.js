/**
 * Kokky "Report Giving Celebration '27" voucher — 3-in-1 discount variant.
 *
 * One voucher (121.13 x 64.49 mm) carries three tear-off coupons, 10%, 15%
 * and 20% off, each with its own code and barcode. Six vouchers per A4,
 * turned 90° on the sheet, exactly as in the designer's sample
 * (assets/rgc/RGC Voucher v7.pdf; the sheet layout is from v6).
 *
 * How it stays exact:
 *  - assets/rgc/bg.svg is the designer's own vector artwork, cut out of the
 *    sample by tools/build_rgc_background.py with only the per-voucher parts
 *    removed (validity date, 3 barcodes, 3 codes).
 *  - assets/rgc/rgc-geometry.json holds every position and size, measured
 *    from the sample by the same tool, in points. This file only reads it.
 *  - Each page is a single SVG in PDF points (595.276 x 841.89), so every
 *    coordinate is the sample's own number — no CSS layout in between.
 *  - Barcodes are Code 128 forced to code set B (the same encoding as the
 *    sample's barcodes), set in DejaVu Sans Mono underneath, centred.
 *
 * Input: [{ codes: [code10, code15, code20], validFrom: "2026-12-16", validUntil: "2027-01-17" }, ...]
 */

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const bwipjs = require("bwip-js");
const { escapeHtml, fontFaceCss } = require("./render_pdf");

const RGC_DIR = path.join(__dirname, "assets", "rgc");
const GEOMETRY = JSON.parse(fs.readFileSync(path.join(RGC_DIR, "rgc-geometry.json"), "utf8"));

/** Coupon order on the voucher, left to right. */
const RGC_DISCOUNTS = ["10%", "15%", "20%"];
const PER_PAGE = GEOMETRY.slots.length; // 6

const n = (v) => Number(v.toFixed(4)); // trim float noise in the markup

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/**
 * "2027-01-17" → "17 Jan 2027", as on the sample. Three-letter months always
 * (the runtime's en-GB format now gives "Sept"), and the date is read as
 * written — no timezone shift. Anything else is printed as typed.
 */
function formatRgcDate(input = "") {
  const s = String(input).trim();
  const m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(s);
  if (m) {
    const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
    const check = new Date(Date.UTC(y, mo - 1, d));
    if (check.getUTCMonth() === mo - 1 && check.getUTCDate() === d) {
      return `${d} ${MONTHS[mo - 1]} ${y}`;
    }
  }
  return s;
}

/**
 * The designer's artwork as an SVG <symbol>, defined once per document and
 * drawn with <use> on every voucher. Its internal ids are prefixed so they
 * can never clash with anything else on the page.
 */
let bgSymbolCache = null;
function backgroundSymbol() {
  if (bgSymbolCache) return bgSymbolCache;
  const svg = fs.readFileSync(path.join(RGC_DIR, "bg.svg"), "utf8");
  const viewBox = /viewBox="([^"]+)"/.exec(svg)[1];
  const inner = svg
    .replace(/^[\s\S]*?<svg[^>]*>/, "")
    .replace(/<\/svg>\s*$/, "")
    .replace(/id="([^"]+)"/g, 'id="rgcbg-$1"')
    .replace(/url\(#([^)]+)\)/g, "url(#rgcbg-$1)")
    .replace(/href="#([^"]+)"/g, 'href="#rgcbg-$1"');
  bgSymbolCache = `<symbol id="rgc-bg" viewBox="${viewBox}">${inner}</symbol>`;
  return bgSymbolCache;
}

/**
 * Code 128, code set B throughout (no switch to set C for digit runs).
 * That is how the sample's barcodes are encoded, so a 14-character code is
 * the same 189 modules long as in the sample. Returns bar/space widths.
 */
function code128Sbs(text) {
  const [sym] = bwipjs.raw({
    bcid: "code128",
    text: String(text),
    newencoder: true,
    suppressc: true,
  });
  return sym.sbs;
}

/**
 * One barcode + code, in landscape voucher coordinates. Drawn upright and
 * rotated -90°, so it reads bottom-to-top like the sample. The module width
 * is the sample's; a code longer than the sample's is narrowed to fit the
 * same length, a shorter one stays at the sample's module width, centred.
 */
function barcodeSvg(code, slot, ink) {
  const sbs = code128Sbs(code);
  const modules = sbs.reduce((a, b) => a + b, 0);
  const sampleModules = 11 * (slot.sampleCode.length + 3) + 2;
  const maxLength = sampleModules * slot.module;
  const module = Math.min(slot.module, maxLength / modules);
  const length = modules * module;

  let x = -length / 2;
  let d = "";
  sbs.forEach((w, i) => {
    const width = w * module;
    if (i % 2 === 0) d += `M${n(x)} 0h${n(width)}v${n(slot.barHeight)}h${n(-width)}z`;
    x += width;
  });

  // The code keeps the sample's size relative to the module width.
  const fontSize = slot.fontSize * (module / slot.module);
  const baseline = slot.barHeight + slot.textGap * (module / slot.module);
  return `
      <g transform="translate(${slot.barsX} ${slot.centerY}) rotate(-90)" fill="${ink}">
        <path d="${d}"/>
        <text class="rgc-code" x="0" y="${n(baseline)}" font-size="${n(fontSize)}" text-anchor="middle">${escapeHtml(code)}</text>
      </g>`;
}

/* ---------------- Terms & Conditions (optional custom wording) ---------- */

/** The printed wording, in reading order: column 1 top-down, then column 2. */
const RGC_DEFAULT_TERMS = GEOMETRY.terms.defaults.slice();
const RGC_MAX_TERMS = 8;
const RGC_MAX_TERM_LENGTH = 300;

/**
 * Custom terms are OPTIONAL. Returns a clean list of bullets, or null to keep
 * the printed terms — also when the list is just the printed wording again,
 * so ticking "edit" and changing nothing leaves the artwork untouched.
 * Accepts an array or a newline-separated string.
 */
function normalizeRgcTerms(terms) {
  if (terms == null) return null;
  const list = Array.isArray(terms) ? terms : String(terms).split(/\r?\n/);
  const clean = list
    .map((t) => String(t || "").replace(/\s+/g, " ").trim().slice(0, RGC_MAX_TERM_LENGTH))
    .filter(Boolean)
    .slice(0, RGC_MAX_TERMS);
  if (!clean.length) return null;
  const same = clean.length === RGC_DEFAULT_TERMS.length && clean.every((t, i) => t === RGC_DEFAULT_TERMS[i]);
  return same ? null : clean;
}

/**
 * Custom terms markup: a white panel over the printed bullets (the heading
 * stays), then one <text> per bullet with the artwork's star. The bullets are
 * split over the two printed columns — the first half in column 1, the rest
 * in column 2 — and laid out (wrapped, shrunk if needed) by layoutRgcTerms()
 * in the page, which knows the real text widths.
 */
function termsSvg(terms) {
  if (!terms) return "";
  const t = GEOMETRY.terms;
  const c = t.cover;
  const split = Math.ceil(terms.length / 2);
  const bullets = terms
    .map((text, i) => {
      const col = i < split ? 0 : 1;
      // The printed star for this column and row; later bullets reuse row 2's.
      const row = Math.min(col === 0 ? i : i - split, 1);
      return `<g class="rgc-term" data-col="${col}"><path class="rgc-star" d="${t.stars[col][row]}" fill="${t.starFill}"/><text font-size="${t.size}" fill="${t.color}">${escapeHtml(text)}</text></g>`;
    })
    .join("");
  return `
      <rect x="${c.x}" y="${c.y}" width="${c.width}" height="${c.height}" fill="#ffffff"/>
      <g class="rgc-terms">${bullets}</g>`;
}

/**
 * Runs in the page. Wraps each custom bullet to its column, one line per
 * <tspan> on the artwork's line pitch, and shrinks every bullet together
 * (font, pitch and star) until the last line clears the card's bottom edge.
 * Never grows; never below 55%.
 */
function layoutRgcTerms(T) {
  const MIN_SCALE = 0.55;
  const STEP = 0.97;
  const NS = "http://www.w3.org/2000/svg";
  const cols = T.columns.map((c) => c.textX);
  const widths = [T.col2StarLeft - 1.5 - cols[0], T.maxRight - cols[1]];

  let overflow = 0;
  document.querySelectorAll(".rgc-terms").forEach((group) => {
    const items = [...group.querySelectorAll(".rgc-term")].map((el) => {
      const text = el.querySelector("text");
      if (!el.dataset.raw) el.dataset.raw = text.textContent;
      return { el, text, col: Number(el.dataset.col), words: el.dataset.raw.split(" ") };
    });

    const place = (scale) => {
      const size = T.size * scale;
      const pitch = T.lineHeight * scale;
      const y = [T.firstBaseline, T.firstBaseline];
      let lastBaseline = T.firstBaseline;
      for (const it of items) {
        const x = cols[it.col];
        it.text.setAttribute("font-size", size);
        it.text.textContent = "";
        const measure = (s) => {
          it.text.textContent = s;
          return it.text.getComputedTextLength();
        };
        const lines = [];
        let line = "";
        for (const w of it.words) {
          const next = line ? line + " " + w : w;
          if (line && measure(next) > widths[it.col]) {
            lines.push(line);
            line = w;
          } else {
            line = next;
          }
        }
        if (line) lines.push(line);
        it.text.textContent = "";
        lines.forEach((l, k) => {
          const ts = document.createElementNS(NS, "tspan");
          ts.setAttribute("x", x);
          ts.setAttribute("y", y[it.col] + k * pitch);
          ts.textContent = l;
          it.text.appendChild(ts);
        });
        const star = it.el.querySelector(".rgc-star");
        star.setAttribute("transform", `translate(${x} ${y[it.col]}) scale(${scale})`);
        lastBaseline = Math.max(lastBaseline, y[it.col] + (lines.length - 1) * pitch);
        y[it.col] += lines.length * pitch;
      }
      return lastBaseline + size * 0.25 <= T.maxBottom; // room for descenders
    };

    let scale = 1;
    let fits = place(scale);
    while (!fits && scale * STEP >= MIN_SCALE) {
      scale *= STEP;
      fits = place(scale);
    }
    if (!fits) overflow++;
  });
  return overflow;
}

function voucherSvg(v, slot, terms) {
  const g = GEOMETRY;
  const val = g.validity;
  const bg = g.background;
  // Portrait tile on the sheet ← landscape voucher turned 90° clockwise.
  const place = `translate(${n(slot.x + g.voucher.height)} ${slot.y}) rotate(90)`;
  const barcodes = v.codes.map((code, i) => barcodeSvg(code, g.barcodes[i], g.ink)).join("");
  return `
    <g class="rgc-voucher" transform="${place}">
      <use href="#rgc-bg" x="${n(bg.x)}" y="${n(bg.y)}" width="${bg.width}" height="${bg.height}"/>
      <text class="rgc-validity" font-size="${val.size}" fill="${val.color}" text-anchor="middle"><tspan x="${val.centerX[0]}" y="${val.baselines[0]}">Valid from ${escapeHtml(formatRgcDate(v.validFrom))}</tspan><tspan x="${val.centerX[1]}" y="${val.baselines[1]}">to ${escapeHtml(formatRgcDate(v.validUntil))}</tspan></text>${termsSvg(terms)}${barcodes}
    </g>`;
}

/** Clean and check the voucher list. Throws with a readable message. */
function normalizeVouchers(vouchers) {
  if (!Array.isArray(vouchers) || vouchers.length === 0) {
    throw new Error("No vouchers provided");
  }
  return vouchers.map((v, i) => {
    const codes = (Array.isArray(v && v.codes) ? v.codes : []).map((c) => String(c || "").trim());
    if (codes.length !== 3 || codes.some((c) => !c)) {
      throw new Error(`Voucher ${i + 1} needs exactly 3 codes (10%, 15%, 20%).`);
    }
    if (codes.some((c) => /[^\x20-\x7e]/.test(c))) {
      throw new Error(`Voucher ${i + 1}: codes may only use plain letters, digits and symbols.`);
    }
    const validFrom = String((v && v.validFrom) || "").trim();
    const validUntil = String((v && v.validUntil) || "").trim();
    if (!validFrom || !validUntil) {
      throw new Error(`Voucher ${i + 1} needs both dates: valid from and valid until.`);
    }
    return { codes, validFrom, validUntil };
  });
}

/**
 * terms: optional custom bullets (array or newline string); null keeps the
 * printed terms. forceTerms draws them even when they equal the printed
 * wording — only used by the check that the custom layout matches the artwork.
 */
async function generateRgcHtml({ vouchers, terms = null, forceTerms = false }) {
  const list = normalizeVouchers(vouchers);
  const g = GEOMETRY;
  let customTerms = normalizeRgcTerms(terms);
  if (!customTerms && forceTerms && terms) customTerms = RGC_DEFAULT_TERMS.slice();

  const pages = [];
  for (let i = 0; i < list.length; i += PER_PAGE) {
    const chunk = list.slice(i, i + PER_PAGE);
    pages.push(`
  <svg class="rgc-page" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${g.page.width} ${g.page.height}">${chunk
      .map((v, j) => voucherSvg(v, g.slots[j], customTerms))
      .join("")}
  </svg>`);
  }

  const fonts =
    fontFaceCss({ fontPath: path.join(__dirname, "assets", "Voucher fonts", "Skynight.otf"), family: "Skynight" }) +
    fontFaceCss({ fontPath: path.join(RGC_DIR, "DejaVuSansMono.ttf"), family: "RGC Mono" });

  return `<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<title>RGC vouchers</title>
<style>
  @page { size: A4; margin: 0; }
  html, body { margin: 0; padding: 0; background: #fff; }
  * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .rgc-page { display: block; width: 210mm; height: 297mm; break-after: page; }
  .rgc-page:last-of-type { break-after: auto; }
  .rgc-validity { font-family: "Skynight"; }
  .rgc-code { font-family: "RGC Mono"; font-kerning: none; }
  .rgc-terms text { font-family: "Skynight"; }
  @media screen {
    body { background: #e5e7eb; padding: 16px 0; }
    .rgc-page { margin: 0 auto 16px; background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,.15); }
  }
  ${fonts}
</style>
</head>
<body>
  <svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>${backgroundSymbol()}</defs></svg>${pages.join("")}${customTerms ? termsScript() : ""}
</body>
</html>`;
}

/** Inline layout pass for custom terms; waits for the embedded fonts. */
function termsScript() {
  const t = GEOMETRY.terms;
  const xs = t.stars[1].flatMap((d) => d.match(/-?\d+\.\d+/g).filter((_, i) => i % 2 === 0).map(Number));
  // Column 1 text must stop short of column 2's star.
  const col2StarLeft = t.columns[1].textX + Math.min(...xs);
  const params = JSON.stringify({ ...t, stars: undefined, defaults: undefined, col2StarLeft });
  return `
<script>
(function () {
  var layout = ${layoutRgcTerms.toString()};
  var run = function () { window.__rgcOverflow = layout(${params}); return window.__rgcOverflow; };
  window.__rgcLayout = run;
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(run);
  else window.addEventListener("load", run);
})();
<\/script>`;
}

/**
 * Chromium on Linux hints fonts by default, which snaps glyph advances to
 * whole pixels. At the codes' 4.6 pt that drifts a 14-character code by up to
 * 1.5 pt (seen on the server, not on a Mac). Hinting off keeps the text
 * positioned exactly as measured from the sample on every platform.
 */
const CHROMIUM_ARGS = ["--font-render-hinting=none"];

async function generateRgcPdf({ vouchers, terms = null, forceTerms = false, outputPdf }) {
  const html = await generateRgcHtml({ vouchers, terms, forceTerms });
  const browser = await chromium.launch({ args: CHROMIUM_ARGS });
  try {
    const page = await browser.newPage();
    await page.setContent(html, { waitUntil: "load" });
    await page.evaluate(() => document.fonts && document.fonts.ready);
    // Idempotent: make sure the custom-terms layout has run before printing.
    const overflow = await page.evaluate(() => (window.__rgcLayout ? window.__rgcLayout() : 0));
    if (overflow) {
      throw new Error("The Terms & Conditions are too long to fit on the voucher, even at the smallest size. Please shorten them.");
    }
    const pdf = await page.pdf({ format: "A4", printBackground: true, preferCSSPageSize: true });
    if (outputPdf) fs.writeFileSync(outputPdf, pdf);
    return pdf;
  } finally {
    await browser.close();
  }
}

async function main() {
  const input = process.argv[2] || "rgc.json";
  const output = process.argv[3] || "rgc-vouchers.pdf";
  const data = JSON.parse(fs.readFileSync(input, "utf8"));
  // Optional: "terms": ["...", "..."] replaces the printed terms.
  await generateRgcPdf({ vouchers: data.vouchers, terms: data.terms || null, outputPdf: output });
  console.log(`Saved: ${output}`);
}

if (require.main === module) {
  main().catch((e) => {
    console.error(e);
    process.exit(1);
  });
}

module.exports = {
  generateRgcHtml,
  generateRgcPdf,
  normalizeVouchers,
  formatRgcDate,
  normalizeRgcTerms,
  RGC_DEFAULT_TERMS,
  CHROMIUM_ARGS,
  code128Sbs,
  RGC_DISCOUNTS,
  PER_PAGE,
  GEOMETRY,
};
