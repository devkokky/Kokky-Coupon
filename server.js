const path = require("path");
const fs = require("fs");
const crypto = require("crypto");
const express = require("express");
const multer = require("multer");
const XLSX = require("xlsx");
const {
  generateCouponsPdf,
  generateCouponsHtml,
  buildLayoutCss,
  LAYOUT_KEYS,
  RAW_LAYOUT_KEYS,
  DEFAULT_TERMS,
  normalizeTerms,
} = require("./render_pdf");
const {
  generateRgcHtml,
  generateRgcPdf,
  normalizeRgcTerms,
  RGC_DEFAULT_TERMS,
  PER_PAGE: RGC_PER_PAGE,
} = require("./render_rgc");

const app = express();
// 3001 by default so the v1 generator can keep running on 3000 alongside this.
const port = process.env.PORT || 3001;
const downloadsDir = path.join(__dirname, "downloads");

fs.mkdirSync(downloadsDir, { recursive: true });

/**
 * Generated files are kept so you can regenerate after tweaking the layout
 * without re-uploading. Nothing is deleted on use; instead anything older
 * than MAX_AGE_HOURS is swept away on boot and hourly after that.
 */
const MAX_AGE_HOURS = 24;
function sweepDownloads() {
  const cutoff = Date.now() - MAX_AGE_HOURS * 60 * 60 * 1000;
  let removed = 0;
  try {
    for (const name of fs.readdirSync(downloadsDir)) {
      if (!/^(staging-.*\.upload|preview-.*\.html|coupons-.*\.pdf|rgc-.*\.(pdf|html))$/.test(name)) continue;
      const full = path.join(downloadsDir, name);
      try {
        if (fs.statSync(full).mtimeMs < cutoff) {
          fs.unlinkSync(full);
          removed++;
        }
      } catch (_) {}
    }
  } catch (_) {}
  if (removed) console.log(`Cleaned up ${removed} file(s) older than ${MAX_AGE_HOURS}h.`);
}
sweepDownloads();
setInterval(sweepDownloads, 60 * 60 * 1000).unref();

app.use(express.json({ limit: "40kb" }));

const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: 10 * 1024 * 1024 },
});

function parseCouponCodes(fileBuffer) {
  const workbook = XLSX.read(fileBuffer, { type: "buffer", raw: false });
  const firstSheet = workbook.Sheets[workbook.SheetNames[0]];
  const rows = XLSX.utils.sheet_to_json(firstSheet, { defval: "" });
  if (rows.length === 0) {
    return [];
  }

  // Prefer explicit "Code" column from the header row.
  const headerMap = Object.keys(rows[0]).reduce((acc, key) => {
    acc[key.toLowerCase().trim()] = key;
    return acc;
  }, {});

  const codeHeader = headerMap.code;
  if (codeHeader) {
    const codes = rows
      .map((row) => String(row[codeHeader] || "").trim())
      .filter(Boolean);
    return [...new Set(codes)];
  }

  // Fallback for files without headers: use first non-empty cell per row.
  const matrix = XLSX.utils.sheet_to_json(firstSheet, {
    header: 1,
    blankrows: false,
    defval: "",
  });
  const fallbackCodes = matrix
    .map((row) => {
      if (!Array.isArray(row)) {
        return "";
      }
      const firstNonEmpty = row.find(
        (cell) => String(cell || "").trim().length > 0,
      );
      return String(firstNonEmpty || "").trim();
    })
    .filter(Boolean);

  return [...new Set(fallbackCodes)];
}

/**
 * Collect layout_* form fields into a layout object.
 * Plain numbers get "mm" appended, except for RAW_LAYOUT_KEYS (the font
 * pickers), which are passed through untouched.
 */
function parseLayoutFromBody(body) {
  const layout = {};
  for (const key of LAYOUT_KEYS) {
    const v = body[`layout_${key}`];
    if (v == null || String(v).trim() === "") continue;
    let s = String(v).trim();
    if (/^-?\d+(\.\d+)?$/.test(s) && !RAW_LAYOUT_KEYS.has(key)) {
      s = `${s}mm`;
    }
    layout[key] = s;
  }
  return Object.keys(layout).length ? layout : null;
}

/**
 * Terms are fixed (the artwork's own) unless the "Edit Terms & Conditions"
 * box was ticked. Then customTerms is one bullet per line.
 */
function parseTermsFromBody(body) {
  const on = ["1", "on", "true"].includes(String(body.useCustomTerms || "").toLowerCase());
  return on ? normalizeTerms(body.customTerms) : null;
}

app.use(express.static(path.join(__dirname, "public")));

/** Default wording, used to prefill the terms editor. */
app.get("/api/default-terms", (req, res) => {
  res.json({ terms: DEFAULT_TERMS });
});
app.get("/preview", async (req, res) => {
  try {
    const size = req.query.size || "small";
    // Terms are part of the artwork, so sample data only needs the three
    // fields the generator actually draws.
    const dummyCoupons = [
      {
        code: "044F-BFB9-4B64",
        voucherType: "gift",
        giftValue: "MVR 350",
        validUntil: "2026-02-22",
      },
      {
        code: "TEST12345",
        voucherType: "discount",
        discountText: "15% OFF",
        validUntil: "2026-12-31",
      },
      {
        code: "SAMPLE999",
        voucherType: "gift",
        giftValue: "MVR 1000",
        validUntil: "2026-09-30",
      },
      // Filler so the small grid can be checked at a full 12 per page
      ...["A", "B", "C", "D", "E", "F", "G", "H", "I"].map((code) => ({
        code: `SAMPLE-${code}`,
        voucherType: "discount",
        discountText: "5% OFF",
        validUntil: "2026-06-30",
      })),
    ];

    const html = await generateCouponsHtml({
      coupons: dummyCoupons,
      size,
    });

    res.send(html);
  } catch (error) {
    console.error(error);
    res.status(500).send("Error generating preview");
  }
});

app.use("/downloads", express.static(downloadsDir));

/** POST { layout, size } → CSS text (same rules as PDF) */
app.post("/api/layout-css", (req, res) => {
  try {
    const layout = req.body.layout || null;
    const size = req.body.size || "small";
    const css = buildLayoutCss(layout, size);
    res.type("text/css").send(css || "/* no layout overrides */");
  } catch (e) {
    res.status(500).send("Error building layout CSS");
  }
});

/**
 * Build preview HTML only + stash file buffer on disk for later PDF without re-upload.
 * POST multipart same as /api/generate but no PDF; returns preview URL + stagingId.
 */
app.post("/api/preview-only", upload.single("couponFile"), async (req, res) => {
  try {
    if (!req.file) {
      return res.status(400).json({ error: "Please upload an .xlsx or .csv file." });
    }
    let coupons;
    let size;
    try {
      const built = buildCouponsFromUploadBuffer(req.file.buffer, req.body);
      coupons = built.coupons;
      size = built.size;
    } catch (e) {
      return res.status(400).json({ error: e.message || "Invalid input." });
    }

    const stamp = Date.now();
    const stagingId = crypto.randomBytes(12).toString("hex");
    const stagingPath = path.join(downloadsDir, `staging-${stagingId}.upload`);
    fs.writeFileSync(stagingPath, req.file.buffer);

    const previewFilename = `preview-${stamp}.html`;
    const previewPath = path.join(downloadsDir, previewFilename);
    // No layout baked in — review page applies CSS live, then generate uses layout from form
    const previewHtml = await generateCouponsHtml({
      coupons,
      size,
      layout: null,
      terms: parseTermsFromBody(req.body),
    });
    fs.writeFileSync(previewPath, previewHtml, "utf8");

    return res.json({
      preview: `/downloads/${previewFilename}`,
      stagingId,
      count: coupons.length,
      size,
    });
  } catch (error) {
    console.error(error);
    return res.status(500).json({ error: "Failed to build preview." });
  }
});

/**
 * A coupon only carries the three per-voucher values: the strip text, the
 * date and the code. Terms are shared by the whole batch (parseTermsFromBody).
 */
function buildCouponsFromUploadBuffer(buffer, body) {
  const size = body.size || "small";
  let voucherType = (body.voucherType || "discount").toString().toLowerCase();
  const discountText = (body.discountText || "").trim();
  const giftValue = (body.giftValue || "").trim();
  if (giftValue) voucherType = "gift";
  const validUntil = (body.validUntil || "").trim();

  if (voucherType === "gift" && !giftValue) {
    throw new Error("Gift voucher requires a value (e.g. MVR 350) for the side strip.");
  }
  if (voucherType === "discount" && !discountText) {
    throw new Error("Discount voucher requires discount text (e.g. 20% OFF).");
  }

  const codes = parseCouponCodes(buffer);
  if (codes.length === 0) {
    throw new Error("No coupon codes found in the uploaded file.");
  }

  const coupons = codes.map((code) => {
    if (voucherType === "gift") {
      return { code, voucherType: "gift", giftValue, validUntil };
    }
    return { code, voucherType: "discount", discountText, validUntil };
  });
  return { coupons, size };
}

// Allow generate without file when stagingId is present (after preview-only)
app.post("/api/generate", (req, res, next) => {
  const ct = req.headers["content-type"] || "";
  if (!ct.includes("multipart/form-data")) {
    return res.status(400).json({ error: "Multipart form required." });
  }
  upload.any()(req, res, next);
}, async (req, res) => {
  try {
    let fileBuffer = null;
    const stagingId = (req.body.stagingId || "").trim();
    if (stagingId) {
      const stagingPath = path.join(downloadsDir, `staging-${stagingId}.upload`);
      if (!fs.existsSync(stagingPath)) {
        return res.status(400).json({
          error: "Session expired — please upload the file again or run Preview review again.",
        });
      }
      fileBuffer = fs.readFileSync(stagingPath);
    } else {
      const uploaded = Array.isArray(req.files)
        ? req.files.find((f) => f.fieldname === "couponFile")
        : null;
      if (uploaded) {
        fileBuffer = uploaded.buffer;
      }
    }
    if (!fileBuffer) {
      return res.status(400).json({
        error: "Please upload an .xlsx or .csv file, or open from Preview review with staging.",
      });
    }

    let coupons;
    let size;
    try {
      const built = buildCouponsFromUploadBuffer(fileBuffer, req.body);
      coupons = built.coupons;
      size = built.size;
    } catch (e) {
      return res.status(400).json({ error: e.message || "Invalid input." });
    }

    const stamp = Date.now();
    const filename = `coupons-${stamp}.pdf`;
    const outputPath = path.join(downloadsDir, filename);
    const previewFilename = `preview-${stamp}.html`;
    const previewPath = path.join(downloadsDir, previewFilename);

    const layout = parseLayoutFromBody(req.body);
    const terms = parseTermsFromBody(req.body);

    await generateCouponsPdf({
      coupons,
      size,
      layout,
      terms,
      outputPdf: outputPath,
    });

    // Same HTML as PDF input — lets user review layout before downloading
    const previewHtml = await generateCouponsHtml({ coupons, size, layout, terms });
    fs.writeFileSync(previewPath, previewHtml, "utf8");

    // The staging upload is deliberately KEPT so you can keep nudging the
    // layout and hit Generate again without re-uploading. It is cleared by
    // age instead — see sweepDownloads().

    return res.json({
      file: `/downloads/${filename}`,
      preview: `/downloads/${previewFilename}`,
      count: coupons.length,
    });
  } catch (error) {
    console.error(error);
    // Surface the real reason — "Failed to generate PDF" alone is untraceable.
    const detail = error && error.message ? String(error.message).split("\n")[0] : "";
    const missingBrowser = /Executable doesn't exist|playwright install/i.test(detail);
    return res.status(500).json({
      error: missingBrowser
        ? "Chromium is not installed for Playwright. Run: npx playwright install chromium"
        : `Failed to generate PDF${detail ? ": " + detail : "."}`,
    });
  }
});

/* ---------------------------------------------------------------------------
 * Report Giving Celebration '27 voucher (3-in-1: 10% / 15% / 20% off).
 * Page: /rgc.html. Each voucher needs three codes, one per coupon.
 * ------------------------------------------------------------------------- */

/** Header names accepted for the three coupon columns, after normalising. */
const RGC_COLUMN_NAMES = [
  ["10", "10%", "10off", "code10", "code1", "coupon1", "10percent"],
  ["15", "15%", "15off", "code15", "code2", "coupon2", "15percent"],
  ["20", "20%", "20off", "code20", "code3", "coupon3", "20percent"],
];

/**
 * Codes for the RGC voucher, as [[c10, c15, c20], ...]. Two layouts:
 *  - three columns (10% / 15% / 20%, or Code1 / Code2 / Code3): one row = one voucher
 *  - one code column (or no header): codes taken three at a time, in order
 */
function parseRgcVouchers(fileBuffer) {
  const workbook = XLSX.read(fileBuffer, { type: "buffer", raw: false });
  const sheet = workbook.Sheets[workbook.SheetNames[0]];
  const rows = XLSX.utils.sheet_to_json(sheet, { defval: "" });
  const norm = (k) => String(k).toLowerCase().replace(/[^a-z0-9%]/g, "");
  if (rows.length) {
    const keys = Object.keys(rows[0]);
    const cols = RGC_COLUMN_NAMES.map((names) => keys.find((k) => names.includes(norm(k))));
    if (cols.every(Boolean)) {
      const sets = rows
        .map((row) => cols.map((c) => String(row[c] || "").trim()))
        .filter((set) => set.some(Boolean));
      const incomplete = sets.findIndex((set) => set.some((c) => !c));
      if (incomplete !== -1) {
        throw new Error(`Row ${incomplete + 2} is missing a code — every voucher needs all three.`);
      }
      return sets;
    }
  }
  const codes = parseCouponCodes(fileBuffer);
  if (codes.length % 3 !== 0) {
    throw new Error(
      `Found ${codes.length} codes, which is not a multiple of 3. Each voucher takes three codes (10%, 15%, 20%) — or use three columns named 10%, 15% and 20%.`,
    );
  }
  const sets = [];
  for (let i = 0; i < codes.length; i += 3) sets.push(codes.slice(i, i + 3));
  return sets;
}

function buildRgcVouchers(buffer, body) {
  const validFrom = String(body.validFrom || "").trim();
  const validUntil = String(body.validUntil || "").trim();
  if (!validFrom) throw new Error("Choose the Valid From date.");
  if (!validUntil) throw new Error("Choose the Valid Until date.");
  const iso = /^\d{4}-\d{2}-\d{2}$/;
  if (iso.test(validFrom) && iso.test(validUntil) && validFrom > validUntil) {
    throw new Error("Valid From must be on or before Valid Until.");
  }
  const sets = parseRgcVouchers(buffer);
  if (sets.length === 0) throw new Error("No codes found in the uploaded file.");
  return sets.map((codes) => ({ codes, validFrom, validUntil }));
}

/** Printed RGC wording, used to prefill its terms editor. */
app.get("/api/rgc/default-terms", (req, res) => {
  res.json({ terms: RGC_DEFAULT_TERMS });
});

/** RGC terms stay as printed unless "Edit Terms & Conditions" was ticked. */
function parseRgcTermsFromBody(body) {
  const on = ["1", "on", "true"].includes(String(body.useCustomTerms || "").toLowerCase());
  return on ? normalizeRgcTerms(body.customTerms) : null;
}

/** Sample sheet with the designer's codes, for a quick look. */
app.get("/rgc/preview", async (req, res) => {
  try {
    const voucher = {
      codes: ["044b-6331-4029", "0441-6494-431a", "044f-f632-4c60"],
      validFrom: "2026-12-16",
      validUntil: "2027-01-17",
    };
    res.send(await generateRgcHtml({ vouchers: Array(RGC_PER_PAGE).fill(voucher) }));
  } catch (error) {
    console.error(error);
    res.status(500).send("Error generating preview");
  }
});

app.post("/api/rgc/generate", upload.single("couponFile"), async (req, res) => {
  try {
    if (!req.file) {
      return res.status(400).json({ error: "Please upload an .xlsx or .csv file." });
    }
    let vouchers;
    try {
      vouchers = buildRgcVouchers(req.file.buffer, req.body);
    } catch (e) {
      return res.status(400).json({ error: e.message || "Invalid input." });
    }
    const terms = parseRgcTermsFromBody(req.body);
    const stamp = Date.now();
    const pdfName = `rgc-${stamp}.pdf`;
    const htmlName = `rgc-${stamp}.html`;
    await generateRgcPdf({ vouchers, terms, outputPdf: path.join(downloadsDir, pdfName) });
    fs.writeFileSync(path.join(downloadsDir, htmlName), await generateRgcHtml({ vouchers, terms }), "utf8");
    return res.json({
      file: `/downloads/${pdfName}`,
      preview: `/downloads/${htmlName}`,
      count: vouchers.length,
      pages: Math.ceil(vouchers.length / RGC_PER_PAGE),
      customTerms: !!terms,
    });
  } catch (error) {
    console.error(error);
    const detail = error && error.message ? String(error.message).split("\n")[0] : "";
    if (/too long to fit/.test(detail)) return res.status(400).json({ error: detail });
    return res.status(500).json({ error: `Failed to generate PDF${detail ? ": " + detail : "."}` });
  }
});

app.listen(port, () => {
  console.log(`Kokky voucher generator (candy design) running at http://localhost:${port}`);
});
