/**
 * RGC voucher tests. Run with `npm test`.
 *
 * These check the renderer against numbers read from the designer's sample.
 * For a full pixel/position comparison of a generated PDF against the sample
 * itself, see tools/check_rgc_against_sample.py.
 */

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs");
const os = require("os");
const path = require("path");

const {
  generateRgcHtml,
  generateRgcPdf,
  normalizeVouchers,
  formatRgcDate,
  normalizeRgcTerms,
  RGC_DEFAULT_TERMS,
  CHROMIUM_ARGS,
  code128Sbs,
  GEOMETRY,
  PER_PAGE,
} = require("../render_rgc");

const fixture = require("./fixtures/rgc-sample-barcodes.json");
const SAMPLE = {
  codes: fixture.barcodes.map((b) => b.code),
  validFrom: "2026-12-16",
  validUntil: "2027-01-17",
};

test("barcodes encode exactly like the sample's (Code 128, set B)", () => {
  for (const { code, sbs } of fixture.barcodes) {
    assert.deepEqual(code128Sbs(code), sbs, code);
  }
});

test("geometry matches the sample's sheet: 6 vouchers of 121.13 x 64.49 mm", () => {
  const mm = (pt) => (pt * 25.4) / 72;
  assert.equal(PER_PAGE, 6);
  assert.equal(GEOMETRY.slots.length, 6);
  assert.equal(mm(GEOMETRY.voucher.width).toFixed(2), "121.13");
  assert.equal(mm(GEOMETRY.voucher.height).toFixed(2), "64.49");
  assert.equal(GEOMETRY.barcodes.length, 3);
  assert.equal(GEOMETRY.validity.font, "Skynight");
});

test("validity reads like the sample, on two lines", async () => {
  const html = await generateRgcHtml({ vouchers: [SAMPLE] });
  assert.match(html, />Valid from 16 Dec 2026<\/tspan>/);
  assert.match(html, />to 17 Jan 2027<\/tspan>/);
  assert.deepEqual(GEOMETRY.validity.lines, ["Valid from 16 Dec 2026", "to 17 Jan 2027"]);
});

test("both dates are required", () => {
  assert.throws(() => normalizeVouchers([{ codes: SAMPLE.codes, validUntil: "2027-01-17" }]), /both dates/);
  assert.throws(() => normalizeVouchers([{ codes: SAMPLE.codes, validFrom: "2026-12-16" }]), /both dates/);
});

test("dates use three-letter months and never shift a day", () => {
  assert.equal(formatRgcDate("2027-01-17"), "17 Jan 2027");
  assert.equal(formatRgcDate("2027-09-30"), "30 Sep 2027");
  assert.equal(formatRgcDate("2027-06-01"), "1 Jun 2027");
  assert.equal(formatRgcDate("2027-02-30"), "2027-02-30"); // not a real date: as typed
  assert.equal(formatRgcDate("end of term"), "end of term");
});

test("codes are printed as given (case kept)", async () => {
  const html = await generateRgcHtml({ vouchers: [SAMPLE] });
  for (const code of SAMPLE.codes) assert.ok(html.includes(`>${code}</text>`), code);
});

test("six vouchers per page; a 7th starts page two", async () => {
  const count = (html, re) => (html.match(re) || []).length;
  const six = await generateRgcHtml({ vouchers: Array(6).fill(SAMPLE) });
  assert.equal(count(six, /class="rgc-page"/g), 1);
  assert.equal(count(six, /class="rgc-voucher"/g), 6);
  const seven = await generateRgcHtml({ vouchers: Array(7).fill(SAMPLE) });
  assert.equal(count(seven, /class="rgc-page"/g), 2);
  assert.equal(count(seven, /class="rgc-voucher"/g), 7);
});

test("artwork is embedded once, however many vouchers", async () => {
  const html = await generateRgcHtml({ vouchers: Array(13).fill(SAMPLE) });
  assert.equal((html.match(/<symbol id="rgc-bg"/g) || []).length, 1);
  assert.equal((html.match(/href="#rgc-bg"/g) || []).length, 13);
});

test("codes are escaped", async () => {
  const html = await generateRgcHtml({
    vouchers: [{ codes: ["<a>", "b&c", "d"], validFrom: "2026-12-16", validUntil: "2027-01-17" }],
  });
  assert.ok(html.includes("&lt;a&gt;") && html.includes("b&amp;c"));
  assert.ok(!html.includes("<a></text>"));
});

test("a longer code is narrowed to fit the sample's barcode length", async () => {
  const long = "ABCDEFGHIJKLMNOPQRSTUVWX"; // 24 chars vs the sample's 14
  const html = await generateRgcHtml({ vouchers: [{ codes: [long, long, long], validFrom: "2026-12-16", validUntil: "2027-01-17" }] });
  const slot = GEOMETRY.barcodes[0];
  const maxLen = (11 * (slot.sampleCode.length + 3) + 2) * slot.module;
  const d = /<path d="(M[^"]+)"/.exec(html.slice(html.indexOf('class="rgc-voucher"')))[1];
  const xs = [...d.matchAll(/M(-?[\d.]+) 0h([\d.]+)/g)].map((m) => [Number(m[1]), Number(m[1]) + Number(m[2])]);
  const length = xs[xs.length - 1][1] - xs[0][0];
  assert.ok(length <= maxLen + 0.01, `${length} > ${maxLen}`);
});

test("terms: printed wording read from the sample", () => {
  assert.equal(RGC_DEFAULT_TERMS.length, 4);
  assert.match(RGC_DEFAULT_TERMS[0], /^One redemption per day, in order:/);
  // the designer wrapped this bullet over two lines; it is one bullet
  assert.equal(RGC_DEFAULT_TERMS[3], "Valid only on regular priced items, not on items already on promotion or are non-discountable.");
  assert.equal(GEOMETRY.terms.stars.length, 2);
  assert.equal(GEOMETRY.terms.stars[0].length, 2);
});

test("terms: unedited or empty wording keeps the printed artwork", async () => {
  assert.equal(normalizeRgcTerms(null), null);
  assert.equal(normalizeRgcTerms(" \n "), null);
  assert.equal(normalizeRgcTerms(RGC_DEFAULT_TERMS.join("\n")), null);
  assert.equal(normalizeRgcTerms(RGC_DEFAULT_TERMS.map((t) => `  ${t}  `)), null);
  const html = await generateRgcHtml({ vouchers: [SAMPLE], terms: RGC_DEFAULT_TERMS });
  assert.ok(!html.includes('class="rgc-terms"'));
  assert.ok(!html.includes("__rgcLayout"));
});

test("terms: custom wording covers the printed bullets and is drawn", async () => {
  const terms = ["First rule & more", "Second", "Third"];
  assert.deepEqual(normalizeRgcTerms("First rule & more\n\nSecond\nThird\n"), terms);
  const html = await generateRgcHtml({ vouchers: Array(2).fill(SAMPLE), terms });
  assert.equal((html.match(/class="rgc-terms"/g) || []).length, 2);
  assert.equal((html.match(/class="rgc-term"/g) || []).length, 6);
  assert.ok(html.includes("First rule &amp; more"));
  // first half in column 1 (2 of 3), rest in column 2
  assert.equal((html.match(/data-col="0"/g) || []).length, 4);
  assert.equal((html.match(/data-col="1"/g) || []).length, 2);
  assert.ok(html.includes("__rgcLayout"));
});

test("terms: at most 8 bullets", () => {
  assert.equal(normalizeRgcTerms(Array.from({ length: 12 }, (_, i) => `t${i}`)).length, 8);
});

async function layOut(terms) {
  const { chromium } = require("playwright");
  const html = await generateRgcHtml({ vouchers: [SAMPLE], terms });
  const browser = await chromium.launch({ args: CHROMIUM_ARGS });
  try {
    const page = await browser.newPage();
    await page.setContent(html, { waitUntil: "load" });
    await page.evaluate(() => document.fonts.ready);
    return await page.evaluate(() => {
      const overflow = window.__rgcLayout();
      const ts = [...document.querySelectorAll(".rgc-terms tspan")];
      return {
        overflow,
        lines: ts.length,
        maxBaseline: Math.max(...ts.map((t) => Number(t.getAttribute("y")))),
        size: Number(document.querySelector(".rgc-terms text").getAttribute("font-size")),
      };
    });
  } finally {
    await browser.close();
  }
}

test("terms: long custom wording wraps and shrinks to stay inside the card", { timeout: 60000 }, async () => {
  const long = "a fairly long sentence of conditions that keeps going ".repeat(4).trim();
  const r = await layOut([`Rule one: ${long}`, "Rule two.", `Rule three: ${long}`]);
  assert.equal(r.overflow, 0);
  assert.ok(r.lines > 3, `wrapped (${r.lines} lines)`);
  assert.ok(r.size < GEOMETRY.terms.size, "shrunk");
  assert.ok(r.maxBaseline + r.size * 0.25 <= GEOMETRY.terms.maxBottom + 1e-6, "inside the card");
});

test("terms: wording that cannot fit is refused, not printed off the card", { timeout: 60000 }, async () => {
  const huge = Array.from({ length: 8 }, (_, i) => `Rule ${i + 1}: ` + "x".repeat(10) + " word".repeat(55));
  const r = await layOut(huge);
  assert.equal(r.overflow, 1);
  await assert.rejects(
    generateRgcPdf({ vouchers: [SAMPLE], terms: huge }),
    /too long to fit/,
  );
});

test("bad input is rejected with a clear message", () => {
  assert.throws(() => normalizeVouchers([]), /No vouchers/);
  assert.throws(() => normalizeVouchers([{ codes: ["a", "b"] }]), /exactly 3 codes/);
  assert.throws(() => normalizeVouchers([{ codes: ["a", "", "c"] }]), /exactly 3 codes/);
  assert.throws(() => normalizeVouchers([{ codes: ["a", "b", "ç"] }]), /plain letters/);
});

test("renders a one-page A4 PDF", { timeout: 60000 }, async () => {
  const out = path.join(os.tmpdir(), `rgc-test-${process.pid}.pdf`);
  try {
    const buf = await generateRgcPdf({ vouchers: Array(6).fill(SAMPLE), outputPdf: out });
    const text = buf.toString("latin1");
    assert.ok(text.startsWith("%PDF-"));
    assert.equal((text.match(/\/Type\s*\/Page[^s]/g) || []).length, 1);
    assert.ok(fs.statSync(out).size > 10000);
  } finally {
    fs.rmSync(out, { force: true });
  }
});
