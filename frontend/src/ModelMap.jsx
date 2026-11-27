import { useMemo, useRef, useState } from "react";
import { buildModelMap } from "./modelMap.js";
import { formatInteger, isIntegerColumn } from "./numberFormat.js";
import { formatNumber, resolveStyle } from "./chartStyle.js";

const numberFormat = new Intl.NumberFormat("ja-JP", { maximumFractionDigits: 20 });

function label(value) {
  if (value === null || value === undefined) return "（不明）";
  return value === "" ? "（空欄）" : String(value);
}

function ModelMapTable({ analysis, data, zoom, setZoom, expanded = false, onExpand }) {
  const { chart } = analysis;
  const roundToInteger = chart.y_format !== "percent" && isIntegerColumn(analysis, chart.y);
  const st = resolveStyle(analysis.style);
  const decimals = chart.y_format === "percent" ? st.percentDecimals : st.numberDecimals;
  const formatValue = (value) => {
    if (roundToInteger) return formatInteger(value);
    return decimals === null ? numberFormat.format(value) : formatNumber(value, { ...st, numberDecimals: decimals });
  };
  const rowStarts = data.rowHeaders.map((level) => new Map(level.map((group) => [group.start, group])));
  return (
    <div className="model-map">
      <p className="heatmap-context">{chart.context}</p>
      <div className="chart-viewport-toolbar">
        <div className="marimekko-controls" aria-label="モデルマップの表示倍率">
          <button type="button" aria-label="モデルマップを縮小" disabled={zoom <= 0.5} onClick={() => setZoom(Math.max(0.5, zoom - 0.25))}>−</button>
          <span className="marimekko-zoom-value" aria-live="polite">{Math.round(zoom * 100)}%</span>
          <button type="button" aria-label="モデルマップを拡大" disabled={zoom >= 2} onClick={() => setZoom(Math.min(2, zoom + 0.25))}>＋</button>
          {!expanded && <button type="button" className="marimekko-expand" onClick={onExpand}>拡大して見る</button>}
        </div>
      </div>
      <div className="chart-viewport-scroll model-map-scroll" role="region" tabIndex={0} aria-label="モデルマップ。左右・上下にスクロールできます。"
        style={st.height && !expanded ? { height: st.height } : undefined}>
        <table className="model-map-table" style={{ fontSize: `${13 * zoom * st.fontScale}px` }}>
          <thead>
            {data.columnHeaders.map((groups, level) => (
              <tr key={chart.column_dimensions[level]}>
                {level === 0 && (
                  <th rowSpan={chart.column_dimensions.length} colSpan={chart.row_dimensions.length}>
                    行：{chart.row_dimensions.join(" → ")}<br />列：{chart.column_dimensions.join(" → ")}
                  </th>
                )}
                {groups.map((group) => (
                  <th key={group.key} colSpan={group.span} scope={group.span > 1 ? "colgroup" : "col"}>
                    {label(group.value)}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {data.rowLeaves.map((rowPath, rowIndex) => (
              <tr key={JSON.stringify(rowPath)}>
                {rowStarts.map((starts, level) => {
                  const group = starts.get(rowIndex);
                  return group && <th key={level} rowSpan={group.span} scope={group.span > 1 ? "rowgroup" : "row"}>{label(group.value)}</th>;
                })}
                {data.columnLeaves.map((columnPath) => {
                  const key = JSON.stringify([rowPath, columnPath]);
                  const entries = data.cells.get(key);
                  return (
                    <td key={key}>
                      {entries?.map((entry) => (
                        <div className="model-map-entry" key={JSON.stringify(entry.model)}>
                          {label(entry.model)}{chart.y !== null && ` (${entry.value === null ? "—" : formatValue(entry.value)}${entry.value !== null && chart.y_format === "percent" ? "%" : ""})`}
                        </div>
                      ))}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="heatmap-legend">空欄は該当データなし。数値の「—」は算出できない値です。</p>
    </div>
  );
}

export default function ModelMap({ analysis }) {
  const dialogRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(1);
  const data = useMemo(() => buildModelMap(analysis), [analysis]);
  const props = { analysis, data, zoom, setZoom };
  function openDialog() {
    setExpanded(true);
    dialogRef.current?.showModal();
  }
  return (
    <>
      <ModelMapTable {...props} onExpand={openDialog} />
      <dialog className="chart-dialog" ref={dialogRef} aria-label={`${analysis.title}の拡大表示`} onClose={() => setExpanded(false)}>
        <div className="chart-dialog-header">
          <h2>{analysis.title}</h2>
          <button type="button" className="marimekko-expand" onClick={() => dialogRef.current?.close()}>閉じる</button>
        </div>
        {expanded && <ModelMapTable {...props} expanded />}
      </dialog>
    </>
  );
}
