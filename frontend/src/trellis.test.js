import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";
import { orderTrellisColumns } from "./trellis.js";

const entries = (values) => values.map((value) => [JSON.stringify(value), value]);
const values = (ordered) => ordered.map(([, value]) => value);

test("sorts price bands numerically and keeps unknown values last", () => {
  const columns = entries(["A. 3,000 +", null, "C. 0 < 500", "B. 500 < 3,000", "不明"]);
  assert.deepEqual(values(orderTrellisColumns(columns)), [
    "C. 0 < 500", "B. 500 < 3,000", "A. 3,000 +", null, "不明",
  ]);
  assert.deepEqual(values(orderTrellisColumns(columns, "price_desc")), [
    "A. 3,000 +", "B. 500 < 3,000", "C. 0 < 500", null, "不明",
  ]);
  assert.deepEqual(orderTrellisColumns(columns, "result"), columns);
});

test("preserves non-price labels and ambiguous mixed labels", () => {
  for (const columns of [entries(["B", "A", null]), entries(["A. 100 +", "custom"])]) {
    assert.deepEqual(orderTrellisColumns(columns), columns);
  }
});

test("renders price columns in order even when a size has missing bands", async () => {
  const server = await createServer({
    root: fileURLToPath(new URL("..", import.meta.url)),
    configFile: false,
    esbuild: { jsx: "automatic" },
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true },
    appType: "custom",
  });
  try {
    const { default: AnalysisResult } = await server.ssrLoadModule("/src/AnalysisResult.jsx");
    const rows = [
      ["A. 1,000 +", "large", "X", 10, 0, 0],
      ["C. 0 < 100", "small", "X", 20, 0, 0],
      ["B. 100 < 1,000", "small", "X", 30, 0, 0],
    ];
    const analysis = {
      title: "Test", columns: ["price", "size", "brand", "units", "__trellis_total_row", "__trellis_total_column"],
      rows, row_count: rows.length, truncated: false, sql: "",
      chart: { type: "trellis", x: "price", facet_row: "size", series: "brand", y: "units", y_format: "number", x_order: "price_asc" },
    };
    const html = renderToStaticMarkup(React.createElement(AnalysisResult, { analysis }));
    const header = html.match(/<thead>[\s\S]*?<\/thead>/)[0];
    assert.ok(header.indexOf("C. 0 &lt; 100") < header.indexOf("B. 100 &lt; 1,000"));
    assert.ok(header.indexOf("B. 100 &lt; 1,000") < header.indexOf("A. 1,000 +"));
  } finally {
    await server.close();
  }
});
