import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";
import { buildPriceMap } from "./priceMap.js";

test("groups bands and brands, sorts models by quantity, and retains unclassified models", () => {
  const analysis = {
    columns: ["price_band", "brand", "model", "panel", "asp", "units", "unit_share", "value_share"],
    rows: [
      ["B. 0 < 100", "A", "A1", "LCD", 50, 2, 1, 1],
      ["B. 0 < 100", "A", "A2", "OLED", 60, 10, 5, 6],
      ["A. 100 +", "B", "B1", "LCD", 120, 4, 2, 3],
      [null, "B", "B2", "LCD", null, 0, 0, 0],
    ],
    chart: { price_bands: ["A. 100 +", "B. 0 < 100", "C. 0 < 10"] },
  };
  const result = buildPriceMap(analysis);
  assert.deepEqual(result.brands, ["A", "B"]);
  assert.deepEqual(result.bands, ["A. 100 +", "B. 0 < 100", "C. 0 < 10", null]);
  assert.deepEqual(result.cells.get(JSON.stringify(["B. 0 < 100", "A"])).map((row) => row[2]), ["A2", "A1"]);
  assert.equal(result.cells.get(JSON.stringify([null, "B"]))[0][2], "B2");
});

test("orders specified brands first without filtering the others and reports missing brands", () => {
  const analysis = {
    columns: ["price_band", "brand", "model", "panel", "asp", "units", "unit_share", "value_share"],
    rows: [
      ["A. 100 +", "TOSHIBA", "T1", "LCD", 120, 10.4, 1, 1],
      ["A. 100 +", "OTHER", "O1", "LCD", 120, 5, 1, 1],
      ["B. 0 < 100", "SHARP", "H1", "LCD", 50, 1, 1, 1],
      ["B. 0 < 100", "SONY", "S1", "LCD", 50, 9.6, 1, 1],
      ["B. 0 < 100", "PANASONIC", "P1", "LCD", 50, 2, 1, 1],
      ["B. 0 < 100", null, "N1", "LCD", 50, 2, 1, 1],
    ],
    chart: { price_bands: ["A. 100 +", "B. 0 < 100"], brand_order: ["sony", "PANASONIC", "TOSHIBA", "SHARP", "MISSING"] },
  };
  const result = buildPriceMap(analysis);
  assert.deepEqual(result.brands, ["SONY", "PANASONIC", "TOSHIBA", "SHARP", "OTHER", null]);
  assert.deepEqual(result.missingBrands, ["MISSING"]);
  assert.equal(analysis.rows[0][5], 10.4);
});

test("labels the displayed currency without claiming it is local", async () => {
  const server = await createServer({
    root: fileURLToPath(new URL("..", import.meta.url)),
    configFile: false,
    esbuild: { jsx: "automatic" },
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true },
    appType: "custom",
  });
  try {
    const { default: PriceMap } = await server.ssrLoadModule("/src/PriceMap.jsx");
    const analysis = {
      title: "PriceMap",
      columns: ["price_band", "brand", "model", "panel", "asp", "units", "unit_share", "value_share"],
      rows: [
        ["A. 100 +", "B", "M1", "LCD", 120.25, 10.6, 10.2, 20.3],
        ["A. 100 +", "A", "M2", "LCD", 110.75, 4.4, 5, 6],
      ],
      chart: { price_bands: ["A. 100 +"], price_country: "Japan", price_currency: "USD", context: "米ドル",
        brand_order: ["A", "B", "MISSING"] },
    };
    const html = renderToStaticMarkup(React.createElement(PriceMap, { analysis }));
    assert.match(html, /通貨：USD/);
    assert.match(html, /表示通貨によるモデル平均ASP/);
    assert.doesNotMatch(html, /現地通貨によるモデル平均ASP/);
    assert.ok(html.indexOf('scope="colgroup" colSpan="6">A') < html.indexOf('scope="colgroup" colSpan="6">B'));
    assert.match(html, /120\.25/);
    assert.match(html, />11<\/td>/);
    assert.match(html, /表示結果にありません：MISSING/);
  } finally {
    await server.close();
  }
});

test("price band background color changes without changing the displayed data", async () => {
  const server = await createServer({
    root: fileURLToPath(new URL("..", import.meta.url)),
    configFile: false,
    esbuild: { jsx: "automatic" },
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  try {
    const { default: PriceMap } = await server.ssrLoadModule("/src/PriceMap.jsx");
    const analysis = {
      title: "PriceMap",
      columns: ["price_band", "brand", "model", "panel", "asp", "units", "unit_share", "value_share"],
      rows: [
        ["A. 100 +", "SONY", "A1", "LCD", 120.25, 10.6, 10.2, 20.3],
        ["B. 0 < 100", "SONY", "B1", "OLED", 50.5, 5.4, 5.1, 4.2],
      ],
      chart: { price_bands: ["A. 100 +", "B. 0 < 100"], price_country: "Japan", price_currency: "JPY" },
    };
    const render = (style) => renderToStaticMarkup(React.createElement(PriceMap, { analysis: { ...analysis, style } }));
    const original = render(null);
    const light = render({ price_map_band_color: "#ddeeff" });
    const dark = render({ price_map_band_color: "#142350" });
    assert.doesNotMatch(original, /--price-map-band-color/);
    assert.match(light, /--price-map-band-color:#ddeeff/);
    assert.match(light, /--price-map-band-text-color:#19253e/);
    assert.match(dark, /--price-map-band-color:#142350/);
    assert.match(dark, /--price-map-band-text-color:#fff/);
    for (const html of [original, light, dark]) {
      assert.match(html, /A1/);
      assert.match(html, /B1/);
      assert.match(html, /120\.25/);
      assert.match(html, /10\.2%/);
      assert.match(html, /B\. 0 &lt; 100/);
    }
    assert.deepEqual(analysis.rows[0], ["A. 100 +", "SONY", "A1", "LCD", 120.25, 10.6, 10.2, 20.3]);
  } finally {
    await server.close();
  }
});
