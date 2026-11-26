import { geoCentroid } from "d3-geo";

const aliases = new Map([
  ["usa", "United States of America"],
  ["united states", "United States of America"],
  ["great britain", "United Kingdom"],
  ["uk", "United Kingdom"],
  ["mainland china", "China"],
  ["czech republic", "Czechia"],
]);

const coordinates = new Map([
  ["hong kong", [114.1694, 22.3193]],
  ["france", [2.2137, 46.2276]],
]);

function normalize(value) {
  return String(value).trim().toLowerCase().replace(/\s+/g, " ");
}

export function countryCoordinates(features, name) {
  if (name === null || name === undefined || !String(name).trim()) return null;
  const key = normalize(name);
  if (coordinates.has(key)) return coordinates.get(key);
  const target = normalize(aliases.get(key) ?? name);
  const feature = features.find((item) => normalize(item.properties.name) === target);
  if (!feature) return null;
  const point = geoCentroid(feature);
  return point.every(Number.isFinite) ? point : null;
}

export function meanCoordinates(points) {
  if (!points.length) return null;
  let x = 0, y = 0, z = 0;
  for (const [longitude, latitude] of points) {
    const lon = longitude * Math.PI / 180;
    const lat = latitude * Math.PI / 180;
    x += Math.cos(lat) * Math.cos(lon);
    y += Math.cos(lat) * Math.sin(lon);
    z += Math.sin(lat);
  }
  if (Math.hypot(x, y, z) < 1e-10) return null;
  return [Math.atan2(y, x) * 180 / Math.PI, Math.atan2(z, Math.hypot(x, y)) * 180 / Math.PI];
}

export function buildWorldMap(analysis, features) {
  const { columns, rows, chart } = analysis;
  const x = columns.indexOf(chart.x);
  const location = columns.indexOf(chart.location);
  const y = columns.indexOf(chart.y);
  const series = columns.indexOf(chart.series);
  const slice = columns.indexOf(chart.slice);
  const groups = new Map();
  const seriesNames = new Map();
  for (const row of rows) {
    const key = JSON.stringify(row[x]);
    if (!groups.has(key)) groups.set(key, { key, name: row[x], total: row[y], locations: new Map(), pieces: new Map() });
    const group = groups.get(key);
    const place = row[location];
    group.locations.set(JSON.stringify(place), place);
    if (chart.map_mode === "pie") {
      const partKey = JSON.stringify(row[series]);
      seriesNames.set(partKey, row[series]);
      group.pieces.set(partKey, row[slice]);
    }
  }
  const items = [...groups.values()].map((group) => {
    const points = [];
    const unknown = [];
    for (const place of group.locations.values()) {
      const point = countryCoordinates(features, place);
      if (point) points.push(point);
      else unknown.push(place);
    }
    return { ...group, position: meanCoordinates(points), unknown };
  });
  return { items, seriesNames: [...seriesNames] };
}
