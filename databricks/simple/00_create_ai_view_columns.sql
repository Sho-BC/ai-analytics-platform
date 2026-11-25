-- AI????????????????????SQL?????1????????????
-- ?????????????????????????02_build_ai_view ??????????????????

CREATE TABLE IF NOT EXISTS dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns (
  dataset_id STRING NOT NULL COMMENT '??????ID??: tv_monthly?????????',
  ordinal INT NOT NULL COMMENT '??????????',
  column_name STRING NOT NULL COMMENT 'Raw???????',
  data_type STRING NOT NULL COMMENT 'STRING / INT / BIGINT / DOUBLE / DECIMAL(p,s) / BOOLEAN / DATE / TIMESTAMP',
  description STRING COMMENT 'AI???????',
  enabled BOOLEAN NOT NULL COMMENT 'true ?????AI??????',
  updated_at TIMESTAMP NOT NULL,
  updated_by STRING
) COMMENT 'AI????????????????????????';

-- TV????????????Excel??40??
INSERT INTO dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns VALUES
  ('tv_monthly', 1, 'PERIOD', 'STRING', '販売年月（英語月略称＋西暦）', true, current_timestamp(), current_user()),
  ('tv_monthly', 2, 'YEAR', 'INT', '販売年（暦年）', true, current_timestamp(), current_user()),
  ('tv_monthly', 3, 'MONTH', 'STRING', '販売月（英語月略称）', true, current_timestamp(), current_user()),
  ('tv_monthly', 4, 'MONTH_NUMBER', 'INT', '販売月（1〜12）', true, current_timestamp(), current_user()),
  ('tv_monthly', 5, 'QUARTER', 'STRING', '会計年度基準の四半期（4〜6月=1Q、1〜3月=4Q）', true, current_timestamp(), current_user()),
  ('tv_monthly', 6, 'YEARMONTH', 'INT', '販売年月（YYYYMM）。月の並び順に使う', true, current_timestamp(), current_user()),
  ('tv_monthly', 7, 'YEARQUARTER', 'STRING', '会計年度＋四半期', true, current_timestamp(), current_user()),
  ('tv_monthly', 8, 'FY_YEAR', 'INT', '会計年度（4月始まり、年度開始年）', true, current_timestamp(), current_user()),
  ('tv_monthly', 9, 'AREA', 'STRING', '販売地域', true, current_timestamp(), current_user()),
  ('tv_monthly', 10, 'LOCATION', 'STRING', '販売国・地域', true, current_timestamp(), current_user()),
  ('tv_monthly', 11, 'PANEL_TYPE', 'STRING', 'ディスプレイ表示技術（LCD、OLED、Mini LEDなど）', true, current_timestamp(), current_user()),
  ('tv_monthly', 12, 'BRAND_MAIN', 'STRING', '主要ブランド。小規模ブランドはOthers', true, current_timestamp(), current_user()),
  ('tv_monthly', 13, 'UNITS', 'DOUBLE', '販売台数。SUMで集計する', true, current_timestamp(), current_user()),
  ('tv_monthly', 14, 'VALUE_IN_LC', 'DOUBLE', '現地通貨建ての販売金額。国をまたいだ合計は通貨が混在する', true, current_timestamp(), current_user()),
  ('tv_monthly', 15, 'INCH_GROUP_BPT_FY18', 'STRING', '画面サイズの区分', true, current_timestamp(), current_user()),
  ('tv_monthly', 16, 'ON_OFF', 'STRING', '販売チャネル（online / offline / n.a.）', true, current_timestamp(), current_user()),
  ('tv_monthly', 17, 'MODEL', 'STRING', '型番。<Others>・<Tradebrand & Exclusive>・Suppressedは集約・非公開区分', true, current_timestamp(), current_user()),
  ('tv_monthly', 18, 'BRAND_ALL', 'STRING', '型番に対応するブランド。TRADEBRAND=小規模・非メジャーブランド', true, current_timestamp(), current_user()),
  ('tv_monthly', 19, 'CURVED', 'STRING', '画面の形状（NOT CURVED / CURVED / BENDABLE）', true, current_timestamp(), current_user()),
  ('tv_monthly', 20, 'RESOLUTION', 'STRING', '画面解像度（2K / 4K / 8K、n.a.=不明）', true, current_timestamp(), current_user()),
  ('tv_monthly', 21, 'DISPLAY_SIZE', 'DOUBLE', '画面サイズ（インチ）', true, current_timestamp(), current_user()),
  ('tv_monthly', 22, 'REFRESH_RATE', 'STRING', 'リフレッシュレート（例: 120Hz）', true, current_timestamp(), current_user()),
  ('tv_monthly', 23, 'SERIES', 'STRING', '製品シリーズ名称。n.a.=不明', true, current_timestamp(), current_user()),
  ('tv_monthly', 24, 'LINE_UP_YEAR', 'STRING', 'モデルのリリース年。n.a.=不明', true, current_timestamp(), current_user()),
  ('tv_monthly', 25, 'LINE_UP_MONTH', 'STRING', 'モデルのリリース月（英語月略称）。n.a.=不明', true, current_timestamp(), current_user()),
  ('tv_monthly', 26, 'CURRENCY', 'STRING', '現地通貨コード', true, current_timestamp(), current_user()),
  ('tv_monthly', 27, 'PRICE_RANGE_IN_LC', 'STRING', '価格帯区分（現地通貨）。先頭アルファベット順が高価格順', true, current_timestamp(), current_user()),
  ('tv_monthly', 28, 'PRICE_RANGE_IN_USD', 'STRING', '価格帯区分（米ドル）。先頭アルファベット順が高価格順', true, current_timestamp(), current_user()),
  ('tv_monthly', 29, 'PRICE_RANGE_IN_JPY', 'STRING', '価格帯区分（日本円）。先頭アルファベット順が高価格順', true, current_timestamp(), current_user()),
  ('tv_monthly', 30, 'PRICE_RANGE_IN_EUR', 'STRING', '価格帯区分（ユーロ）。先頭アルファベット順が高価格順', true, current_timestamp(), current_user()),
  ('tv_monthly', 31, 'RATE_IN_JPY', 'DOUBLE', '現地通貨1単位あたりの日本円額', true, current_timestamp(), current_user()),
  ('tv_monthly', 32, 'RATE_IN_USD', 'DOUBLE', '1米ドルあたりの日本円額', true, current_timestamp(), current_user()),
  ('tv_monthly', 33, 'RATE_IN_EUR', 'DOUBLE', '1ユーロあたりの日本円額', true, current_timestamp(), current_user()),
  ('tv_monthly', 34, 'VALUE_IN_USD', 'DOUBLE', '米ドル建ての販売金額', true, current_timestamp(), current_user()),
  ('tv_monthly', 35, 'VALUE_IN_EUR', 'DOUBLE', 'ユーロ建ての販売金額', true, current_timestamp(), current_user()),
  ('tv_monthly', 36, 'VALUE_IN_JPY', 'DOUBLE', '日本円建ての販売金額', true, current_timestamp(), current_user()),
  ('tv_monthly', 37, 'ASP_IN_LC', 'DOUBLE', '行単位の平均単価（現地通貨）。集計時はSUM(VALUE)/SUM(UNITS)で再計算', true, current_timestamp(), current_user()),
  ('tv_monthly', 38, 'ASP_IN_USD', 'DOUBLE', '行単位の平均単価（米ドル）。集計時はSUM(VALUE)/SUM(UNITS)で再計算', true, current_timestamp(), current_user()),
  ('tv_monthly', 39, 'ASP_IN_EUR', 'DOUBLE', '行単位の平均単価（ユーロ）。集計時はSUM(VALUE)/SUM(UNITS)で再計算', true, current_timestamp(), current_user()),
  ('tv_monthly', 40, 'ASP_IN_JPY', 'DOUBLE', '行単位の平均単価（日本円）。集計時はSUM(VALUE)/SUM(UNITS)で再計算', true, current_timestamp(), current_user());

SELECT * FROM dbw_gfkpoc_prod_jpe.knowledge.ai_view_columns ORDER BY dataset_id, ordinal;
