-- 既存の knowledge.ai_view_columns にTV週次の初期列設定を追加します。
-- tv_weekly の設定が既に1件でもある場合は追加せず、既存の編集内容を保持します。

INSERT INTO dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
  (dataset_id, ordinal, column_name, data_type, description, enabled, updated_at, updated_by)
SELECT 'tv_weekly', ordinal, column_name, data_type, description, true, current_timestamp(), current_user()
FROM VALUES
  (1, 'PERIOD', 'STRING', '週が属する販売年月（英語月略称＋西暦）'),
  (2, 'YEAR', 'INT', '週が属する年（暦年）'),
  (3, 'MONTH', 'STRING', '週が属する月（英語月略称）'),
  (4, 'MONTH_NUMBER', 'INT', '週が属する月（1〜12）'),
  (5, 'WEEK', 'INT', 'その年の週番号。年ごとに1から振り直す'),
  (6, 'YEARWEEK', 'INT', '販売年週（YYYYWW）。週の特定と並び順に使う'),
  (7, 'QUARTER', 'STRING', '週が属する会計年度基準の四半期（4〜6月=1Q、1〜3月=4Q）'),
  (8, 'YEARMONTH', 'INT', '週が属する販売年月（YYYYMM）'),
  (9, 'YEARQUARTER', 'STRING', '週が属する会計年度＋四半期'),
  (10, 'FY_YEAR', 'INT', '週が属する会計年度（4月始まり、年度開始年）'),
  (11, 'AREA', 'STRING', '販売地域'),
  (12, 'LOCATION', 'STRING', '販売国・地域'),
  (13, 'PRODUCTGROUP', 'STRING', 'TV販売実績の商品グループ区分。指定がなければすべて含める'),
  (14, 'PANEL_TYPE', 'STRING', 'ディスプレイ表示技術（LCD、OLED、Mini LEDなど）'),
  (15, 'BRAND_MAIN', 'STRING', '主要ブランド。小規模ブランドはOthers'),
  (16, 'UNITS', 'DOUBLE', '販売台数。週次には小数を含むため、そのままSUMで集計する'),
  (17, 'VALUE_IN_LC', 'DOUBLE', '現地通貨建ての販売金額。国をまたいだ合計は通貨が混在する'),
  (18, 'INCH_GROUP_BPT_FY18', 'STRING', '画面サイズの区分'),
  (19, 'ON_OFF', 'STRING', '販売チャネル（online / offline / n.a.）'),
  (20, 'MODEL', 'STRING', '型番。<Others>・<Tradebrand & Exclusive>・Suppressedは集約・非公開区分'),
  (21, 'BRAND_ALL', 'STRING', '型番に対応するブランド。TRADEBRAND=小規模・非メジャーブランド'),
  (22, 'CURVED', 'STRING', '画面の形状（NOT CURVED / CURVED / BENDABLE）'),
  (23, 'RESOLUTION', 'STRING', '画面解像度（2K / 4K / 8K、n.a.=不明）'),
  (24, 'DISPLAY_SIZE', 'DOUBLE', '画面サイズ（インチ）'),
  (25, 'REFRESH_RATE', 'STRING', 'リフレッシュレート（例: 120Hz）'),
  (26, 'SERIES', 'STRING', '製品シリーズ名称。n.a.=不明'),
  (27, 'LINE_UP_YEAR', 'STRING', 'モデルのリリース年。n.a.=不明'),
  (28, 'LINE_UP_MONTH', 'STRING', 'モデルのリリース月（英語月略称）。n.a.=不明'),
  (29, 'CURRENCY', 'STRING', '現地通貨コード'),
  (30, 'PRICE_RANGE_IN_LC', 'STRING', '価格帯区分（現地通貨）。先頭アルファベット順が高価格順'),
  (31, 'PRICE_RANGE_IN_USD', 'STRING', '価格帯区分（米ドル）。先頭アルファベット順が高価格順'),
  (32, 'PRICE_RANGE_IN_JPY', 'STRING', '価格帯区分（日本円）。先頭アルファベット順が高価格順'),
  (33, 'PRICE_RANGE_IN_EUR', 'STRING', '価格帯区分（ユーロ）。先頭アルファベット順が高価格順'),
  (34, 'RATE_IN_JPY', 'DOUBLE', '現地通貨1単位あたりの日本円額'),
  (35, 'RATE_IN_USD', 'DOUBLE', '1米ドルあたりの日本円額'),
  (36, 'RATE_IN_EUR', 'DOUBLE', '1ユーロあたりの日本円額'),
  (37, 'VALUE_IN_USD', 'DOUBLE', '米ドル建ての販売金額'),
  (38, 'VALUE_IN_EUR', 'DOUBLE', 'ユーロ建ての販売金額'),
  (39, 'VALUE_IN_JPY', 'DOUBLE', '日本円建ての販売金額'),
  (40, 'ASP_IN_LC', 'DOUBLE', '行単位の平均単価（現地通貨）。集計時はSUM(VALUE)/SUM(UNITS)で再計算'),
  (41, 'ASP_IN_USD', 'DOUBLE', '行単位の平均単価（米ドル）。集計時はSUM(VALUE)/SUM(UNITS)で再計算'),
  (42, 'ASP_IN_EUR', 'DOUBLE', '行単位の平均単価（ユーロ）。集計時はSUM(VALUE)/SUM(UNITS)で再計算'),
  (43, 'ASP_IN_JPY', 'DOUBLE', '行単位の平均単価（日本円）。集計時はSUM(VALUE)/SUM(UNITS)で再計算')
AS weekly(ordinal, column_name, data_type, description)
WHERE NOT EXISTS (
  SELECT 1
  FROM dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
  WHERE dataset_id = 'tv_weekly'
);

SELECT ordinal, column_name, data_type, description, enabled
FROM dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns
WHERE dataset_id = 'tv_weekly'
ORDER BY ordinal;
