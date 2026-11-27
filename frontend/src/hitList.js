import { colorAssigner, resolveStyle } from "./chartStyle.js";

const colors = ["#294eb3", "#ac233f", "#08725d", "#74348a", "#995000", "#164f76", "#6b3361", "#625618"];

export function buildHitList(analysis, st = resolveStyle(analysis.style)) {
  const { columns, rows, chart } = analysis;
  const indices = Object.fromEntries(columns.map((name, index) => [name, index]));
  const brands = new Map();
  const byPeriod = new Map(chart.hit_periods.map(({ period }) => [period, []]));
  for (const row of rows) {
    const key = JSON.stringify(row[indices.brand]);
    brands.set(key, row[indices.brand]);
    byPeriod.get(row[indices.period]).push(row);
  }
  const orderedBrands = [...brands].sort((a, b) => String(a[1] ?? "").localeCompare(String(b[1] ?? ""), "ja"));
  const colorFor = colorAssigner(st, { basePalette: colors, fallback: (index) => `hsl(${(index * 137.508) % 360} 65% 30%)` });
  const brandColors = new Map(orderedBrands.map(([key, brand]) => [key, colorFor(brand)]));
  const maxRows = Math.max(0, ...[...byPeriod.values()].map((items) => items.length));
  return { indices, byPeriod, brandColors, maxRows };
}
