import { useEffect, useMemo, useRef, useState } from "react";
import WorldMap from "./WorldMap.jsx";
import ModelMap from "./ModelMap.jsx";
import PriceMap from "./PriceMap.jsx";
import HitList from "./HitList.jsx";
import WithLegend from "./WithLegend.jsx";
import { formatInteger, isIntegerColumn } from "./numberFormat.js";
import { orderTrellisColumns } from "./trellis.js";
import { colorAssigner, customColor, formatNumber, formatPercent, percentDigits, readableText, resolveStyle, scaledFont } from "./chartStyle.js";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const otherColor = "#b8bcc6";
const bandPalette = [
  "#1f2f98", "#e8743b", "#6a1b7a", "#d94fa3", "#7a52c7", "#d6a100", "#c94545", "#1c6e74",
  "#1fa64a", "#2fb8d6", "#8d6e4a", "#4a5fd1",
];
const trailingLabels = new Set(["others", "n.a.", "n/a", "other", "その他"]);
const maxTableRows = 200;
const changeFormat = new Intl.NumberFormat("ja-JP", { maximumFractionDigits: 1 });
const compactFormat = new Intl.NumberFormat("ja-JP", { notation: "compact", maximumFractionDigits: 1 });

function formatValue(value, format, roundToInteger = false, st = resolveStyle()) {
  if (typeof value !== "number") return value ?? "";
  if (format === "percent") return formatPercent(value, st);
  return roundToInteger ? formatInteger(value) : formatNumber(value, st);
}

function formatCell(value, roundToInteger = false, st = resolveStyle()) {
  if (typeof value !== "number") return value ?? "";
  if (roundToInteger) return formatInteger(value);
  return Number.isInteger(value) && st.numberDecimals === null ? value.toLocaleString("ja-JP") : formatNumber(value, st);
}

// Recharts omits the category label for item tooltips, so read it from the hovered bar's data point.
function BarTooltip({ active, payload, format, roundToInteger, st }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tooltip" style={{ fontSize: scaledFont(12, st) }}>
      <div className="chart-tooltip-label">{payload[0].payload?.x}</div>
      {payload.map((item) => (
        <div key={item.dataKey} style={{ color: item.color }}>
          {item.name} : {formatValue(item.value, format, roundToInteger, st)}
        </div>
      ))}
    </div>
  );
}

function buildChart(columns, rows, chart, st) {
  const xIndex = columns.indexOf(chart.x);
  const yIndex = columns.indexOf(chart.y);
  const seriesIndex = chart.series ? columns.indexOf(chart.series) : -1;
  const points = new Map();
  const totals = new Map();
  for (const row of rows) {
    const x = String(row[xIndex] ?? "");
    const name = seriesIndex >= 0 ? String(row[seriesIndex] ?? "") : chart.y;
    const value = typeof row[yIndex] === "number" ? row[yIndex] : 0;
    if (!points.has(x)) points.set(x, new Map());
    const point = points.get(x);
    point.set(name, (point.get(name) ?? 0) + value);
    totals.set(name, (totals.get(name) ?? 0) + value);
  }
  const names = [...totals.keys()].sort((a, b) => {
    const trailing = Number(trailingLabels.has(a.toLowerCase())) - Number(trailingLabels.has(b.toLowerCase()));
    return trailing || totals.get(b) - totals.get(a);
  });
  const colorFor = colorAssigner(st, { otherColor, isOther: isTrailing });
  const series = names.map((name, index) => ({ key: `s${index}`, name, color: colorFor(name) }));
  const data = [...points].map(([x, values]) => {
    const point = { x };
    series.forEach(({ key, name }) => { point[key] = values.get(name) ?? 0; });
    return point;
  });
  return { data, series };
}

function isTrailing(name) {
  return trailingLabels.has(name.toLowerCase());
}

const rangePattern = /^(\d+)\s*(-\s*\d+|\+)$/;

// Inch-like ranges ("0 - 29", "90 +") keep their numeric order; other labels go by total, largest first.
function orderNames(names, totals) {
  const main = names.filter((name) => !isTrailing(name));
  const ranged = main.length > 0 && main.every((name) => rangePattern.test(name));
  main.sort(ranged
    ? (a, b) => Number(a.match(rangePattern)[1]) - Number(b.match(rangePattern)[1])
    : (a, b) => (totals.get(b) ?? 0) - (totals.get(a) ?? 0));
  return [...main, ...names.filter(isTrailing)];
}

function buildMarimekko(columns, rows, chart, st) {
  const xIndex = columns.indexOf(chart.x);
  const yIndex = columns.indexOf(chart.y);
  const seriesIndex = columns.indexOf(chart.series);
  const groups = new Map();
  const seriesOrder = [];
  for (const row of rows) {
    const x = String(row[xIndex] ?? "");
    const name = String(row[seriesIndex] ?? "");
    const value = typeof row[yIndex] === "number" && row[yIndex] > 0 ? row[yIndex] : 0;
    if (!groups.has(x)) groups.set(x, new Map());
    groups.get(x).set(name, (groups.get(x).get(name) ?? 0) + value);
    if (!seriesOrder.includes(name)) seriesOrder.push(name);
  }
  const seriesTotals = new Map();
  for (const values of groups.values()) {
    for (const [name, value] of values) seriesTotals.set(name, (seriesTotals.get(name) ?? 0) + value);
  }
  const seriesNames = orderNames(seriesOrder, seriesTotals);
  const seriesColor = colorAssigner(st, { otherColor, isOther: isTrailing });
  const colors = new Map(seriesNames.map((name) => [name, seriesColor(name)]));
  const groupTotals = new Map([...groups].map(([name, values]) => [name, [...values.values()].reduce((sum, value) => sum + value, 0)]));
  const groupList = orderNames([...groups.keys()], groupTotals)
    .map((name) => ({ name, values: groups.get(name), total: groupTotals.get(name) }))
    .filter((group) => group.total > 0);
  const grandTotal = groupList.reduce((sum, group) => sum + group.total, 0);
  const stack = (values, total) => {
    let stacked = 0;
    return seriesNames
      .filter((name) => (values.get(name) ?? 0) > 0)
      .map((name) => {
        const value = values.get(name);
        const segment = { name, value, share: value / total, start: stacked, color: colors.get(name) };
        stacked += segment.share;
        return segment;
      });
  };
  let offset = 0;
  const bandColorFor = colorAssigner(st, { basePalette: bandPalette, otherColor, isOther: isTrailing });
  const bars = groupList.map((group) => {
    const share = group.total / grandTotal;
    const bandColor = bandColorFor(group.name);
    const bar = { name: group.name, total: group.total, share, start: offset, bandColor, segments: stack(group.values, group.total) };
    offset += share;
    return bar;
  });
  const overallValues = new Map();
  for (const group of groupList) {
    for (const [name, value] of group.values) overallValues.set(name, (overallValues.get(name) ?? 0) + value);
  }
  const overall = { name: "全体", total: grandTotal, share: 1, overall: true, segments: stack(overallValues, grandTotal) };
  return { bars, overall, series: seriesNames.map((name) => ({ name, color: colors.get(name) })) };
}

const marimekkoLayout = {
  margin: { top: 8, right: 4, left: 40 },
  plotHeight: 300,
  bandGap: 10,
  bandHeight: 40,
  overallWidth: 52,
  overallGap: 18,
  minBarWidth: 88,
};
const zoomLevels = [0.1, 0.15, 0.2, 0.25, 0.33, 0.5, 0.67, 0.75, 1, 1.25, 1.5, 1.75, 2];

function MarimekkoViewport({ analysis, bars, overall, series, st, expanded = false, onExpand }) {
  const frameRef = useRef(null);
  const scrollRef = useRef(null);
  const [availableWidth, setAvailableWidth] = useState(720);
  const [availableHeight, setAvailableHeight] = useState(360);
  const [zoom, setZoom] = useState(1);
  const [fitToView, setFitToView] = useState(false);
  const [hover, setHover] = useState(null);

  useEffect(() => {
    const element = scrollRef.current;
    const observer = new ResizeObserver(([entry]) => {
      setAvailableWidth(Math.max(1, Math.floor(entry.contentRect.width)));
      setAvailableHeight(Math.max(1, Math.floor(entry.contentRect.height)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const { margin, bandGap, overallWidth, overallGap, minBarWidth } = marimekkoLayout;
  const fs = st.fontScale;
  const plotHeight = st.height ? Math.max(120, st.height - 80) : marimekkoLayout.plotHeight;
  const bandHeight = Math.round(marimekkoLayout.bandHeight * Math.max(1, fs));
  const rowGap = Math.round(22 * Math.max(1, fs));
  const legendPosition = st.legend ?? "top";
  const showSegmentLabels = st.showLabels ?? true;
  const percent = (value) => formatPercent(value * 100, st);
  const roundToInteger = isIntegerColumn(analysis, analysis.chart.y);
  const labelWidth = (text) => Array.from(text).length * 11 * fs + 12;
  const minPlotWidth = Math.max(bars.length * minBarWidth, ...bars.map((bar) => labelWidth(`${bar.name} ${percent(bar.share)}`)));
  const width = Math.max(st.width ?? availableWidth, margin.left + margin.right + overallWidth + overallGap + minPlotWidth);
  const plotWidth = width - margin.left - margin.right - overallWidth - overallGap;
  const overallX = plotWidth + overallGap;
  const bandY = plotHeight + bandGap;
  const labelRows = [];
  const outsideLabels = bars.flatMap((bar) => {
    const barWidth = bar.share * plotWidth;
    if (barWidth >= Math.max(48, labelWidth(bar.name))) return [];
    const text = `${bar.name} ${percent(bar.share)}`;
    const textWidth = labelWidth(text);
    const center = (bar.start + bar.share / 2) * plotWidth;
    const left = Math.max(0, Math.min(center - textWidth / 2, plotWidth - textWidth));
    let row = labelRows.findIndex((right) => left >= right + 8);
    if (row === -1) row = labelRows.length;
    labelRows[row] = left + textWidth;
    return [{ bar, text, textWidth, center, left, row }];
  });
  const height = margin.top + bandY + bandHeight + (labelRows.length ? 10 + labelRows.length * rowGap : 4);
  const scale = fitToView ? Math.min(1, availableWidth / width, availableHeight / height) : zoom;

  function track(event, bar, segment) {
    const bounds = frameRef.current.getBoundingClientRect();
    setHover({ bar, segment, x: event.clientX - bounds.left, y: event.clientY - bounds.top });
  }

  function renderStack(bar, x, barWidth) {
    return bar.segments.map((segment) => {
      const y = (1 - segment.start - segment.share) * plotHeight;
      const segmentHeight = segment.share * plotHeight;
      const active = hover?.bar === bar && hover?.segment === segment;
      return (
        <g key={segment.name}>
          <rect
            x={x}
            y={y}
            width={barWidth}
            height={segmentHeight}
            fill={segment.color}
            stroke="#fff"
            strokeWidth="1"
            opacity={hover && !active ? 0.75 : 1}
            onMouseMove={(event) => track(event, bar, segment)}
          />
          {showSegmentLabels && barWidth >= 40 * fs && segmentHeight >= 15 * fs && (
            <text x={x + barWidth / 2} y={y + segmentHeight / 2} dy="0.35em" textAnchor="middle" fontSize={scaledFont(10, st)} fill="#fff" pointerEvents="none">
              {percent(segment.share)}
            </text>
          )}
        </g>
      );
    });
  }

  function changeZoom(direction) {
    setFitToView(false);
    const next = direction < 0
      ? [...zoomLevels].reverse().find((level) => level < scale - 0.0001) ?? Math.max(0.05, scale * 0.75)
      : zoomLevels.find((level) => level > scale + 0.0001) ?? zoomLevels.at(-1);
    setZoom(next);
  }

  function showWholeChart() {
    setZoom(Math.min(1, availableWidth / width, availableHeight / height));
    setFitToView(true);
    setHover(null);
    if (scrollRef.current) {
      scrollRef.current.scrollLeft = 0;
      scrollRef.current.scrollTop = 0;
    }
  }

  const legend = (
    <ul className="marimekko-legend" style={{ fontSize: scaledFont(12, st) }}>
      {series.map((item) => (
        <li key={item.name}><i style={{ background: item.color }} />{item.name}</li>
      ))}
    </ul>
  );

  return (
    <div
      className={`marimekko ${expanded ? "marimekko-expanded" : ""}`}
      ref={frameRef}
      onMouseLeave={() => setHover(null)}
    >
      <div className="marimekko-toolbar">
        {legendPosition === "top" ? legend : <span />}
        <div className="marimekko-controls" aria-label="グラフの表示倍率">
          <button type="button" className={`marimekko-fit ${fitToView ? "active" : ""}`} aria-pressed={fitToView} onClick={showWholeChart}>
            全体を表示
          </button>
          <button type="button" aria-label="グラフを縮小" disabled={scale <= 0.05} onClick={() => changeZoom(-1)}>−</button>
          <span className="marimekko-zoom-value" aria-live="polite">{Math.round(scale * 100)}%</span>
          <button type="button" aria-label="グラフを拡大" disabled={scale >= 2} onClick={() => changeZoom(1)}>＋</button>
          {!expanded && <button type="button" className="marimekko-expand" onClick={onExpand}>拡大して見る</button>}
        </div>
      </div>
      <WithLegend position={legendPosition === "top" ? "none" : legendPosition} legend={legend}>
      <div
        className="marimekko-scroll"
        ref={scrollRef}
        tabIndex={0}
        role="region"
        aria-label="カーペットチャート。左右・上下にスクロールできます。"
        onScroll={() => setHover(null)}
        style={st.height && !expanded ? { height: st.height + 40 } : undefined}
      >
        <svg
          width={width * scale}
          height={height * scale}
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={`${analysis.title}のマリメッコチャート`}
        >
          <g transform={`translate(${margin.left},${margin.top})`}>
            {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
              <g key={tick} transform={`translate(0,${plotHeight * (1 - tick)})`}>
                <line x2={plotWidth} stroke="#eceef2" />
                <text x={-8} dy="0.32em" textAnchor="end" fontSize={scaledFont(11, st)} fill="#5f6470">{tick * 100}%</text>
              </g>
            ))}
            {bars.map((bar) => {
              const x = bar.start * plotWidth;
              const barWidth = bar.share * plotWidth;
              const fullLabel = barWidth >= Math.max(48, labelWidth(bar.name));
              const bandHover = { name: "", value: bar.total, share: bar.share, band: true };
              return (
                <g key={bar.name}>
                  {renderStack(bar, x, barWidth)}
                  <rect
                    x={x}
                    y={bandY}
                    width={barWidth}
                    height={bandHeight}
                    fill={bar.bandColor}
                    stroke="#fff"
                    strokeWidth="1"
                    onMouseMove={(event) => track(event, bar, bandHover)}
                  />
                  {fullLabel ? (
                    <text x={x + barWidth / 2} y={bandY + 16 * Math.max(1, fs)} textAnchor="middle" fontSize={scaledFont(11, st)} fill="#fff" pointerEvents="none">
                      {bar.name}
                      <tspan x={x + barWidth / 2} dy={14 * Math.max(1, fs)}>{percent(bar.share)}</tspan>
                    </text>
                  ) : null}
                </g>
              );
            })}
            {outsideLabels.map(({ bar, center, left, textWidth, row }) => {
              const labelY = bandY + bandHeight + 18 + row * rowGap;
              return (
                <path key={bar.name} d={`M ${center} ${bandY + bandHeight} V ${labelY - 14} H ${left + textWidth / 2}`} fill="none" stroke={bar.bandColor} strokeWidth="1" />
              );
            })}
            {outsideLabels.map(({ bar, text, textWidth, left, row }) => {
              const labelY = bandY + bandHeight + 18 + row * rowGap;
              return (
                <g key={bar.name}>
                  <rect x={left} y={labelY - 12 * Math.max(1, fs)} width={textWidth} height={16 * Math.max(1, fs)} fill="#fff" />
                  <text x={left + 6} y={labelY} fontSize={scaledFont(11, st)} fill="#3c4d6e">{text}</text>
                </g>
              );
            })}
            <g>
              {renderStack(overall, overallX, overallWidth)}
              <text x={overallX + overallWidth / 2} y={bandY + bandHeight / 2} dy="0.35em" textAnchor="middle" fontSize={scaledFont(11, st)} fontWeight="600" fill="#3c4d6e">全体</text>
            </g>
          </g>
        </svg>
      </div>
      </WithLegend>
      <div className="marimekko-footer">
        <span>スクロールで詳細表示 ／ 狭い区分の名前は列の下に表示</span>
        <span className="chart-caption">列の幅 = 全体に占めるシェア ／ 列内の高さ = 列内の構成比 ／ 右端 = 全体の構成比</span>
      </div>
      {hover && (
        <div className="marimekko-tooltip" style={{ left: Math.min(hover.x + 14, frameRef.current.clientWidth - 220), top: Math.max(0, hover.y - 70) }}>
          {hover.segment.band ? (
            <>
              <strong>{hover.bar.name}</strong>
              <span>数値: {formatValue(hover.segment.value, "number", roundToInteger, st)}</span>
              <span>全体に占めるシェア: {percent(hover.bar.share)}</span>
            </>
          ) : (
            <>
              <strong>{hover.bar.overall ? `全体 × ${hover.segment.name}` : `${hover.bar.name} × ${hover.segment.name}`}</strong>
              <span>数値: {formatValue(hover.segment.value, "number", roundToInteger, st)}</span>
              <span>{hover.bar.name}内の構成比: {percent(hover.segment.share)}</span>
              {!hover.bar.overall && <span>{hover.bar.name}のシェア: {percent(hover.bar.share)}</span>}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function MarimekkoChart({ analysis }) {
  const { columns, rows, chart } = analysis;
  const dialogRef = useRef(null);
  const st = useMemo(() => resolveStyle(analysis.style), [analysis.style]);
  const { bars, overall, series } = useMemo(() => buildMarimekko(columns, rows, chart, st), [columns, rows, chart, st]);

  return (
    <>
      <MarimekkoViewport
        analysis={analysis}
        bars={bars}
        overall={overall}
        series={series}
        st={st}
        onExpand={() => dialogRef.current?.showModal()}
      />
      <dialog className="chart-dialog" ref={dialogRef} aria-label={`${analysis.title}の拡大表示`}>
        <div className="chart-dialog-header">
          <h2>{analysis.title}</h2>
          <button type="button" className="marimekko-expand" onClick={() => dialogRef.current?.close()}>閉じる</button>
        </div>
        <MarimekkoViewport analysis={analysis} bars={bars} overall={overall} series={series} st={st} expanded />
      </dialog>
    </>
  );
}

function ChartView({ analysis }) {
  if (analysis.chart.type === "marimekko") return <MarimekkoChart analysis={analysis} />;
  if (analysis.chart.type === "heatmap") return <HeatmapChart analysis={analysis} />;
  if (analysis.chart.type === "trellis") return <TrellisChart analysis={analysis} />;
  if (analysis.chart.type === "map") {
    const st = resolveStyle(analysis.style);
    return <WorldMap analysis={analysis} st={st}
      formatValue={(value, format, column) => formatValue(value, format, isIntegerColumn(analysis, column ?? analysis.chart.y), st)}
      zoomLevels={zoomLevels} />;
  }
  if (analysis.chart.type === "model_map") return <ModelMap analysis={analysis} />;
  if (analysis.chart.type === "price_map") return <PriceMap analysis={analysis} />;
  if (analysis.chart.type === "hit_list") return <HitList analysis={analysis} />;
  return <RechartsView analysis={analysis} />;
}

function buildTrellis(analysis, st) {
  const { columns, rows, chart } = analysis;
  const x = columns.indexOf(chart.x);
  const facetRow = columns.indexOf(chart.facet_row);
  const series = columns.indexOf(chart.series);
  const value = columns.indexOf(chart.y);
  const totalRow = columns.findIndex((column) => column.toLowerCase() === "__trellis_total_row");
  const totalColumn = columns.findIndex((column) => column.toLowerCase() === "__trellis_total_column");
  const columnNames = new Map();
  const rowNames = new Map();
  const seriesNames = new Map();
  const cells = new Map();
  let minimum = 0;
  let maximum = chart.y_format === "percent" ? 100 : 0;
  for (const row of rows) {
    const rowFlag = Number(row[totalRow]);
    const columnFlag = Number(row[totalColumn]);
    const seriesKey = JSON.stringify(row[series]);
    if (!rowFlag) rowNames.set(JSON.stringify(row[facetRow]), row[facetRow]);
    if (!columnFlag) columnNames.set(JSON.stringify(row[x]), row[x]);
    seriesNames.set(seriesKey, row[series]);
    const cellKey = JSON.stringify([row[facetRow], row[x], rowFlag, columnFlag]);
    if (!cells.has(cellKey)) cells.set(cellKey, new Map());
    cells.get(cellKey).set(seriesKey, row[value]);
    if (typeof row[value] === "number") {
      minimum = Math.min(minimum, row[value]);
      maximum = Math.max(maximum, row[value]);
    }
  }
  if (minimum === maximum) maximum = minimum + 1;
  const colorFor = colorAssigner(st, { fallback: (index) => `hsl(${(index * 137.508) % 360} 65% 45%)` });
  const seriesList = [...seriesNames].map(([key, name]) => ({ key, name, color: colorFor(name) }));
  return { columnNames: orderTrellisColumns([...columnNames], chart.x_order), rowNames: [...rowNames], seriesList, cells, minimum, maximum };
}

function TrellisViewport({ analysis, data, st, expanded = false, onExpand }) {
  const scrollRef = useRef(null);
  const [availableWidth, setAvailableWidth] = useState(720);
  const [availableHeight, setAvailableHeight] = useState(380);
  const [zoom, setZoom] = useState(1);
  const [fitToView, setFitToView] = useState(false);
  const { columnNames, rowNames, seriesList, cells, minimum, maximum } = data;
  const fs = st.fontScale;
  const showValues = st.showLabels ?? true;
  const roundToInteger = isIntegerColumn(analysis, analysis.chart.y);
  const format = (value) => formatValue(value, analysis.chart.y_format, roundToInteger, st);
  const labelWidth = showValues ? Math.max(...[minimum, maximum].map((value) => format(value).length * 6.5 * fs + 2)) : 0;
  const slotWidth = Math.max(32, labelWidth);
  const cellWidth = Math.max(180, 24 + seriesList.length * slotWidth);
  const width = 128 + (columnNames.length + 1) * cellWidth;
  const height = 44 + (rowNames.length + 1) * 140;
  const scale = fitToView ? Math.min(1, availableWidth / width, availableHeight / height) : zoom;
  const label = (value) => value === null ? "（不明）" : String(value);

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

  function showWholeChart() {
    setFitToView(true);
    scrollRef.current.scrollLeft = 0;
    scrollRef.current.scrollTop = 0;
  }

  function cell(rowName, columnName, rowFlag, columnFlag, key) {
    const values = cells.get(JSON.stringify([rowName, columnName, rowFlag, columnFlag]));
    if (!values) return <td key={key} className="trellis-empty">—</td>;
    const yPosition = (value) => 20 + (maximum - value) / (maximum - minimum) * 86;
    const baseline = yPosition(0);
    return (
      <td key={key}>
        <svg width={cellWidth} height="130" viewBox={`0 0 ${cellWidth} 130`} role="img"
          aria-label={`${rowFlag ? "行合計" : label(rowName)}・${columnFlag ? "列合計" : label(columnName)}`}>
          <line x1="8" x2={cellWidth - 8} y1={baseline} y2={baseline} stroke="#7b8495" />
          {seriesList.map((item, index) => {
            const value = values.get(item.key);
            const x = 12 + index * slotWidth;
            const center = x + slotWidth / 2;
            if (typeof value !== "number") {
              return <text key={item.key} x={center} y={baseline - 4} textAnchor="middle" fontSize={scaledFont(11, st)}>—</text>;
            }
            const y = yPosition(value);
            const textY = value < 0 ? Math.min(126, y + 13) : Math.max(12, y - 4);
            return (
              <g key={item.key}>
                <title>{`${label(item.name)}: ${format(value)}`}</title>
                <rect x={center - 12} y={Math.min(y, baseline)} width="24" height={Math.abs(baseline - y)} fill={item.color} />
                {showValues && (
                  <text x={center} y={textY} textAnchor="middle" fontSize={scaledFont(11, st)} fill="#19253e">
                    {format(value)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </td>
    );
  }

  const legendPosition = st.legend ?? "top";
  const legend = (
    <ul className="marimekko-legend trellis-legend" aria-label={`${analysis.chart.series}の凡例`} style={{ fontSize: scaledFont(12, st) }}>
      {seriesList.map((item) => <li key={item.key}><i style={{ background: item.color }} />{label(item.name)}</li>)}
    </ul>
  );

  return (
    <div className="trellis">
      <p className="heatmap-context">{analysis.chart.context}</p>
      {legendPosition === "top" && legend}
      <div className="chart-viewport-toolbar">
        <div className="marimekko-controls" aria-label="グラフの表示倍率">
          <button type="button" className={`marimekko-fit ${fitToView ? "active" : ""}`} aria-pressed={fitToView} onClick={showWholeChart}>全体を表示</button>
          <button type="button" aria-label="グラフを縮小" disabled={scale <= 0.05} onClick={() => changeZoom(-1)}>−</button>
          <span className="marimekko-zoom-value" aria-live="polite">{Math.round(scale * 100)}%</span>
          <button type="button" aria-label="グラフを拡大" disabled={scale >= 2} onClick={() => changeZoom(1)}>＋</button>
          {!expanded && <button type="button" className="marimekko-expand" onClick={onExpand}>拡大して見る</button>}
        </div>
      </div>
      <WithLegend position={legendPosition === "top" ? "none" : legendPosition} legend={legend}>
      <div className="chart-viewport-scroll trellis-scroll" ref={scrollRef} tabIndex={0} role="region"
        aria-label="トレリスチャート。左右・上下にスクロールできます。"
        style={st.height && !expanded ? { height: st.height } : undefined}>
        <div className="chart-viewport-canvas" style={{ width: width * scale, height: height * scale }}>
          <div className="chart-viewport-content" style={{ width, height, transform: `scale(${scale})` }}>
            <table className="trellis-table" style={{ width, fontSize: `${fs}em` }}>
              <colgroup><col style={{ width: 128 }} />{[...columnNames, ["total", null]].map(([key]) => <col key={key} style={{ width: cellWidth }} />)}</colgroup>
              <thead><tr>
                <th scope="col">{analysis.chart.facet_row} ＼ {analysis.chart.x}</th>
                {columnNames.map(([key, name]) => <th scope="col" key={key}>{label(name)}</th>)}
                <th scope="col">合計</th>
              </tr></thead>
              <tbody>
                {rowNames.map(([key, name]) => (
                  <tr key={key}>
                    <th scope="row">{label(name)}</th>
                    {columnNames.map(([columnKey, column]) => cell(name, column, 0, 0, columnKey))}
                    {cell(name, null, 0, 1)}
                  </tr>
                ))}
                <tr>
                  <th scope="row">合計</th>
                  {columnNames.map(([key, name]) => cell(null, name, 1, 0, key))}
                  {cell(null, null, 1, 1)}
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
      </WithLegend>
      <p className="heatmap-legend">すべての棒は共通の尺度（{format(minimum)}〜{format(maximum)}）。「—」はデータなし。</p>
    </div>
  );
}

function TrellisChart({ analysis }) {
  const dialogRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const st = useMemo(() => resolveStyle(analysis.style), [analysis.style]);
  const data = useMemo(() => buildTrellis(analysis, st), [analysis, st]);
  function openDialog() {
    setExpanded(true);
    dialogRef.current?.showModal();
  }
  return (
    <>
      <TrellisViewport analysis={analysis} data={data} st={st} onExpand={openDialog} />
      <dialog className="chart-dialog" ref={dialogRef} aria-label={`${analysis.title}の拡大表示`} onClose={() => setExpanded(false)}>
        <div className="chart-dialog-header">
          <h2>{analysis.title}</h2>
          <button type="button" className="marimekko-expand" onClick={() => dialogRef.current?.close()}>閉じる</button>
        </div>
        {expanded && <TrellisViewport analysis={analysis} data={data} st={st} expanded />}
      </dialog>
    </>
  );
}

function HeatmapChart({ analysis }) {
  const dialogRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(1);
  const props = { analysis, zoom, setZoom };
  function openDialog() {
    setExpanded(true);
    dialogRef.current?.showModal();
  }
  return (
    <>
      <HeatmapTable {...props} onExpand={openDialog} />
      <dialog className="chart-dialog" ref={dialogRef} aria-label={`${analysis.title}の拡大表示`} onClose={() => setExpanded(false)}>
        <div className="chart-dialog-header">
          <h2>{analysis.title}</h2>
          <button type="button" className="marimekko-expand" onClick={() => dialogRef.current?.close()}>閉じる</button>
        </div>
        {expanded && <HeatmapTable {...props} expanded />}
      </dialog>
    </>
  );
}

function HeatmapTable({ analysis, zoom, setZoom, expanded = false, onExpand }) {
  const { columns, rows, chart } = analysis;
  const st = resolveStyle(analysis.style);
  const roundToInteger = isIntegerColumn(analysis, chart.y);
  const indices = {
    x: columns.indexOf(chart.x),
    row: columns.indexOf(chart.series),
    value: columns.indexOf(chart.y),
    change: columns.indexOf(chart.change),
    totalRow: columns.findIndex((column) => column.toLowerCase() === "__heatmap_total_row"),
    totalColumn: columns.findIndex((column) => column.toLowerCase() === "__heatmap_total_column"),
  };
  const rowNames = new Map();
  const columnNames = new Map();
  const cells = new Map();
  const key = (row, column, totalRow, totalColumn) => JSON.stringify([row, column, totalRow, totalColumn]);
  let maxColorValue = 0;
  for (const row of rows) {
    const totalRow = Number(row[indices.totalRow]);
    const totalColumn = Number(row[indices.totalColumn]);
    const rowName = row[indices.row];
    const columnName = row[indices.x];
    if (!totalRow) rowNames.set(JSON.stringify(rowName), rowName);
    if (!totalColumn) columnNames.set(JSON.stringify(columnName), columnName);
    cells.set(key(rowName, columnName, totalRow, totalColumn), row);
    const colorValue = row[chart.color_mode === "change" ? indices.change : indices.value];
    if (!totalRow && !totalColumn && typeof colorValue === "number") maxColorValue = Math.max(maxColorValue, Math.abs(colorValue));
  }
  const label = (value) => value === null ? "（不明）" : String(value);
  const changeText = (value) => {
    if (typeof value !== "number") return "—";
    const digits = percentDigits(st);
    const rounded = Math.abs(value) < 0.5 * 10 ** -digits ? 0 : value;
    const text = st.percentDecimals === null ? changeFormat.format(rounded) : rounded.toFixed(digits);
    return `${rounded > 0 ? "+" : ""}${text}${chart.change_format === "point" ? "pt" : "%"}`;
  };
  const rgba = (rgb, alpha) => `rgba(${rgb.join(", ")}, ${alpha})`;
  const cell = (rowName, columnName, totalRow, totalColumn, cellKey) => {
    const values = cells.get(key(rowName, columnName, totalRow, totalColumn));
    const value = values?.[indices.value];
    const change = values?.[indices.change];
    const colorValue = chart.color_mode === "change" ? change : value;
    const intensity = typeof colorValue === "number" && maxColorValue > 0 ? Math.min(Math.abs(colorValue) / maxColorValue, 1) * 0.48 : 0;
    const backgroundColor = intensity ? rgba(colorValue > 0 ? st.positive : st.negative, intensity) : undefined;
    return (
      <td key={cellKey} style={{ backgroundColor }} className={totalRow || totalColumn ? "heatmap-total" : undefined}>
        <span>{typeof value === "number" ? formatValue(value, chart.y_format, roundToInteger, st) : "—"}</span>
        {chart.color_mode === "change" && <span className="heatmap-change">{changeText(change)}</span>}
      </td>
    );
  };
  return (
    <div className="heatmap">
      <p className="heatmap-context">{chart.context}</p>
      <div className="chart-viewport-toolbar">
        <div className="marimekko-controls" aria-label="ヒートマップの表示倍率">
          <button type="button" aria-label="ヒートマップを縮小" disabled={zoom <= 0.5} onClick={() => setZoom(Math.max(0.5, zoom - 0.25))}>−</button>
          <span className="marimekko-zoom-value" aria-live="polite">{Math.round(zoom * 100)}%</span>
          <button type="button" aria-label="ヒートマップを拡大" disabled={zoom >= 2} onClick={() => setZoom(Math.min(2, zoom + 0.25))}>＋</button>
          {!expanded && <button type="button" className="marimekko-expand" onClick={onExpand}>拡大して見る</button>}
        </div>
      </div>
      <div className="heatmap-scroll" tabIndex={0} role="region" aria-label={`${analysis.title}のヒートマップ`}
        style={st.height && !expanded ? { maxHeight: st.height } : undefined}>
        <table className="heatmap-table" style={{ fontSize: `${13 * zoom * st.fontScale}px` }}>
          <thead>
            <tr>
              <th scope="col">{chart.series} ＼ {chart.x}</th>
              {[...columnNames].map(([id, name]) => <th scope="col" key={id}>{label(name)}</th>)}
              <th scope="col">合計</th>
            </tr>
          </thead>
          <tbody>
            {[...rowNames].map(([id, name]) => (
              <tr key={id}>
                <th scope="row">{label(name)}</th>
                {[...columnNames].map(([columnId, column]) => cell(name, column, 0, 0, columnId))}
                {cell(name, null, 0, 1)}
              </tr>
            ))}
            <tr>
              <th scope="row">合計</th>
              {[...columnNames].map(([id, name]) => cell(null, name, 1, 0, id))}
              {cell(null, null, 1, 1)}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="heatmap-legend">
        {chart.color_mode === "change" ? (
          st.hasPositiveColor || st.hasNegativeColor ? (
            <>
              <i className="heatmap-swatch" style={{ background: rgba(st.negative, 0.48) }} />減少　白：変化なし／算出不可　
              <i className="heatmap-swatch" style={{ background: rgba(st.positive, 0.48) }} />増加。色の濃さは区分別セルの最大増減幅を基準とします。
            </>
          ) : "赤：減少　白：変化なし／算出不可　青：増加。色の濃さは区分別セルの最大増減幅を基準とします。"
        ) : st.hasPositiveColor ? (
          <><i className="heatmap-swatch" style={{ background: rgba(st.positive, 0.48) }} />値が大きいほど濃く表示。色の濃さは区分別セルの最大値を基準とします。</>
        ) : "青：値が大きいほど濃く表示。色の濃さは区分別セルの最大値を基準とします。"}
        数値がない場合は「—」。
      </p>
    </div>
  );
}

function RechartsViewport({ data, renderChart, st, axisCategories = true, expanded = false, onExpand }) {
  const scrollRef = useRef(null);
  const [availableWidth, setAvailableWidth] = useState(720);
  const [availableHeight, setAvailableHeight] = useState(380);
  const [zoom, setZoom] = useState(1);
  const [fitToView, setFitToView] = useState(false);

  useEffect(() => {
    const element = scrollRef.current;
    const observer = new ResizeObserver(([entry]) => {
      setAvailableWidth(Math.max(1, Math.floor(entry.contentRect.width)));
      setAvailableHeight(Math.max(1, Math.floor(entry.contentRect.height)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const chartWidth = st.width ?? (axisCategories
    ? Math.max(availableWidth, 72 + data.reduce((width, point) => width + Math.max(80, Math.min(200, String(point.x).length * 8 * st.fontScale + 32)), 0))
    : availableWidth);
  const legendRows = Math.ceil(data.length / Math.max(1, Math.floor(availableWidth / 112)));
  const chartHeight = st.height ?? (axisCategories ? 380 : Math.max(380, Math.min(900, 300 + legendRows * 22)));
  const scale = fitToView ? Math.min(1, availableWidth / chartWidth, availableHeight / chartHeight) : zoom;

  function changeZoom(direction) {
    setFitToView(false);
    const next = direction < 0
      ? [...zoomLevels].reverse().find((level) => level < scale - 0.0001) ?? Math.max(0.05, scale * 0.75)
      : zoomLevels.find((level) => level > scale + 0.0001) ?? zoomLevels.at(-1);
    setZoom(next);
  }

  function showWholeChart() {
    setZoom(Math.min(1, availableWidth / chartWidth, availableHeight / chartHeight));
    setFitToView(true);
    if (scrollRef.current) {
      scrollRef.current.scrollLeft = 0;
      scrollRef.current.scrollTop = 0;
    }
  }

  return (
    <div className={`chart-viewport ${expanded ? "chart-viewport-expanded" : ""}`}>
      <div className="chart-viewport-toolbar">
        <div className="marimekko-controls" aria-label="グラフの表示倍率">
          <button type="button" className={`marimekko-fit ${fitToView ? "active" : ""}`} aria-pressed={fitToView} onClick={showWholeChart}>
            全体を表示
          </button>
          <button type="button" aria-label="グラフを縮小" disabled={scale <= 0.05} onClick={() => changeZoom(-1)}>−</button>
          <span className="marimekko-zoom-value" aria-live="polite">{Math.round(scale * 100)}%</span>
          <button type="button" aria-label="グラフを拡大" disabled={scale >= 2} onClick={() => changeZoom(1)}>＋</button>
          {!expanded && <button type="button" className="marimekko-expand" onClick={onExpand}>拡大して見る</button>}
        </div>
      </div>
      <div
        className="chart-viewport-scroll"
        ref={scrollRef}
        tabIndex={0}
        role="region"
        aria-label="グラフ。左右・上下にスクロールできます。"
        style={st.height && !expanded ? { height: st.height + 16 } : undefined}
      >
        <div className="chart-viewport-canvas" style={{ width: chartWidth * scale, height: chartHeight * scale }}>
          <div
            className="chart-viewport-content"
            style={{ width: chartWidth, height: chartHeight, transform: `scale(${scale})` }}
          >
            {renderChart(chartWidth, chartHeight)}
          </div>
        </div>
      </div>
    </div>
  );
}

function RechartsViewportDialog({ analysis, data, renderChart, st, axisCategories = true }) {
  const dialogRef = useRef(null);

  return (
    <>
      <RechartsViewport
        data={data}
        renderChart={renderChart}
        st={st}
        axisCategories={axisCategories}
        onExpand={() => dialogRef.current?.showModal()}
      />
      <dialog className="chart-dialog" ref={dialogRef} aria-label={`${analysis.title}の拡大表示`}>
        <div className="chart-dialog-header">
          <h2>{analysis.title}</h2>
          <button type="button" className="marimekko-expand" onClick={() => dialogRef.current?.close()}>閉じる</button>
        </div>
        <RechartsViewport data={data} renderChart={renderChart} st={st} axisCategories={axisCategories} expanded />
      </dialog>
    </>
  );
}

function RechartsView({ analysis }) {
  const { columns, rows, chart } = analysis;
  const st = useMemo(() => resolveStyle(analysis.style), [analysis.style]);
  const { data, series } = useMemo(() => buildChart(columns, rows, chart, st), [columns, rows, chart, st]);
  const format = chart.y_format;
  const roundToInteger = isIntegerColumn(analysis, chart.y) && format !== "percent";
  const isBar = !["pie", "donut", "line"].includes(chart.type);
  const tooltip = isBar ? (
    <Tooltip cursor={false} shared={false} content={<BarTooltip format={format} roundToInteger={roundToInteger} st={st} />} />
  ) : (
    <Tooltip
      formatter={(value) => formatValue(value, format, roundToInteger, st)}
      itemSorter={(item) => -(item.value ?? 0)}
      contentStyle={{ borderRadius: 8, borderColor: "#e3e5ea", fontSize: scaledFont(12, st) }}
    />
  );
  const legendPosition = st.legend ?? "bottom";
  const sideLegend = legendPosition === "left" || legendPosition === "right";
  const legend = legendPosition === "none" ? null : (
    <Legend
      iconType="circle"
      iconSize={8}
      layout={sideLegend ? "vertical" : "horizontal"}
      verticalAlign={sideLegend ? "middle" : legendPosition}
      align={sideLegend ? legendPosition : "center"}
      wrapperStyle={{ fontSize: scaledFont(12, st), [legendPosition === "top" ? "paddingBottom" : "paddingTop"]: 8 }}
    />
  );
  const axisProps = { tick: { fontSize: scaledFont(11, st), fill: "#5f6470" }, tickLine: false, axisLine: { stroke: "#d9dce3" } };
  const showLabels = st.showLabels === true;
  const labelFormatter = (value) => formatValue(value, format, roundToInteger, st);
  const labelProps = { fontSize: scaledFont(10, st), fill: "#3c4d6e", formatter: labelFormatter };

  const percentStack = chart.type === "stacked_bar_100";
  const stacked = percentStack || chart.type === "stacked_bar";
  const yTick = percentStack
    ? (value) => `${Math.round(value * 100)}%`
    : format === "percent" ? (value) => `${value}%`
      : (value) => roundToInteger && Math.abs(value) < 10000 ? formatInteger(value) : compactFormat.format(value);
  const yAxis = <YAxis {...axisProps} axisLine={false} tickFormatter={yTick} width={Math.round(56 * Math.max(1, st.fontScale))}
    allowDecimals={!roundToInteger || percentStack} domain={percentStack ? [0, 1] : undefined} />;
  const xAxis = <XAxis dataKey="x" {...axisProps} interval="preserveStartEnd" minTickGap={8} />;
  const grid = <CartesianGrid stroke="#eceef2" vertical={false} />;
  const showLegend = legend && (series.length > 1 || chart.series);
  const chartMargin = { top: showLabels ? 20 : 8, right: 16, left: 0, bottom: 0 };

  if (chart.type === "pie" || chart.type === "donut") {
    const colorFor = colorAssigner(st, { otherColor, isOther: isTrailing });
    const slices = data.map((point) => ({ name: point.x, value: point.s0, color: colorFor(point.x) }));
    return <RechartsViewportDialog
      analysis={analysis}
      data={data}
      st={st}
      axisCategories={false}
      renderChart={(width, height) => {
        const outerRadius = Math.min(160, width * 0.32, height * 0.32);
        return (
          <ResponsiveContainer width={width} height={height}>
            <PieChart>
              <Pie data={slices} dataKey="value" nameKey="name" innerRadius={chart.type === "donut" ? outerRadius * 0.5 : 0} outerRadius={outerRadius} paddingAngle={1} isAnimationActive={false}
                label={showLabels ? ({ value }) => labelFormatter(value) : false}
                labelLine={showLabels}
                style={{ fontSize: scaledFont(11, st) }}>
                {slices.map((slice) => (
                  <Cell key={slice.name} fill={slice.color} />
                ))}
              </Pie>
              {tooltip}
              {legend}
            </PieChart>
          </ResponsiveContainer>
        );
      }}
    />;
  }

  if (chart.type === "line") {
    return (
      <RechartsViewportDialog
        analysis={analysis}
        data={data}
        st={st}
        renderChart={(width, height) => (
          <ResponsiveContainer width={width} height={height}>
            <LineChart data={data} margin={chartMargin}>
              {grid}{xAxis}{yAxis}{tooltip}{showLegend && legend}
              {series.map((item) => (
                <Line key={item.key} dataKey={item.key} name={item.name} stroke={item.color} strokeWidth={2} dot={false} isAnimationActive={false}>
                  {showLabels && <LabelList dataKey={item.key} position="top" {...labelProps} />}
                </Line>
              ))}
            </LineChart>
          </ResponsiveContainer>
        )}
      />
    );
  }
  return (
    <RechartsViewportDialog
      analysis={analysis}
      data={data}
      st={st}
      renderChart={(width, height) => (
        <ResponsiveContainer width={width} height={height}>
          <BarChart data={data} margin={chartMargin} stackOffset={percentStack ? "expand" : undefined}>
            {grid}{xAxis}{yAxis}{tooltip}{showLegend && legend}
            {series.map((item) => (
              <Bar
                key={item.key}
                dataKey={item.key}
                name={item.name}
                fill={item.color}
                stackId={stacked ? "stack" : undefined}
                maxBarSize={48}
                isAnimationActive={false}
              >
                {!chart.series && st.custom.size > 0 && data.map((point) => (
                  <Cell key={point.x} fill={customColor(st, point.x) ?? item.color} />
                ))}
                {showLabels && (
                  <LabelList dataKey={item.key} position={stacked ? "center" : "top"} {...labelProps}
                    fill={stacked ? readableText(item.color) : labelProps.fill} />
                )}
              </Bar>
            ))}
          </BarChart>
        </ResponsiveContainer>
      )}
    />
  );
}

function downloadCsv(analysis) {
  const escape = (value) => {
    const text = value === null || value === undefined ? "" : String(value);
    return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const lines = [analysis.columns, ...analysis.rows].map((row) => row.map(escape).join(","));
  const blob = new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${analysis.title.replace(/[\\/:*?"<>|]/g, "_") || "analysis"}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

export default function AnalysisResult({ analysis }) {
  const hasChart = analysis.chart.type === "hit_list"
    ? Boolean(analysis.chart.hit_periods?.length)
    : analysis.chart.type !== "table" && analysis.rows.length > 0;
  const tableRows = analysis.rows.slice(0, maxTableRows);
  const st = resolveStyle(analysis.style);
  const table = (
    <div className="data-table-wrap">
      <table className="data-table">
        <thead><tr>{analysis.columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>
          {tableRows.map((row, rowIndex) => (
            <tr key={rowIndex}>
              {row.map((value, index) => (
                <td key={index} className={typeof value === "number" ? "numeric" : undefined}>
                  {formatCell(value, isIntegerColumn(analysis, analysis.columns[index]), st)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );

  return (
    <section className="analysis" aria-label={`分析結果: ${analysis.title}`}>
      <h3 className="analysis-title">{analysis.title}</h3>
      {hasChart ? <div className="analysis-chart"><ChartView analysis={analysis} /></div> : table}
      <div className="analysis-meta">
        <span>
          {analysis.row_count.toLocaleString("ja-JP")}行{analysis.truncated ? "（上限で打ち切り）" : ""}
          {analysis.rows.length > maxTableRows && !hasChart ? `・表は先頭${maxTableRows}行を表示` : ""}
        </span>
        <button type="button" className="text-button" onClick={() => downloadCsv(analysis)}>CSVをダウンロード</button>
      </div>
      {analysis.integer_columns?.length > 0 && (
        <p className="analysis-note">台数・売上金額は画面表示のみ四捨五入しています。CSVは丸める前の値です。</p>
      )}
      {hasChart && (
        <details className="analysis-details">
          <summary>データを表示</summary>
          {table}
          {analysis.rows.length > maxTableRows && <p className="analysis-note">先頭{maxTableRows}行を表示しています。全件はCSVでダウンロードできます。</p>}
        </details>
      )}
      <details className="analysis-details">
        <summary>実行したSQLを表示</summary>
        <pre className="sql-block"><code>{analysis.sql}</code></pre>
      </details>
    </section>
  );
}
