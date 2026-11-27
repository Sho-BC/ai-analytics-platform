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
  const normalizeBrand = (brand) => typeof brand === "string" ? brand.trim().toLowerCase() : null;
  const brandOrder = chart.brand_order ?? [];
  const order = new Map(brandOrder.map((brand, index) => [normalizeBrand(brand), index]));
  const orderedBrands = [...brands.values()];
  const present = new Set(orderedBrands.map(normalizeBrand));
  orderedBrands.sort((a, b) => (order.get(normalizeBrand(a)) ?? brandOrder.length)
    - (order.get(normalizeBrand(b)) ?? brandOrder.length));
  const missingBrands = brandOrder.filter((brand) => !present.has(normalizeBrand(brand)));
  const bands = [...chart.price_bands];
  if (rows.some((row) => row[bandIndex] === null)) bands.push(null);
  return { brands: orderedBrands, bands, cells, missingBrands };
}
