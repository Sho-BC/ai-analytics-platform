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
      rows: [["A. 100 +", "A", "M1", "LCD", 120, 10, 10, 20]],
      chart: { price_bands: ["A. 100 +"], price_country: "Japan", price_currency: "USD", context: "米ドル" },
    };
    const html = renderToStaticMarkup(React.createElement(PriceMap, { analysis }));
    assert.match(html, /通貨：USD/);
    assert.match(html, /表示通貨によるモデル平均ASP/);
    assert.doesNotMatch(html, /現地通貨によるモデル平均ASP/);
  } finally {
    await server.close();
  }
});
