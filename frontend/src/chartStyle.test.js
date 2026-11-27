import test from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";
import { colorAssigner, formatNumber, formatPercent, readableText, resolveStyle } from "./chartStyle.js";
import { buildHitList } from "./hitList.js";

test("custom colors match names case-insensitively and do not consume palette slots", () => {
  const st = resolveStyle({ series_colors: { SONY: "#e5484d" } });
  const colorFor = colorAssigner(st, { otherColor: "#b8bcc6", isOther: (name) => name === "Others" });
  assert.equal(colorFor("Sony"), "#e5484d");
  assert.equal(colorFor("LG"), st.palette[0]);
  assert.equal(colorFor("Others"), "#b8bcc6");
  assert.equal(colorFor("SHARP"), st.palette[1]);
});

test("chart-specific default palettes apply only to the default theme", () => {
  const base = ["#111111", "#222222"];
  assert.equal(colorAssigner(resolveStyle(null), { basePalette: base })("A"), "#111111");
  const pastel = resolveStyle({ palette: "pastel" });
  assert.equal(colorAssigner(pastel, { basePalette: base })("A"), pastel.palette[0]);
});

test("decimal settings keep the existing defaults until specified", () => {
  const defaults = resolveStyle({});
  assert.equal(formatPercent(12.345, defaults), "12.3%");
  assert.equal(formatNumber(1234.5, defaults, 2), "1,234.5");
  const st = resolveStyle({ percent_decimals: 2, number_decimals: 0 });
  assert.equal(formatPercent(12.345, st), "12.35%");
  assert.equal(formatNumber(1234.5, st, 2), "1,235");
  const customized = resolveStyle({ font_scale: 5, show_labels: true, legend: "none", height: 600 });
  assert.equal(customized.fontScale, 1);
  assert.equal(customized.showLabels, true);
  assert.equal("legend" in customized, false);
  assert.equal("height" in customized, false);
});

test("hit list brand colors follow user colors and keep text readable", () => {
  const analysis = {
    columns: ["period", "brand"],
    rows: [["2026-01", "SONY"], ["2026-01", "LG"]],
    chart: { hit_periods: [{ period: "2026-01" }] },
    style: { series_colors: { sony: "#f5f5a0" } },
  };
  const { brandColors } = buildHitList(analysis);
  assert.equal(brandColors.get(JSON.stringify("SONY")), "#f5f5a0");
  assert.equal(brandColors.get(JSON.stringify("LG")), "#294eb3");
  assert.equal(readableText("#f5f5a0"), "#19253e");
  assert.equal(readableText("#00ff00"), "#19253e");
  assert.equal(readableText("#ffffff"), "#19253e");
  assert.equal(readableText("#294eb3"), "#fff");
  assert.equal(readableText("#000000"), "#fff");
  for (const background of ["#f5f5a0", "#00ff00", "#ffffff", "#294eb3", "#000000"]) {
    const foreground = readableText(background);
    const luminance = (hex) => {
      const normalized = hex === "#fff" ? "#ffffff" : hex;
      const [r, g, b] = normalized.slice(1).match(/.{2}/g).map((part) => parseInt(part, 16) / 255)
        .map((value) => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const bg = luminance(background);
    const fg = luminance(foreground);
    assert.ok((Math.max(bg, fg) + 0.05) / (Math.min(bg, fg) + 0.05) >= 4.5);
  }
});

test("single-series bars apply category-specific colors without changing other bars", async () => {
  const server = await createServer({
    root: fileURLToPath(new URL("..", import.meta.url)),
    configFile: false,
    esbuild: { jsx: "automatic" },
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
    ssr: { noExternal: ["recharts"] },
    plugins: [{
      name: "test-recharts",
      enforce: "pre",
      resolveId(id) { return id === "recharts" ? "\0test-recharts" : null; },
      load(id) {
        if (id !== "\0test-recharts") return null;
        return `
          import React from "react";
          const container = ({children}) => React.createElement("div", null, children);
          const empty = () => null;
          export const Bar = ({children, name, fill}) => React.createElement("div", {"data-bar": name, "data-fill": fill}, children);
          export const Cell = ({fill}) => React.createElement("span", {"data-cell-fill": fill});
          export const BarChart = container, LineChart = container, PieChart = container, ResponsiveContainer = container;
          export const CartesianGrid = empty, LabelList = empty, Legend = empty, Line = empty, Pie = empty, Tooltip = empty, XAxis = empty, YAxis = empty;
        `;
      },
    }],
  });
  try {
    const { default: AnalysisResult } = await server.ssrLoadModule("/src/AnalysisResult.jsx");
    const analysis = {
      title: "Brand sales", columns: ["brand", "units"],
      rows: [["SONY", 100], ["LG", 80], ["SHARP", 60]],
      chart: { type: "bar", x: "brand", y: "units", series: null, y_format: "number" },
      style: { series_colors: { sony: "#e5484d", LG: "#30a46c" } },
      integer_columns: ["units"], row_count: 3, truncated: false, sql: "SELECT 1",
    };
    const html = renderToStaticMarkup(React.createElement(AnalysisResult, { analysis }));
    assert.match(html, /data-cell-fill="#e5484d"/);
    assert.match(html, /data-cell-fill="#30a46c"/);
    assert.match(html, /data-cell-fill="#3d5afe"/);
    const defaults = renderToStaticMarkup(React.createElement(AnalysisResult, { analysis: { ...analysis, style: null } }));
    assert.doesNotMatch(defaults, /data-cell-fill=/);
    const pastel = renderToStaticMarkup(React.createElement(AnalysisResult, {
      analysis: { ...analysis, style: { ...analysis.style, palette: "pastel" } },
    }));
    assert.match(pastel, /data-cell-fill="#8fb8f0"/);
    const stacked = renderToStaticMarkup(React.createElement(AnalysisResult, {
      analysis: {
        ...analysis,
        columns: ["month", "brand", "units"],
        rows: [["2026-09", "SONY", 100], ["2026-09", "LG", 80]],
        chart: { type: "stacked_bar", x: "month", y: "units", series: "brand", y_format: "number" },
      },
    }));
    assert.match(stacked, /data-bar="SONY" data-fill="#e5484d"/);
    assert.match(stacked, /data-bar="LG" data-fill="#30a46c"/);
    assert.doesNotMatch(stacked, /data-cell-fill=/);
  } finally {
    await server.close();
  }
});
