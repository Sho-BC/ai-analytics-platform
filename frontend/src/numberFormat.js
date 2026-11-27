const integerFormat = new Intl.NumberFormat("ja-JP", { maximumFractionDigits: 0 });

export function formatInteger(value) {
  return integerFormat.format(Math.abs(value) < 0.5 ? 0 : value);
}

export function isIntegerColumn(analysis, column) {
  return Boolean(column && analysis.integer_columns?.includes(column));
}
