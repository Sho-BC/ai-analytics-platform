-- 地域（AREA）・国（LOCATION）ごとの販社（FSMC）マスタを作成し、初期値を登録します。
-- 既に1行でも登録されている場合は追加せず、編集内容を保持します。

CREATE SCHEMA IF NOT EXISTS dbw_gfkpoc_prod_jpe.master COMMENT 'マスタテーブル';

CREATE TABLE IF NOT EXISTS dbw_gfkpoc_prod_jpe.master.location_sales_company (
  AREA STRING NOT NULL COMMENT '販売地域。データの AREA と同じ表記',
  LOCATION STRING NOT NULL COMMENT '販売国・地域。データの LOCATION と同じ表記',
  FSMC STRING NOT NULL COMMENT '担当販社',
  updated_at TIMESTAMP NOT NULL,
  updated_by STRING
) COMMENT '地域・国ごとの担当販社。AREA と LOCATION の組み合わせで一意';

INSERT INTO dbw_gfkpoc_prod_jpe.master.location_sales_company
  (AREA, LOCATION, FSMC, updated_at, updated_by)
SELECT AREA, LOCATION, FSMC, current_timestamp(), current_user()
FROM VALUES
  ('Asia', 'Hong Kong', 'SHK'),
  ('Asia', 'India', 'SID'),
  ('Asia', 'Indonesia', 'SEA'),
  ('Asia', 'Japan', 'SMOJ'),
  ('Asia', 'Mainland China', 'SCN'),
  ('Asia', 'Malaysia', 'SEA'),
  ('Asia', 'Taiwan', 'STW'),
  ('Asia', 'Thailand', 'SEA'),
  ('Asia', 'Vietnam', 'SEA'),
  ('Asia', 'Singapore', 'SEA'),
  ('Asia', 'Philippines', 'SEA'),
  ('Europe', 'Austria', 'SEU'),
  ('Europe', 'Belgium', 'SEU'),
  ('Europe', 'Croatia', 'SEU'),
  ('Europe', 'Czech Republic', 'SEU'),
  ('Europe', 'Denmark', 'SEU'),
  ('Europe', 'France', 'SEU'),
  ('Europe', 'Germany', 'SEU'),
  ('Europe', 'Great Britain', 'SEU'),
  ('Europe', 'Greece', 'SEU'),
  ('Europe', 'Hungary', 'SEU'),
  ('Europe', 'Italy', 'SEU'),
  ('Europe', 'Kazakhstan', 'SEU'),
  ('Europe', 'Netherlands', 'SEU'),
  ('Europe', 'Norway', 'SEU'),
  ('Europe', 'Poland', 'SEU'),
  ('Europe', 'Portugal', 'SEU'),
  ('Europe', 'Romania', 'SEU'),
  ('Europe', 'Russia', 'SEU'),
  ('Europe', 'Spain', 'SEU'),
  ('Europe', 'Sweden', 'SEU'),
  ('Europe', 'Switzerland', 'SEU'),
  ('Europe', 'Turkey', 'SEU'),
  ('Europe', 'Ukraine', 'SEU'),
  ('Latin America', 'Brazil', 'SOLA'),
  ('Latin America', 'Chile', 'SOLA'),
  ('Latin America', 'Ecuador', 'SOLA'),
  ('Latin America', 'Guatemala', 'SOLA'),
  ('Latin America', 'Mexico', 'SOLA'),
  ('Latin America', 'Panama', 'SOLA'),
  ('Latin America', 'Peru', 'SOLA'),
  ('Latin America', 'Argentina', 'SOLA'),
  ('MEA', 'Saudi Arabia', 'SOMEA'),
  ('North America', 'Canada', 'SNA'),
  ('North America', 'USA', 'SNA'),
  ('Oceania', 'Australia', 'ANZ'),
  ('Oceania', 'New Zealand', 'ANZ')
AS companies(AREA, LOCATION, FSMC)
WHERE NOT EXISTS (
  SELECT 1 FROM dbw_gfkpoc_prod_jpe.master.location_sales_company
);

SELECT AREA, LOCATION, FSMC
FROM dbw_gfkpoc_prod_jpe.master.location_sales_company
ORDER BY AREA, LOCATION;
