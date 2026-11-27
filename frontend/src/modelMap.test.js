import test from "node:test";
import assert from "node:assert/strict";
import { buildModelMap } from "./modelMap.js";

test("groups hierarchical dimensions and keeps all models in their cells", () => {
  const analysis = {
    columns: ["size", "panel", "price", "brand", "model", "units"],
    rows: [
      ["large", "LCD", "low", "A", "A1", 10],
      ["small", "OLED", "high", "B", "B1", null],
      ["large", "OLED", "high", "A", "A1", 2],
      ["large", "LCD", "low", "A", "A2", 0],
      ["large", "LCD", "high", "B", null, 3],
    ],
    chart: { row_dimensions: ["size", "panel"], column_dimensions: ["price", "brand"], model: "model", y: "units" },
  };
  const result = buildModelMap(analysis);
  assert.deepEqual(result.rowLeaves, [["large", "LCD"], ["large", "OLED"], ["small", "OLED"]]);
  assert.deepEqual(result.columnLeaves, [["low", "A"], ["high", "B"], ["high", "A"]]);
  assert.equal(result.rowHeaders[0][0].span, 2);
  assert.equal(result.columnHeaders[0][1].span, 2);
  assert.deepEqual(result.cells.get(JSON.stringify([["large", "LCD"], ["low", "A"]])), [
    { model: "A1", value: 10 }, { model: "A2", value: 0 },
  ]);
  assert.deepEqual(result.cells.get(JSON.stringify([["small", "OLED"], ["high", "B"]])), [{ model: "B1", value: null }]);
  assert.equal(result.cells.has(JSON.stringify([["small", "OLED"], ["low", "A"]])), false);
});

test("keeps the SQL column order when later row groups contain columns missing from earlier ones", () => {
  const result = buildModelMap({
    columns: ["size", "price", "brand", "model"],
    rows: [
      ["65", "C", "SONY", "A1"], ["65", "A", "SONY", "A2"],
      ["55", "D", "SHARP", "B0"], ["55", "D", "SONY", "B1"], ["55", "C", "SONY", "B2"], ["55", "B", "SONY", "B3"], ["55", "A", "SONY", "B4"],
    ],
    chart: { row_dimensions: ["size"], column_dimensions: ["price", "brand"], model: "model", y: null },
  });
  assert.deepEqual(result.columnLeaves, [["D", "SHARP"], ["D", "SONY"], ["C", "SONY"], ["B", "SONY"], ["A", "SONY"]]);
  assert.deepEqual(result.columnHeaders[0].map(({ value, span }) => [value, span]), [["D", 2], ["C", 1], ["B", 1], ["A", 1]]);
});

test("supports a single dimension and model names without values", () => {
  const result = buildModelMap({
    columns: ["area", "brand", "model"],
    rows: [[null, "A", "M1"], ["Asia", "B", "M2"]],
    chart: { row_dimensions: ["area"], column_dimensions: ["brand"], model: "model", y: null },
  });
  assert.deepEqual(result.rowLeaves, [[null], ["Asia"]]);
  assert.deepEqual(result.cells.get(JSON.stringify([[null], ["A"]])), [{ model: "M1", value: null }]);
});
