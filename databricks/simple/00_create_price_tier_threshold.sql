-- BF（バトルフィールド）・SP（スーパープレミアム）の価格帯閾値マスタを作成し、初期値を登録します。
-- 既に1行でも登録されている場合は追加せず、編集内容を保持します。
-- 判定通貨が USD の場合は VALUE_IN_USD、それ以外は VALUE_IN_LC（現地通貨）の単価で判定します。

CREATE SCHEMA IF NOT EXISTS dbw_gfkpoc_prod_jpe.master COMMENT 'マスタテーブル';

CREATE TABLE IF NOT EXISTS dbw_gfkpoc_prod_jpe.master.price_tier_threshold (
  LOCATION STRING NOT NULL COMMENT '販売国・地域。データの LOCATION と同じ表記',
  BF_CURRENCY STRING NOT NULL COMMENT 'BF判定通貨。USD または その国の現地通貨コード',
  BF_MIN DOUBLE NOT NULL COMMENT 'BF判定の単価下限（この値以上がBF）',
  SP_CURRENCY STRING NOT NULL COMMENT 'SP判定通貨。USD または その国の現地通貨コード',
  SP_MIN DOUBLE NOT NULL COMMENT 'SP判定の単価下限（この値以上がSP）',
  NOTE STRING COMMENT '備考',
  updated_at TIMESTAMP NOT NULL,
  updated_by STRING
) COMMENT 'BF・SPの価格帯閾値。この表にない国はBF・SPの集計対象外';

INSERT INTO dbw_gfkpoc_prod_jpe.master.price_tier_threshold
  (LOCATION, BF_CURRENCY, BF_MIN, SP_CURRENCY, SP_MIN, NOTE, updated_at, updated_by)
SELECT LOCATION, BF_CURRENCY, BF_MIN, SP_CURRENCY, SP_MIN, NOTE, current_timestamp(), current_user()
FROM VALUES
  ('Australia', 'AUD', 1500, 'AUD', 3000, NULL),
  ('France', 'EUR', 1000, 'EUR', 2000, NULL),
  ('Germany', 'EUR', 1000, 'EUR', 2000, NULL),
  ('Great Britain', 'GBP', 1000, 'GBP', 2000, NULL),
  ('Hong Kong', 'USD', 1000, 'HKD', 20000, 'BF は USD で判定'),
  ('India', 'INR', 100000, 'INR', 200000, NULL),
  ('Indonesia', 'IDR', 14000000, 'IDR', 25000000, NULL),
  ('Japan', 'JPY', 150000, 'JPY', 400000, NULL),
  ('Mainland China', 'CNY', 7000, 'CNY', 12000, 'RMB'),
  ('Malaysia', 'MYR', 4000, 'MYR', 8000, NULL),
  ('Mexico', 'MXN', 20000, 'MXN', 40000, NULL),
  ('Taiwan', 'USD', 1000, 'TWD', 60000, 'BF は USD で判定'),
  ('Thailand', 'THB', 28000, 'THB', 60000, NULL),
  ('USA', 'USD', 1000, 'USD', 2000, NULL),
  ('Vietnam', 'VND', 15000000, 'VND', 25000000, NULL)
AS thresholds(LOCATION, BF_CURRENCY, BF_MIN, SP_CURRENCY, SP_MIN, NOTE)
WHERE NOT EXISTS (
  SELECT 1 FROM dbw_gfkpoc_prod_jpe.master.price_tier_threshold
);

SELECT LOCATION, BF_CURRENCY, BF_MIN, SP_CURRENCY, SP_MIN, NOTE
FROM dbw_gfkpoc_prod_jpe.master.price_tier_threshold
ORDER BY LOCATION;
