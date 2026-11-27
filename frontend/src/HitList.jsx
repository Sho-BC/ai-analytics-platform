import { useMemo, useRef, useState } from "react";
import { buildHitList } from "./hitList.js";
import { formatInteger } from "./numberFormat.js";
import { formatNumber, formatPercent, readableText, resolveStyle } from "./chartStyle.js";

const label = (value) => value === null || value === undefined || value === "" ? "（不明）" : String(value);
const number = (value) => value === null || value === undefined ? "—" : formatInteger(value);
const ratio = (value, total) => value === null || total === null || total === 0 ? null : 100 * value / total;

function HitListTable({ analysis, data, zoom, setZoom, expanded = false, onExpand }) {
  const { chart } = analysis;
  const { indices } = data;
  const st = resolveStyle(analysis.style);
  const percent = (value) => value === null || value === undefined ? "—" : formatPercent(value, st);
  function card(row) {
    if (!row) return null;
    const brand = row[indices.brand];
    const background = data.brandColors.get(JSON.stringify(brand));
    return (
      <div className="hit-list-card" style={{ backgroundColor: background, color: readableText(background) }}>
        <div className="hit-list-heading"><strong>{label(brand)}</strong><strong>{label(row[indices.model])}</strong></div>
        <div>数量：{number(row[indices.units])}（{percent(row[indices.unit_share])}）</div>
        <div>金額：{number(row[indices.value])}（{percent(row[indices.value_share])}）</div>
        <div>ASP：{row[indices.asp] === null ? "—" : formatNumber(row[indices.asp], st, 2)}　／　{label(row[indices.panel])}　／　{label(row[indices.resolution])}</div>
      </div>
    );
  }
  return (
    <div className="hit-list">
      <p className="heatmap-context">{chart.context}</p>
      <p className="heatmap-context">国・地域：{chart.hit_country}、通貨：{chart.hit_currency}。{chart.rank_by === "units" ? "販売数量" : "売上金額"}の上位{chart.rank_limit}位（同順位を含む）。シェアの分母は各期間の対象市場全体。</p>
      <p className="heatmap-context">集約型番・型番非公開・型番不明は順位から除外し、市場合計には含みます。</p>
      {chart.warnings?.map((warning) => <p className="world-map-warning" role="status" key={warning}>{warning}</p>)}
      <div className="chart-viewport-toolbar">
        <div className="marimekko-controls" aria-label="ヒットリストの表示倍率">
          <button type="button" aria-label="ヒットリストを縮小" disabled={zoom <= 0.5} onClick={() => setZoom(Math.max(0.5, zoom - 0.25))}>−</button>
          <span className="marimekko-zoom-value" aria-live="polite">{Math.round(zoom * 100)}%</span>
          <button type="button" aria-label="ヒットリストを拡大" disabled={zoom >= 2} onClick={() => setZoom(Math.min(2, zoom + 0.25))}>＋</button>
          {!expanded && <button type="button" className="marimekko-expand" onClick={onExpand}>拡大して見る</button>}
        </div>
      </div>
      <div className="chart-viewport-scroll hit-list-scroll" role="region" tabIndex={0} aria-label="ヒットリスト。左右・上下にスクロールできます。"
        style={st.height && !expanded ? { height: st.height } : undefined}>
        <table className="hit-list-table" style={{ fontSize: `${13 * zoom * st.fontScale}px` }}>
          <thead><tr><th scope="col">表示順</th>{chart.hit_periods.map(({ period }) => <th scope="col" key={period}>{period}</th>)}</tr></thead>
          <tbody>
            {Array.from({ length: data.maxRows }, (_, index) => (
              <tr key={index}>
                <th scope="row">{index + 1}</th>
                {chart.hit_periods.map(({ period }) => <td key={period}>{card(data.byPeriod.get(period)[index])}</td>)}
              </tr>
            ))}
            <tr>
              <th scope="row">市場合計</th>
              {chart.hit_periods.map((period) => <td className="hit-list-summary" key={period.period}>数量：{number(period.units)}<br />金額：{number(period.value)}</td>)}
            </tr>
            <tr>
              <th scope="row">上位{chart.rank_limit}位合計<br />（同順位含む）</th>
              {chart.hit_periods.map((period) => (
                <td className="hit-list-summary" key={period.period}>
                  数量：{number(period.top_units)}（{percent(ratio(period.top_units, period.units))}）<br />
                  金額：{number(period.top_value)}（{percent(ratio(period.top_value, period.value))}）
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="heatmap-legend">「—」は算出できない値。色はブランドを示します。</p>
    </div>
  );
}

export default function HitList({ analysis }) {
  const dialogRef = useRef(null);
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(1);
  const data = useMemo(() => buildHitList(analysis), [analysis]);
  const props = { analysis, data, zoom, setZoom };
  function openDialog() {
    setExpanded(true);
    dialogRef.current?.showModal();
  }
  return (
    <>
      <HitListTable {...props} onExpand={openDialog} />
      <dialog className="chart-dialog" ref={dialogRef} aria-label={`${analysis.title}の拡大表示`} onClose={() => setExpanded(false)}>
        <div className="chart-dialog-header">
          <h2>{analysis.title}</h2>
          <button type="button" className="marimekko-expand" onClick={() => dialogRef.current?.close()}>閉じる</button>
        </div>
        {expanded && <HitListTable {...props} expanded />}
      </dialog>
    </>
  );
}
