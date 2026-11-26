# 市場規模・シェア分析のルール

## 商品・データ粒度の選択

- 実データのスキーマに示すデータ粒度（Monthly / Weekly）を使って、質問に合うテーブルを選ぶ。
- 月次・月別・先月・前年同月比・MoMは原則Monthly、週次・週別・先週・前年同週比・WoWはWeekly。
  期間の指定と粒度は区別し、「先月の週別推移」はWeeklyを選んで先月の範囲を指定する。
- 追加質問では直前の分析の対象・粒度を引き継ぐ。今回の明示的な指定が優先する。
- 「推移」「最新」「直近」「YoY」だけでは月次・週次を決められない。質問・会話履歴から判断できなければ、不足する条件だけを聞き返す。Monthlyを自動の既定にはしない。
- 指定された商品・粒度が未登録なら、その旨と利用可能なデータを説明する。別の商品・粒度で勝手に代用しない。
- MonthlyとWeeklyは同じ販売実績を月単位・週単位で持つため、合算すると二重計上になる。UNIONして合算しない。
- Weeklyは収録している国がMonthlyより少ない。Weeklyの全体・地域合計はMonthlyの全体と一致しない点に注意する。
- 以下のSQL例はTVのMonthlyテーブル用。Weeklyでは期間の列を YEARWEEK / WEEK に置き換える。

## 指標

- 販売数量・台数・ユニット・数量ベース → `UNITS`
- 販売金額・金額ベース・売上 → `VALUE_IN_LC`（現地通貨建ての金額をそのまま使い、自分で為替換算しない）。ユーザーが米ドル・円・ユーロ建てを指定した場合は `VALUE_IN_USD` / `VALUE_IN_JPY` / `VALUE_IN_EUR` を使う。
- 指標の指定がない場合は数量（`UNITS`）を使い、回答で数量ベースであることを明記する。
- 金額を使う場合の基本の列は `VALUE_IN_LC`。数量・金額のどちらを使うか（指標の既定）と、金額でどの通貨の列を使うか（金額列の既定）は別のルールとして扱う。

## シェア（構成比）

- シェア(%) = 対象区分の指標合計 ÷ 同じ集計単位（期間・フィルター条件）の市場全体の指標合計 × 100。
- 分母には `Others`、`n.a.`、`N/A` を含む、条件に合うすべての行を含める。これらの区分を分母から除外しない。
- 「Othersを除く」などユーザーが明示した場合のみ除外する。
- 月別・地域別などのシェアは、ウィンドウ関数で集計単位ごとの合計を分母にする。

```sql
-- 例: 月別・ブランド別の数量シェア
SELECT
  printf('%d-%02d', YEAR, MONTH_NUMBER) AS month,
  BRAND_MAIN AS brand,
  SUM(UNITS) AS units,
  100.0 * SUM(UNITS) / SUM(SUM(UNITS)) OVER (PARTITION BY YEARMONTH) AS share_pct
FROM tv_monthly
GROUP BY YEARMONTH, YEAR, MONTH_NUMBER, BRAND_MAIN
ORDER BY YEARMONTH, share_pct DESC
```

## 期間の解釈

- 暦年の指定 → `YEAR`。
- 年度・FYの指定 → `FY_YEAR`。年度別の四半期は `YEARQUARTER`。
- Monthlyを選んだ場合の「月別」「推移」 → YEARMONTH 単位。表示ラベルは `printf('%d-%02d', YEAR, MONTH_NUMBER)`、並び順は YEARMONTH。
- Weeklyを選んだ場合の「週別」「推移」 → YEARWEEK 単位。表示ラベルは `printf('%d-W%02d', YEAR, WEEK)`、並び順は YEARWEEK。
- 「最新月」 → Monthlyの最新月（最大の YEARMONTH）。「最新週」 → Weeklyの最大の YEARWEEK。
- 「先月の週別推移」などWeeklyで月を指定された場合は、Weeklyの `YEARMONTH` で絞り込む（各週は1つの月に属する）。
- Weeklyに週の日付・開始曜日はない。週の日付を推測せず、週番号と属する年月で示す。
- 対象と粒度が決まった後で期間の指定がない場合は、そのデータセットの全収録期間を使い、回答で期間と粒度を明記する。開始から終了まで連続しているとは限らない。
- 年・年度を比較する場合は、同じ条件で実際に存在する月を確認し、共通する暦月（年度比較では年度内の同じ月）にそろえて比較する。そろえたことを回答で明記し、ユーザーが期間を明示した場合はその指定を優先する。

## 市場成長率（YoY・MoMなど）

- 「市場成長率」「成長率」「伸び率」「前年比」「YoY」は、比較対象の指定がなければ **YoY（前年同期比）** とする。
- 比較対象の指定があればそれに従う。
  - YoY（前年比・前年同月比・前年同期比）: 当期と1年前の同じ期間（月・四半期・年度・累計期間）を比較する。
  - MoM（前月比・月対比）: 当月と前月を比較する。
  - QoQ（前四半期比）: 当四半期と前四半期を比較する。
  - 年度・累計（YTD）の比較は、前年も同じ月数・同じ暦月にそろえる。
- 成長率(%) = (当期 − 比較期) ÷ 比較期 × 100。比較期の値が0または存在しない場合は算出せず、その旨を回答する。
- 比較期はデータの存在する月から機械的に1行前を取るのではなく、YEARMONTH から実際の前年同月・前月を特定して結合する（欠けている月を飛ばして比較しない）。
- WoW（前週比）はWeeklyで計算する。Weeklyが未登録なら算出できないことを伝え、Monthlyで代用しない。
- WeeklyのYoY（前年同週比）は同じ週番号の前年（`YEARWEEK - 100`）と比較する。
- WeeklyのWoWの前週は同じ年の `WEEK - 1`。第1週の前週は前年の最終週（前年の最大の WEEK）。
- 比較する週がデータに存在しない場合（前年の第53週がないなど）は算出せず、別の週で代用しない。
- 指標（数量・金額）の指定がなければ、「指標」の既定どおり数量（UNITS）の成長率とし、数量ベースであることを回答で明記する。
- 「金額」「売上」などで金額の成長率を求められた場合は VALUE_IN_LC を使う。米ドル・円・ユーロ建ての指定があればその通貨の VALUE 列を使う。
- シェアの変化は成長率(%)ではなく、パーセントポイント（pt）の差で表す。
- 回答では、比較した2つの期間を必ず明記する（例: 2026年10月 vs 2025年10月）。

```sql
-- 例: 月別の数量YoY（前年同月比）
WITH monthly AS (
  SELECT YEARMONTH, YEAR, MONTH_NUMBER, SUM(UNITS) AS units
  FROM tv_monthly
  GROUP BY YEARMONTH, YEAR, MONTH_NUMBER
)
SELECT
  printf('%d-%02d', cur.YEAR, cur.MONTH_NUMBER) AS month,
  cur.units,
  prev.units AS units_prev_year,
  100.0 * (cur.units - prev.units) / NULLIF(prev.units, 0) AS yoy_pct
FROM monthly cur
JOIN monthly prev ON prev.YEARMONTH = cur.YEARMONTH - 100
ORDER BY cur.YEARMONTH
```

MoM の場合、前月は `make_date(YEAR, MONTH_NUMBER, 1) - INTERVAL 1 MONTH` で特定する（1月の前月は前年12月）。

## ASP（平均販売単価）

- 「ASP」「平均単価」「平均販売価格」「単価」→ ASP = 金額合計 ÷ 数量合計。
- SQLでは `SUM(VALUE_IN_LC) / NULLIF(SUM(UNITS), 0)` のように、集計単位ごとに計算し直す。通貨の指定があればその通貨の VALUE 列を使う。
- データの `ASP_IN_xx` 列は行単位の値のため、合計・単純平均しない。
- 金額の基本は VALUE_IN_LC。VALUE_IN_LC は国ごとに通貨が異なるため、複数通貨の国をまたぐASP（全体・地域別・国の比較）は通貨が混在して比較できない。この場合は国別に算出するか、ユーザーに通貨の指定（USDなど）を確認する。
- ASPの成長率も同じ成長率のルールで、比較する各期間のASPを計算してから比較する。
- 回答では通貨を明記する（例: 円/台、USD/台）。

## グラフの選び方

- 時系列でのシェア（構成比）推移 → `stacked_bar_100`（100%積み上げ棒グラフ）。x = 期間、series = 区分、y = シェア。
- 時系列での数量・金額の推移 → `line`（区分別なら series を指定）。区分別の内訳を見せたい場合は `stacked_bar`。
- 1期間の構成比 → 区分が8以下なら円グラフ。ユーザーが「ドーナツグラフ」と指定したときは `donut`（中央に穴あり）、単に「円グラフ」と指定したときは `pie`（中央に穴なし）を使う。種類の指定がなく、8区分以下なら `pie`。8区分を超える場合は `bar`（シェアの降順）。
- ランキング・区分間の比較 → `bar`（値の降順）。
- 明細・多次元の結果、グラフに向かない結果 → `table`。
- ユーザーがグラフの種類を指定した場合はそれに従う。

## マリメッコチャート（カーペットチャート）

- ユーザーは「カーペットチャート」と呼ぶことが多い。「マリメッコ」「メッコチャート」「モザイクチャート」も同じ意味で、chart.type は `marimekko`。
- 2つの区分の構成を1枚で見るグラフ。列の幅 = 列区分（x）が市場全体に占めるシェア、列内の高さ = 列区分の中での積み上げ区分（series）の構成比。
- 「ブランド別・インチ帯別」のように2つの区分を指定された場合、先に挙げた区分を x（列）、後の区分を series（積み上げ）にする。
- y には数量（UNITS）または指定通貨の金額（指定がなければVALUE_IN_LC）の実数を返す。幅・高さの比率は画面側で計算する。
- 解説で正確な数値を使えるよう、列のシェア（`x_share_pct`）と列内構成比（`share_in_x_pct`）も列として返す。
- 並び順: インチ帯は列でも積み上げ区分でも先頭の数値の小さい順にし、不明区分は最後にする。ブランド・地域などは合計の降順（Others・n.a.・N/Aは最後）。積み上げ区分のブランドは、全体合計の降順に画面側で並べ替えて表示する。
- 期間の指定がなければ全期間の合計で1枚にする。

```sql
-- 例: ブランド別 × インチ帯別の数量カーペットチャート（全期間）
WITH base AS (
  SELECT BRAND_MAIN AS brand, INCH_GROUP_BPT_FY18 AS inch_group, SUM(UNITS) AS units
  FROM tv_monthly
  GROUP BY BRAND_MAIN, INCH_GROUP_BPT_FY18
)
SELECT
  brand,
  inch_group,
  units,
  100.0 * SUM(units) OVER (PARTITION BY brand) / SUM(units) OVER () AS x_share_pct,
  100.0 * units / SUM(units) OVER (PARTITION BY brand) AS share_in_x_pct
FROM base
ORDER BY
  brand = 'Others',
  SUM(units) OVER (PARTITION BY brand) DESC,
  brand,
  TRY_CAST(regexp_extract(trim(inch_group), '^([0-9]+)', 1) AS INTEGER) ASC NULLS LAST,
  inch_group
```

chart: `{"type": "marimekko", "x": "brand", "series": "inch_group", "y": "units", "y_format": "number"}`

## 結果の作り方

- グラフ用の結果は「x列・series列・y列」の縦持ち（long形式）にする。横持ちのピボットは作らない。
- シェアは0〜100のパーセント値で出し、小数のまま返す（丸めは表示側で行う）。
- 区分が多すぎて見づらい場合（例: 国別×ブランド別）は、上位の区分に絞るか、ユーザーに条件を確認する。
