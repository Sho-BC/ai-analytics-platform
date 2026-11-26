const priceBand = /^\s*[A-Za-z]+\.\s*(\d[\d,]*(?:\.\d+)?)\s*(\+|<)\s*(\d[\d,]*(?:\.\d+)?)?\s*$/;
const unknownLabels = new Set(["", "n/a", "n.a.", "unknown", "others", "other", "不明", "その他"]);

function priceLowerBound(value) {
  if (typeof value !== "string") return null;
  const match = value.match(priceBand);
  if (!match) return null;
  const lower = Number(match[1].replaceAll(",", ""));
  const upper = match[3] === undefined ? null : Number(match[3].replaceAll(",", ""));
  if (!Number.isFinite(lower) || (upper !== null && (!Number.isFinite(upper) || upper <= lower))) return null;
  if ((match[2] === "+") !== (upper === null)) return null;
  return lower;
}

export function orderTrellisColumns(columns, order) {
  if (order === "result") return columns;
  const bounds = columns.map(([, value]) => priceLowerBound(value));
  if (!bounds.some((bound) => bound !== null)) return columns;
  if (!order && columns.some(([, value], index) =>
    bounds[index] === null && value != null
      && (typeof value !== "string" || !unknownLabels.has(value.trim().toLowerCase()))
  )) return columns;
  const direction = order === "price_desc" ? -1 : 1;
  return columns.map((entry, index) => ({ entry, bound: bounds[index] }))
    .sort((a, b) => {
      if (a.bound === null) return b.bound === null ? 0 : 1;
      if (b.bound === null) return -1;
      return direction * (a.bound - b.bound);
    })
    .map(({ entry }) => entry);
}
