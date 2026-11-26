import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { feature } from "topojson-client";
import { buildWorldMap, countryCoordinates, meanCoordinates } from "./worldMap.js";

const atlas = createRequire(import.meta.url)("world-atlas/countries-110m.json");
const countries = feature(atlas, atlas.objects.countries).features;

test("resolves sample country names without guessing unknown locations", () => {
  for (const name of [
    "Australia", "Austria", "Belgium", "Canada", "Czech Republic", "France", "Germany",
    "Great Britain", "Hong Kong", "Hungary", "India", "Indonesia", "Italy", "Japan",
    "Mainland China", "Malaysia", "Mexico", "Netherlands", "New Zealand", "Spain",
    "Sweden", "Switzerland", "Taiwan", "Thailand", "USA", "Vietnam",
  ]) {
    assert.ok(countryCoordinates(countries, name), name);
  }
  assert.equal(countryCoordinates(countries, "Unknown region"), null);
});

test("averages geographic positions across the date line", () => {
  const [longitude, latitude] = meanCoordinates([[179, 0], [-179, 0]]);
  assert.ok(Math.abs(longitude) > 179);
  assert.equal(latitude, 0);
  assert.equal(meanCoordinates([[0, 0], [180, 0]]), null);
});

test("groups repeated regional totals once and retains missing locations and slices", () => {
  const data = buildWorldMap({
    columns: ["area", "location", "brand", "total", "amount"],
    rows: [
      ["Asia", "Japan", "A", 100, 30], ["Asia", "Japan", "B", 100, 20],
      ["Asia", "Mainland China", "A", 100, 30], ["Asia", "Mainland China", "B", 100, 20],
      ["Asia", "Unknown region", "A", 100, 30], ["Asia", "Unknown region", "B", 100, 20],
      ["Other", "Unknown region", "A", 0, 0],
    ],
    chart: { x: "area", location: "location", y: "total", series: "brand", slice: "amount", map_mode: "pie" },
  }, countries);
  assert.equal(data.items.length, 2);
  assert.equal(data.items[0].total, 100);
  assert.equal([...data.items[0].pieces.values()].reduce((a, b) => a + b, 0), 50);
  assert.deepEqual(data.items[0].unknown, ["Unknown region"]);
  assert.ok(data.items[0].position);
  assert.equal(data.items[1].position, null);
  assert.equal(data.items[1].total, 0);
});
