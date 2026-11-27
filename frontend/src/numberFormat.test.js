import test from "node:test";
import assert from "node:assert/strict";
import { formatInteger, isIntegerColumn } from "./numberFormat.js";

test("rounds positive and negative values to whole numbers without negative zero", () => {
  assert.equal(formatInteger(1687105.942), "1,687,106");
  assert.equal(formatInteger(12.49), "12");
  assert.equal(formatInteger(12.5), "13");
  assert.equal(formatInteger(-12.5), "-13");
  assert.equal(formatInteger(-0.2), "0");
});

test("marks only the columns selected for integer display", () => {
  const analysis = { integer_columns: ["units", "revenue"] };
  assert.equal(isIntegerColumn(analysis, "units"), true);
  assert.equal(isIntegerColumn(analysis, "revenue"), true);
  assert.equal(isIntegerColumn(analysis, "asp"), false);
  assert.equal(isIntegerColumn(analysis, "share_pct"), false);
  assert.equal(isIntegerColumn({}, "units"), false);
});
