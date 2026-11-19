import { useEffect, useMemo, useRef, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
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

const palette = [
  "#3d5afe", "#00a3a3", "#f59e0b", "#e5484d", "#8e4ec6", "#30a46c", "#0091ff", "#f76b15",
  "#d6409f", "#6e56cf", "#12a594", "#ad7f58", "#5b5bd6", "#e54666", "#46a758", "#978365",
  "#0d74ce", "#c2298a",
];
const otherColor = "#b8bcc6";
const bandPalette = [
  "#1f2f98", "#e8743b", "#6a1b7a", "#d94fa3", "#7a52c7", "#d6a100", "#c94545", "#1c6e74",
  "#1fa64a", "#2fb8d6", "#8d6e4a", "#4a5fd1",
];
const trailingLabels = new Set(["others", "n.a.", "n/a", "other", "その他"]);
const maxTableRows = 200;
const numberFormat = new Intl.NumberFormat("ja-JP", { maximumFractionDigits: 1 });
const compactFormat = new Intl.NumberFormat("ja-JP", { notation: "compact", maximumFractionDigits: 1 });

function formatValue(value, format) {
  if (typeof value !== "number") return value ?? "";
  return format === "percent" ? `${value.toFixed(1)}%` : numberFormat.format(value);
}

function formatCell(value) {
  if (typeof value !== "number") return value ?? "";
  return Number.isInteger(value) ? value.toLocaleString("ja-JP") : numberFormat.format(value);
}

function buildChart(columns, rows, chart) {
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
  let colorIndex = 0;
  const series = names.map((name, index) => ({
    key: `s${index}`,
    name,
    color: trailingLabels.has(name.toLowerCase()) ? otherColor : palette[colorIndex++ % palette.length],
  }));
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

function buildMarimekko(columns, rows, chart) {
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
  let colorIndex = 0;
  const colors = new Map(seriesNames.map((name) => [name, isTrailing(name) ? otherColor : palette[colorIndex++ % palette.length]]));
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
  let bandColorIndex = 0;
  const bars = groupList.map((group) => {
    const share = group.total / grandTotal;
    const bandColor = isTrailing(group.name) ? otherColor : bandPalette[bandColorIndex++ % bandPalette.length];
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

function MarimekkoChart({ analysis }) {
  const { columns, rows, chart } = analysis;
  const wrapRef = useRef(null);
  const [width, setWidth] = useState(720);
  const [hover, setHover] = useState(null);
  const { bars, overall, series } = useMemo(() => buildMarimekko(columns, rows, chart), [columns, rows, chart]);

  useEffect(() => {
    const element = wrapRef.current;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(320, Math.floor(entry.contentRect.width))));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const margin = { top: 8, right: 4, left: 40 };
  const plotHeight = 300;
  const bandGap = 10;
  const bandHeight = 40;
  const overallWidth = 52;
  const overallGap = 18;
  const height = margin.top + plotHeight + bandGap + bandHeight + 4;
  const plotWidth = width - margin.left - margin.right - overallWidth - overallGap;
  const percent = (value) => `${(value * 100).toFixed(1)}%`;

  function track(event, bar, segment) {
    const bounds = wrapRef.current.getBoundingClientRect();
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
          {barWidth >= 40 && segmentHeight >= 15 && (
            <text x={x + barWidth / 2} y={y + segmentHeight / 2} dy="0.35em" textAnchor="middle" fontSize="10" fill="#fff" pointerEvents="none">
              {percent(segment.share)}
            </text>
          )}
        </g>
      );
    });
  }

  const overallX = plotWidth + overallGap;
  const bandY = plotHeight + bandGap;

  return (
    <div className="marimekko" ref={wrapRef} onMouseLeave={() => setHover(null)}>
      <ul className="marimekko-legend">
        {series.map((item) => (
          <li key={item.name}><i style={{ background: item.color }} />{item.name}</li>
        ))}
      </ul>
      <svg width={width} height={height} role="img" aria-label={`${analysis.title}のマリメッコチャート`}>
        <g transform={`translate(${margin.left},${margin.top})`}>
          {[0, 0.25, 0.5, 0.75, 1].map((tick) => (
            <g key={tick} transform={`translate(0,${plotHeight * (1 - tick)})`}>
              <line x2={plotWidth} stroke="#eceef2" />
              <text x={-8} dy="0.32em" textAnchor="end" fontSize="11" fill="#5f6470">{tick * 100}%</text>
            </g>
          ))}
          {bars.map((bar) => {
            const x = bar.start * plotWidth;
            const barWidth = bar.share * plotWidth;
            const fullLabel = barWidth >= Math.max(40, bar.name.length * 6.6 + 8);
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
                  <text x={x + barWidth / 2} y={bandY + 16} textAnchor="middle" fontSize="11" fill="#fff" pointerEvents="none">
                    {bar.name}
                    <tspan x={x + barWidth / 2} dy="14">{percent(bar.share)}</tspan>
                  </text>
                ) : barWidth >= 12 && (
                  <text x={x + barWidth / 2} y={bandY + bandHeight / 2} dy="0.35em" textAnchor="middle" fontSize="11" fill="#fff" pointerEvents="none">…</text>
                )}
              </g>
            );
          })}
          <g>
            {renderStack(overall, overallX, overallWidth)}
            <text x={overallX + overallWidth / 2} y={bandY + bandHeight / 2} dy="0.35em" textAnchor="middle" fontSize="11" fontWeight="600" fill="#3c4d6e">全体</text>
          </g>
        </g>
      </svg>
      {hover && (
        <div className="marimekko-tooltip" style={{ left: Math.min(hover.x + 14, width - 220), top: Math.max(0, hover.y - 70) }}>
          {hover.segment.band ? (
            <>
              <strong>{hover.bar.name}</strong>
              <span>数値: {numberFormat.format(hover.segment.value)}</span>
              <span>全体に占めるシェア: {percent(hover.bar.share)}</span>
            </>
          ) : (
            <>
              <strong>{hover.bar.overall ? `全体 × ${hover.segment.name}` : `${hover.bar.name} × ${hover.segment.name}`}</strong>
              <span>数値: {numberFormat.format(hover.segment.value)}</span>
              <span>{hover.bar.name}内の構成比: {percent(hover.segment.share)}</span>
              {!hover.bar.overall && <span>{hover.bar.name}のシェア: {percent(hover.bar.share)}</span>}
            </>
          )}
        </div>
      )}
      <p className="chart-caption">列の幅 = 全体に占めるシェア ／ 列内の高さ = 列内の構成比 ／ 右端 = 全体の構成比</p>
    </div>
  );
}

function ChartView({ analysis }) {
  if (analysis.chart.type === "marimekko") return <MarimekkoChart analysis={analysis} />;
  return <RechartsView analysis={analysis} />;
}

function RechartsView({ analysis }) {
  const { columns, rows, chart } = analysis;
  const { data, series } = useMemo(() => buildChart(columns, rows, chart), [columns, rows, chart]);
  const format = chart.y_format;
  const isBar = !["pie", "line"].includes(chart.type);
  const tooltip = (
    <Tooltip
      shared={!isBar}
      cursor={isBar ? false : undefined}
      labelFormatter={(label, payload) => label || payload?.[0]?.payload?.x}
      formatter={(value) => formatValue(value, format)}
      itemSorter={(item) => -(item.value ?? 0)}
      contentStyle={{ borderRadius: 8, borderColor: "#e3e5ea", fontSize: 12 }}
    />
  );
  const legend = <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12, paddingTop: 8 }} />;
  const axisProps = { tick: { fontSize: 11, fill: "#5f6470" }, tickLine: false, axisLine: { stroke: "#d9dce3" } };

  if (chart.type === "pie" || chart.type === "donut") {
    const slices = data.map((point, index) => ({ name: point.x, value: point.s0, color: palette[index % palette.length] }));
    return (
      <ResponsiveContainer width="100%" height={340}>
        <PieChart>
          <Pie data={slices} dataKey="value" nameKey="name" innerRadius={chart.type === "donut" ? 60 : 0} outerRadius={120} paddingAngle={1} isAnimationActive={false}>
            {slices.map((slice) => (
              <Cell key={slice.name} fill={trailingLabels.has(slice.name.toLowerCase()) ? otherColor : slice.color} />
            ))}
          </Pie>
          {tooltip}
          {legend}
        </PieChart>
      </ResponsiveContainer>
    );
  }

  const percentStack = chart.type === "stacked_bar_100";
  const stacked = percentStack || chart.type === "stacked_bar";
  const yTick = percentStack
    ? (value) => `${Math.round(value * 100)}%`
    : format === "percent" ? (value) => `${value}%` : (value) => compactFormat.format(value);
  const yAxis = <YAxis {...axisProps} axisLine={false} tickFormatter={yTick} width={56} domain={percentStack ? [0, 1] : undefined} />;
  const xAxis = <XAxis dataKey="x" {...axisProps} interval="preserveStartEnd" minTickGap={8} />;
  const grid = <CartesianGrid stroke="#eceef2" vertical={false} />;
  const showLegend = series.length > 1 || chart.series;

  if (chart.type === "line") {
    return (
      <ResponsiveContainer width="100%" height={360}>
        <LineChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
          {grid}{xAxis}{yAxis}{tooltip}{showLegend && legend}
          {series.map((item) => (
            <Line key={item.key} dataKey={item.key} name={item.name} stroke={item.color} strokeWidth={2} dot={false} isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    );
  }

  return (
    <ResponsiveContainer width="100%" height={380}>
      <BarChart data={data} margin={{ top: 8, right: 16, left: 0, bottom: 0 }} stackOffset={percentStack ? "expand" : undefined}>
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
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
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
  const hasChart = analysis.chart.type !== "table" && analysis.rows.length > 0;
  const tableRows = analysis.rows.slice(0, maxTableRows);
  const table = (
    <div className="data-table-wrap">
      <table className="data-table">
        <thead><tr>{analysis.columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>
          {tableRows.map((row, rowIndex) => (
            <tr key={rowIndex}>
              {row.map((value, index) => (
                <td key={index} className={typeof value === "number" ? "numeric" : undefined}>{formatCell(value)}</td>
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
