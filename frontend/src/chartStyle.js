export const palettes = {
  default: [
    "#3d5afe", "#00a3a3", "#f59e0b", "#e5484d", "#8e4ec6", "#30a46c", "#0091ff", "#f76b15",
    "#d6409f", "#6e56cf", "#12a594", "#ad7f58", "#5b5bd6", "#e54666", "#46a758", "#978365",
    "#0d74ce", "#c2298a",
  ],
  vivid: [
    "#2962ff", "#ff1744", "#00c853", "#ffab00", "#d500f9", "#00b8d4", "#ff6d00", "#c51162",
    "#64dd17", "#304ffe", "#00bfa5", "#aa00ff",
  ],
  muted: [
    "#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7",
    "#9c755f", "#7f7f7f",
  ],
  pastel: [
    "#8fb8f0", "#f7a8a8", "#9fdcb8", "#ffd58a", "#c9b3ec", "#8fdbe0", "#ffb98a", "#f0b3d6",
    "#c4dc8f", "#b8c0e8",
  ],
  monochrome: ["#0b3d91", "#3d7fe0", "#1f5fbf", "#9bbff5", "#5b8fd8", "#c6dbfa", "#2b4a7a", "#7fa8e8"],
  colorblind: ["#0072b2", "#e69f00", "#009e73", "#cc79a7", "#56b4e9", "#d55e00", "#f0e442", "#000000"],
};

const formatters = new Map();

function numberFormatter(minimum, maximum) {
  const key = `${minimum}:${maximum}`;
  if (!formatters.has(key)) {
    formatters.set(key, new Intl.NumberFormat("ja-JP", { minimumFractionDigits: minimum, maximumFractionDigits: maximum }));
  }
  return formatters.get(key);
}

export function hexToRgb(color) {
  const match = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(color ?? "");
  return match ? match.slice(1).map((part) => parseInt(part, 16)) : null;
}

// Pick dark or white text so labels stay readable on user-chosen colors.
export function readableText(color) {
  const rgb = hexToRgb(color);
  if (!rgb) return "#fff";
  const luminance = (channels) => channels
    .map((part) => {
      const value = part / 255;
      return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    })
    .reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
  const background = luminance(rgb);
  const contrast = (foreground) => (Math.max(background, foreground) + 0.05) / (Math.min(background, foreground) + 0.05);
  const dark = luminance([25, 37, 62]);
  return contrast(dark) >= contrast(1) ? "#19253e" : "#fff";
}

export function resolveStyle(style) {
  const value = style ?? {};
  const between = (number, minimum, maximum) => typeof number === "number" && number >= minimum && number <= maximum;
  const custom = new Map(Object.entries(value.series_colors ?? {}).map(([name, color]) => [name.toLowerCase(), color]));
  return {
    paletteName: palettes[value.palette] ? value.palette : "default",
    palette: palettes[value.palette] ?? palettes.default,
    custom,
    fontScale: between(value.font_scale, 0.5, 2) ? value.font_scale : 1,
    numberDecimals: Number.isInteger(value.number_decimals) ? value.number_decimals : null,
    percentDecimals: Number.isInteger(value.percent_decimals) ? value.percent_decimals : null,
    showLabels: typeof value.show_labels === "boolean" ? value.show_labels : null,
    priceMapBandColor: hexToRgb(value.price_map_band_color) ? value.price_map_band_color : null,
    positive: hexToRgb(value.heatmap_positive_color) ?? [30, 120, 230],
    negative: hexToRgb(value.heatmap_negative_color) ?? [225, 75, 65],
    hasPositiveColor: Boolean(hexToRgb(value.heatmap_positive_color)),
    hasNegativeColor: Boolean(hexToRgb(value.heatmap_negative_color)),
  };
}

export function customColor(resolved, name) {
  return name === null || name === undefined ? undefined : resolved.custom.get(String(name).toLowerCase());
}

// Names with a user color keep it; the rest take palette colors in order, skipping trailing "Others"-like names.
export function colorAssigner(resolved, { basePalette, otherColor, isOther = () => false, fallback } = {}) {
  const colors = resolved.paletteName === "default" && basePalette ? basePalette : resolved.palette;
  let index = 0;
  return (name) => {
    const chosen = customColor(resolved, name);
    if (chosen) return chosen;
    if (otherColor && isOther(name)) return otherColor;
    const current = index++;
    if (current < colors.length || !fallback) return colors[current % colors.length];
    return fallback(current);
  };
}

export function formatNumber(value, resolved, defaultMaximum = 1) {
  if (resolved.numberDecimals === null) return numberFormatter(0, defaultMaximum).format(value);
  return numberFormatter(resolved.numberDecimals, resolved.numberDecimals).format(value);
}

export function percentDigits(resolved) {
  return resolved.percentDecimals ?? 1;
}

export function formatPercent(value, resolved, suffix = "%") {
  return `${value.toFixed(percentDigits(resolved))}${suffix}`;
}

export function scaledFont(size, resolved) {
  return Math.round(size * resolved.fontScale * 10) / 10;
}
