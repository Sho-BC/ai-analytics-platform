export function buildPriceMap(analysis) {
  const { columns, rows, chart } = analysis;
  const index = (name) => columns.indexOf(name);
  const brandIndex = index("brand");
  const bandIndex = index("price_band");
  const unitIndex = index("units");
  const brands = new Map();
  const cells = new Map();
  for (const row of rows) {
    const brand = row[brandIndex];
    const band = row[bandIndex];
    brands.set(JSON.stringify(brand), brand);
    const key = JSON.stringify([band, brand]);
    if (!cells.has(key)) cells.set(key, []);
    cells.get(key).push(row);
  }
  for (const cell of cells.values()) {
    cell.sort((a, b) => {
      if (a[unitIndex] === null) return b[unitIndex] === null ? 0 : 1;
      if (b[unitIndex] === null) return -1;
      return b[unitIndex] - a[unitIndex];
    });
  }
  const bands = [...chart.price_bands];
  if (rows.some((row) => row[bandIndex] === null)) bands.push(null);
  return { brands: [...brands.values()], bands, cells };
}
