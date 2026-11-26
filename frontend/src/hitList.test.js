import test from "node:test";
import assert from "node:assert/strict";
import { buildHitList } from "./hitList.js";

test("groups periods and keeps the same brand color across columns", () => {
  const analysis = {
    columns: ["period", "rank", "brand", "model"],
    rows: [
      ["2026-05", 1, "A", "A1"], ["2026-05", 2, "B", "B1"],
      ["2026-06", 1, "B", "B1"], ["2026-06", 2, "A", "A1"], ["2026-06", 2, "A", "A2"],
    ],
    chart: { hit_periods: [{ period: "2026-05" }, { period: "2026-06" }, { period: "2026-07" }] },
  };
  const result = buildHitList(analysis);
  assert.equal(result.maxRows, 3);
  assert.equal(result.byPeriod.get("2026-05").length, 2);
  assert.equal(result.byPeriod.get("2026-07").length, 0);
  assert.notEqual(result.brandColors.get(JSON.stringify("A")), result.brandColors.get(JSON.stringify("B")));
});

test("keeps periods when there are no rankable models", () => {
  const analysis = {
    columns: ["period", "rank", "brand", "model"],
    rows: [],
    chart: { hit_periods: [{ period: "2026-05", units: 100, value: 10000 }] },
  };
  const result = buildHitList(analysis);
  assert.equal(result.maxRows, 0);
  assert.deepEqual(result.byPeriod.get("2026-05"), []);
});
