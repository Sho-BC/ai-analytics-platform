import { useMemo, useRef, useState } from "react";
import { buildPriceMap } from "./priceMap.js";
import { formatInteger } from "./numberFormat.js";
import { formatNumber, formatPercent, percentDigits, readableText, resolveStyle } from "./chartStyle.js";

const fields = [
  ["model", "Model"], ["asp", "ASP"], ["units", "Unit"],
  ["unit_share", "Unit Share"], ["value_share", "Value Share"], ["panel", "Panel"],
];

function label(value) {
  if (value === null || value === undefined) return "（不明）";
  return value === "" ? "（空欄）" : String(value);
}

function display(value, field, st) {
  if (value === null || value === undefined) return "—";
  if (field === "unit_share" || field === "value_share") return formatPercent(value, st);
  if (field === "asp") return formatNumber(value, st, 2);
  if (field === "units") return formatInteger(value);
  return label(value);
}

const changeFields = { asp: ["asp_change_pct", "%"], units: ["units_change_pct", "%"],
  unit_share: ["unit_share_diff", "pt"], value_share: ["value_share_diff", "pt"] };
const statusLabels = { new: "新規", band_changed: "価格帯変更" };

function Change({ value, suffix, st }) {
  if (value === null || value === undefined) return <span className="price-map-change">—</span>;
  const digits = percentDigits(st);
  const rounded = Number(value.toFixed(digits));
  if (rounded === 0) return <span className="price-map-change">{`${(0).toFixed(digits)}${suffix}`}</span>;
  const color = `rgb(${(rounded > 0 ? st.positive : st.negative).join(",")})`;
  return <span className="price-map-change" style={{ color }}>{`${rounded > 0 ? "+" : "−"}${Math.abs(rounded).toFixed(digits)}${suffix}`}</span>;
}

function cellContent(row, field, indexes, st, comparing) {
  const main = display(row[indexes.get(field)], field, st);
  if (!comparing) return main;
  if (field === "model") {
    const status = statusLabels[row[indexes.get("compare_status")]];
    return <>{main}{status && <span className="price-map-status">{status}</span>}</>;
  }
  const change = changeFields[field];
  if (!change || row[indexes.get("compare_status")] === "new") return main;
  return <>{main}<Change value={row[indexes.get(change[0])]} suffix={change[1]} st={st} /></>;
}

function PriceMapTable({ analysis, data, zoom, setZoom, expanded = false, onExpand }) {
  const comparing = analysis.columns.includes("compare_status");
  const indexes = new Map([...fields.map(([field]) => field), ...Object.values(changeFields).map(([field]) => field), "compare_status"]
    .map((field) => [field, analysis.columns.indexOf(field)]));
  const st = resolveStyle(analysis.style);
  return (
    <div className="price-map">
      <p className="heatmap-context">{analysis.chart.context}</p>
      <p className="heatmap-context">国・地域：{analysis.chart.price_country}、通貨：{analysis.chart.price_currency}。価格帯は表示通貨によるモデル平均ASPで判定。シェアの分母は対象市場全体。</p>
      {comparing && (
        <p className="heatmap-context">比較基準：{analysis.chart.compare_label}。各数値の下に差分を表示（Unit・ASPは増減率、Shareはpt差）。価格帯は当期のASPで判定。</p>
      )}
      {analysis.chart.warnings?.map((warning) => <p className="world-map-warning" role="status" key={warning}>{warning}</p>)}
      {data.missingBrands.length > 0 && (
        <p className="world-map-warning" role="status">指定したブランドが表示結果にありません：{data.missingBrands.join("、")}。</p>
      )}
      <div className="chart-viewport-toolbar">
        <div className="marimekko-controls" aria-label="PriceMapの表示倍率">
          <button type="button" aria-label="PriceMapを縮小" disabled={zoom <= 0.5} onClick={() => setZoom(Math.max(0.5, zoom - 0.25))}>−</button>
          <span className="marimekko-zoom-value" aria-live="polite">{Math.round(zoom * 100)}%</span>
          <button type="button" aria-label="PriceMapを拡大" disabled={zoom >= 2} onClick={() => setZoom(Math.min(2, zoom + 0.25))}>＋</button>
          {!expanded && <button type="button" className="marimekko-expand" onClick={onExpand}>拡大して見る</button>}
        </div>
      </div>
      <div className="chart-viewport-scroll price-map-scroll" role="region" tabIndex={0} aria-label="PriceMap。左右・上下にスクロールできます。"
        style={st.height && !expanded ? { height: st.height } : undefined}>
        <table className={`price-map-table${st.priceMapBandColor ? " price-map-custom-band" : ""}`} style={{
          fontSize: `${13 * zoom * st.fontScale}px`,
          ...(st.priceMapBandColor ? {
            "--price-map-band-color": st.priceMapBandColor,
            "--price-map-band-text-color": readableText(st.priceMapBandColor),
          } : {}),
        }}>
          <thead>
            <tr>
              <th rowSpan={2}>価格帯</th>
              {data.brands.map((brand) => <th scope="colgroup" colSpan={fields.length} key={JSON.stringify(brand)}>{label(brand)}</th>)}
            </tr>
            <tr>
              {data.brands.flatMap((brand) => fields.map(([field, name]) => (
                <th scope="col" key={JSON.stringify([brand, field])}>{name}</th>
              )))}
            </tr>
          </thead>
          {data.bands.map((band) => {
            const brandCells = data.brands.map((brand) => data.cells.get(JSON.stringify([band, brand])) ?? []);
            const rowCount = Math.max(1, ...brandCells.map((cell) => cell.length));
            return (
              <tbody key={JSON.stringify(band)}>
                {Array.from({ length: rowCount }, (_, index) => (
                  <tr key={index}>
                    {index === 0 && <th rowSpan={rowCount} scope="rowgroup">{band === null ? "価格帯不明" : band}</th>}
                    {brandCells.flatMap((cell, brandIndex) => fields.map(([field]) => {
                      const row = cell[index];
                      return <td key={JSON.stringify([data.brands[brandIndex], field])} className={["asp", "units", "unit_share", "value_share"].includes(field) ? "numeric" : undefined}>
                        {row ? cellContent(row, field, indexes, st, comparing) : ""}
                      </td>;
                    }))}
                  </tr>
                ))}
              </tbody>
            );
          })}
        </table>
      </div>
      <p className="heatmap-legend">「—」は算出できない値。空欄は該当するモデルがありません。{comparing && <>差分の文字色：<span style={{ color: `rgb(${st.positive.join(",")})` }}>増加</span>／<span style={{ color: `rgb(${st.negative.join(",")})` }}>減少</span>。</>}</p>
    </div>
  );
}

export default function PriceMap({ analysis }) {
  const dialogRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(1);
  const data = useMemo(() => buildPriceMap(analysis), [analysis]);
  const props = { analysis, data, zoom, setZoom };
  function openDialog() {
    setExpanded(true);
    dialogRef.current?.showModal();
  }
  return (
    <>
      <PriceMapTable {...props} onExpand={openDialog} />
      <dialog className="chart-dialog" ref={dialogRef} aria-label={`${analysis.title}の拡大表示`} onClose={() => setExpanded(false)}>
        <div className="chart-dialog-header">
          <h2>{analysis.title}</h2>
          <button type="button" className="marimekko-expand" onClick={() => dialogRef.current?.close()}>閉じる</button>
        </div>
        {expanded && <PriceMapTable {...props} expanded />}
      </dialog>
    </>
  );
}
