import { useMemo, useRef, useState, useEffect } from "react";
import { geoNaturalEarth1, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import atlas from "world-atlas/countries-110m.json";
import { buildWorldMap } from "./worldMap.js";
import { colorAssigner, customColor, formatPercent, scaledFont } from "./chartStyle.js";
import WithLegend from "./WithLegend.jsx";

const countries = feature(atlas, atlas.objects.countries).features;
const mapWidth = 1100;
const mapHeight = 550;
const projection = geoNaturalEarth1().fitExtent([[12, 12], [mapWidth - 12, mapHeight - 12]], { type: "Sphere" });
const path = geoPath(projection);
const countryPaths = countries.map((country) => ({ id: country.id ?? country.properties.name, path: path(country) }));
const otherKey = "__unshown_series__";

function label(value) {
  return value === null || value === undefined || value === "" ? "（不明）" : String(value);
}

function sectorPath(x, y, radius, start, end) {
  const point = (angle) => [x + radius * Math.sin(angle), y - radius * Math.cos(angle)];
  const [x1, y1] = point(start);
  const [x2, y2] = point(end);
  return `M ${x} ${y} L ${x1} ${y1} A ${radius} ${radius} 0 ${end - start > Math.PI ? 1 : 0} 1 ${x2} ${y2} Z`;
}

function MapViewport({ analysis, data, st, formatValue, zoomLevels, selected, onSelect, expanded = false, onExpand }) {
  const scrollRef = useRef(null);
  const [availableWidth, setAvailableWidth] = useState(720);
  const [availableHeight, setAvailableHeight] = useState(380);
  const [zoom, setZoom] = useState(1);
  const [fitToView, setFitToView] = useState(true);
  const scale = fitToView ? Math.min(1, availableWidth / mapWidth, availableHeight / mapHeight) : zoom;
  const maximum = Math.max(0, ...data.items.map((item) => item.total));
  const colorFor = colorAssigner(st, { fallback: (index) => `hsl(${(index * 137.508) % 360} 65% 45%)` });
  const colors = new Map(data.seriesNames.map(([key, name]) => [key, colorFor(name)]));
  const bubbleColor = customColor(st, analysis.chart.y) ?? (st.paletteName === "default" ? null : st.palette[0]);
  const share = (value, total) => formatPercent(100 * value / total, st);
  const legendPosition = st.legend ?? "top";
  const remaining = (item) => Math.max(0, item.total - [...item.pieces.values()].reduce((sum, value) => sum + value, 0));
  const hasRemainder = analysis.chart.map_mode === "pie"
    && data.items.some((item) => remaining(item) > Math.max(1e-8, item.total * 1e-8));
  const selectedItem = data.items.find((item) => item.key === selected);
  const unknown = new Map();
  for (const item of data.items) {
    for (const place of item.unknown) unknown.set(JSON.stringify(place), place);
  }

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      setAvailableWidth(Math.max(1, Math.floor(entry.contentRect.width)));
      setAvailableHeight(Math.max(1, Math.floor(entry.contentRect.height)));
    });
    observer.observe(scrollRef.current);
    return () => observer.disconnect();
  }, []);

  function changeZoom(direction) {
    setFitToView(false);
    const next = direction < 0
      ? [...zoomLevels].reverse().find((level) => level < scale - 0.0001) ?? Math.max(0.05, scale * 0.75)
      : zoomLevels.find((level) => level > scale + 0.0001) ?? zoomLevels.at(-1);
    setZoom(next);
  }

  function showWholeMap() {
    setFitToView(true);
    scrollRef.current.scrollLeft = 0;
    scrollRef.current.scrollTop = 0;
  }

  function marker(item) {
    if (!item.position) return null;
    const projected = projection(item.position);
    if (!projected) return null;
    const [x, y] = projected;
    const radius = maximum > 0 ? 36 * Math.sqrt(item.total / maximum) : 0;
    const parts = data.seriesNames.map(([key, name]) => ({ key, name, value: item.pieces.get(key) ?? 0 }));
    const remainder = remaining(item);
    if (remainder > Math.max(1e-8, item.total * 1e-8)) {
      parts.push({ key: otherKey, name: "その他（非表示）", value: remainder });
    }
    let angle = 0;
    const markerLabel = `${label(item.name)}: ${formatValue(item.total, analysis.chart.y_format)}`;
    return (
      <g key={item.key} role="button" tabIndex={0} aria-label={markerLabel}
        onClick={() => onSelect(item.key)} onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onSelect(item.key); }
        }}>
        <title>{markerLabel}</title>
        <circle cx={x} cy={y} r={Math.max(radius, 8)} fill="transparent" />
        {analysis.chart.map_mode === "bubble" ? (
          <circle cx={x} cy={y} r={radius || 2} fill={radius ? `${bubbleColor ?? "#3d5afe"}99` : "#fff"} stroke={bubbleColor ?? "#263cc1"} strokeWidth="1.5" />
        ) : radius === 0 ? (
          <circle cx={x} cy={y} r="2" fill="#fff" stroke="#64748b" />
        ) : parts.filter((part) => part.value > 0).map((part) => {
          const start = angle;
          const sweep = Math.min(2 * Math.PI - start, 2 * Math.PI * part.value / item.total);
          angle += sweep;
          const fill = part.key === otherKey ? "#b8bcc6" : colors.get(part.key);
          const title = `${label(item.name)}・${label(part.name)}: ${formatValue(part.value, analysis.chart.y_format, part.key === otherKey ? analysis.chart.y : analysis.chart.slice)} (${share(part.value, item.total)})`;
          return sweep >= 2 * Math.PI - 1e-8
            ? <circle key={part.key} cx={x} cy={y} r={radius} fill={fill} stroke="#fff"><title>{title}</title></circle>
            : <path key={part.key} d={sectorPath(x, y, radius, start, angle)} fill={fill} stroke="#fff" strokeWidth="0.8"><title>{title}</title></path>;
        })}
        {st.showLabels !== false && (
          <text x={x} y={y + Math.max(radius, 2) + 13 * st.fontScale} textAnchor="middle" fontSize={scaledFont(11, st)} fill="#19253e" className="world-map-label">{label(item.name)}</text>
        )}
      </g>
    );
  }

  const legend = analysis.chart.map_mode === "pie" ? (
    <ul className="marimekko-legend world-map-legend" aria-label={`${analysis.chart.series}の凡例`} style={{ fontSize: scaledFont(12, st) }}>
      {data.seriesNames.map(([key, name]) => <li key={key}><i style={{ background: colors.get(key) }} />{label(name)}</li>)}
      {hasRemainder && <li><i style={{ background: "#b8bcc6" }} />その他（非表示）</li>}
    </ul>
  ) : null;

  return (
    <div className="world-map">
      <p className="heatmap-context">{analysis.chart.context}</p>
      {legendPosition === "top" && legend}
      <div className="chart-viewport-toolbar">
        <div className="marimekko-controls" aria-label="地図の表示倍率">
          <button type="button" className={`marimekko-fit ${fitToView ? "active" : ""}`} aria-pressed={fitToView} onClick={showWholeMap}>全体を表示</button>
          <button type="button" aria-label="地図を縮小" disabled={scale <= 0.05} onClick={() => changeZoom(-1)}>−</button>
          <span className="marimekko-zoom-value" aria-live="polite">{Math.round(scale * 100)}%</span>
          <button type="button" aria-label="地図を拡大" disabled={scale >= 2} onClick={() => changeZoom(1)}>＋</button>
          {!expanded && <button type="button" className="marimekko-expand" onClick={onExpand}>拡大して見る</button>}
        </div>
      </div>
      <WithLegend position={legendPosition === "top" ? "none" : legendPosition} legend={legend}>
      <div className="chart-viewport-scroll world-map-scroll" ref={scrollRef} tabIndex={0} role="region"
        aria-label="世界地図。左右・上下にスクロールできます。"
        style={st.height && !expanded ? { height: st.height } : undefined}>
        <svg width={mapWidth * scale} height={mapHeight * scale} viewBox={`0 0 ${mapWidth} ${mapHeight}`} role="img" aria-label={`${analysis.title}の世界地図`}>
          <path d={path({ type: "Sphere" })} fill="#f3f7fc" stroke="#d7dff1" />
          {countryPaths.map((country) => <path key={country.id} d={country.path} fill="#e1e6ed" stroke="#fff" strokeWidth="0.6" />)}
          {[...data.items].sort((a, b) => b.total - a.total).map(marker)}
        </svg>
      </div>
      </WithLegend>
      <p className="heatmap-legend">
        円の面積は値に比例します。0は点で示します。最大値：{formatValue(maximum, analysis.chart.y_format)}。地点は概算です。
        {analysis.chart.x !== analysis.chart.location && " 広域の位置は対象国・地域の代表点の平均です。"}
        地図は簡略化されたもので、国境の判断を示すものではありません。
      </p>
      {unknown.size > 0 && (
        <p className="world-map-warning" role="status">
          位置を特定できない国・地域：{[...unknown.values()].map(label).join("、")}。広域の位置計算には含めませんが、値は一覧とデータ表で確認できます。
        </p>
      )}
      <details className="world-map-list">
        <summary>国・地域の値と内訳を表示</summary>
        <ul>
          {data.items.map((item) => (
            <li key={item.key}>
              <button type="button" className="text-button" onClick={() => onSelect(item.key)} aria-pressed={selected === item.key}>
                {label(item.name)}：{formatValue(item.total, analysis.chart.y_format)}{!item.position ? "（地図上に配置できません）" : ""}
              </button>
            </li>
          ))}
        </ul>
      </details>
      {selectedItem && (
        <section className="world-map-detail" aria-label={`${label(selectedItem.name)}の内訳`}>
          <strong>{label(selectedItem.name)}：{formatValue(selectedItem.total, analysis.chart.y_format)}</strong>
          {analysis.chart.map_mode === "pie" && (
            <ul>
              {data.seriesNames.filter(([key]) => selectedItem.pieces.has(key)).map(([key, name]) => {
                const value = selectedItem.pieces.get(key);
                return <li key={key}>{label(name)}：{formatValue(value, analysis.chart.y_format, analysis.chart.slice)}（{selectedItem.total ? share(value, selectedItem.total) : "算出不可"}）</li>;
              })}
              {remaining(selectedItem) > Math.max(1e-8, selectedItem.total * 1e-8) && (
                <li>その他（非表示）：{formatValue(remaining(selectedItem), analysis.chart.y_format)}（{share(remaining(selectedItem), selectedItem.total)}）</li>
              )}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

export default function WorldMap({ analysis, st, formatValue, zoomLevels }) {
  const dialogRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const [selected, setSelected] = useState(null);
  const data = useMemo(() => buildWorldMap(analysis, countries), [analysis]);
  const props = { analysis, data, st, formatValue, zoomLevels, selected, onSelect: setSelected };
  function openDialog() {
    setExpanded(true);
    dialogRef.current?.showModal();
  }
  return (
    <>
      <MapViewport {...props} onExpand={openDialog} />
      <dialog className="chart-dialog" ref={dialogRef} aria-label={`${analysis.title}の拡大表示`} onClose={() => setExpanded(false)}>
        <div className="chart-dialog-header">
          <h2>{analysis.title}</h2>
          <button type="button" className="marimekko-expand" onClick={() => dialogRef.current?.close()}>閉じる</button>
        </div>
        {expanded && <MapViewport {...props} expanded />}
      </dialog>
    </>
  );
}
