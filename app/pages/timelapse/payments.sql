-- タイムラプス用 決済抽出 (2026-12-12)
-- 土台: 融合SQL 01 レシート × GPX滞在の結合 (2026-12-07) の抽出部分。
-- 決済日時が取れたレシートだけを、決済日時の順に返す。
-- 座標は決済時刻を含む滞在がある場合だけ付ける。
--   近い滞在の座標を付けると、そこに居たように見えてしまうため付けない。
-- transaction_at は JST の壁時計時刻として抽出し、timestamptz に変換して返す。
-- 注意: 抽出日時・金額の正しさは画像との照合で未検証。SELECT のみ。
WITH candidates AS (
  SELECT r.file_hash, l.line_index, l.line_text
  FROM addon_l3_receipt_classify_exp_lines l
  JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
  JOIN addon_l3_receipt_classify_exp_spans s ON s.line_id = l.id
  GROUP BY r.file_hash, l.line_index, l.line_text
  HAVING count(*) FILTER (WHERE s.label = 'DATE') > 0
     AND count(*) FILTER (WHERE s.label = 'TIME') > 0
),
parsed AS (
  SELECT
    file_hash, line_index, line_text,
    regexp_match(line_text, '(\d{4})\s*[年/.]\s*(\d{1,2})\s*[月/.]\s*(\d{1,2})') AS d1,
    regexp_match(line_text, '(\d{4})-(\d{1,2})-(\d{1,2})') AS d2,
    regexp_match(line_text, '(\d{1,2}):(\d{2})(?::(\d{2}))?') AS t1,
    regexp_match(line_text, '(\d{1,2})時(\d{1,2})分(?:(\d{1,2})秒)?') AS t2
  FROM candidates
),
parts AS (
  SELECT
    file_hash, line_index, line_text,
    COALESCE(d1[1], d2[1])::int AS y,
    COALESCE(d1[2], d2[2])::int AS m,
    COALESCE(d1[3], d2[3])::int AS d,
    COALESCE(t1[1], t2[1])::int AS hh,
    COALESCE(t1[2], t2[2])::int AS mm,
    COALESCE(t1[3], t2[3], '0')::int AS ss
  FROM parsed
),
with_dt AS (
  SELECT *,
    CASE
      WHEN m BETWEEN 1 AND 12
       AND hh BETWEEN 0 AND 23 AND mm BETWEEN 0 AND 59 AND ss BETWEEN 0 AND 59
       AND d BETWEEN 1 AND CASE
             WHEN m IN (1,3,5,7,8,10,12) THEN 31
             WHEN m IN (4,6,9,11) THEN 30
             WHEN (y % 4 = 0 AND (y % 100 <> 0 OR y % 400 = 0)) THEN 29
             ELSE 28 END
      THEN make_timestamp(y, m, d, hh, mm, ss::float)
    END AS transaction_at
  FROM parts
),
uploads AS (
  SELECT file_hash, (min(created_at) AT TIME ZONE 'Asia/Tokyo')::date AS upload_date
  FROM l1_file_uploads
  GROUP BY file_hash
),
purged AS (
  SELECT w.*
  FROM with_dt w
  LEFT JOIN uploads u ON u.file_hash = w.file_hash
  WHERE w.transaction_at IS NOT NULL
    AND (u.upload_date IS NULL OR w.transaction_at::date <= u.upload_date)
),
dedup AS (
  SELECT *
  FROM purged p
  WHERE NOT (
    (SELECT count(*) FROM purged p2 WHERE p2.file_hash = p.file_hash) > 1
    AND (p.line_text LIKE '%締切%' OR p.line_text LIKE '%締め切り%')
  )
),
receipt_dt AS (
  SELECT DISTINCT ON (file_hash) file_hash, transaction_at
  FROM dedup
  ORDER BY file_hash, line_index
),
totals AS (
  SELECT DISTINCT ON (r.file_hash)
    r.file_hash,
    CASE WHEN regexp_replace(s.span_text, '[^0-9]', '', 'g') <> ''
         THEN regexp_replace(s.span_text, '[^0-9]', '', 'g')::int
    END AS total_amount,
    l.line_text AS total_line_text
  FROM addon_l3_receipt_classify_exp_spans s
  JOIN addon_l3_receipt_classify_exp_lines l ON l.id = s.line_id
  JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
  WHERE s.label = 'AMOUNT'
    AND (l.line_text LIKE '%合計%' OR l.line_text LIKE '%支払%' OR l.line_text LIKE '%請求%')
    AND l.line_text NOT LIKE '%小計%'
  ORDER BY r.file_hash, l.line_index DESC, s.span_index DESC
),
stays AS (
  SELECT
    started_at AT TIME ZONE 'Asia/Tokyo' AS s_at,
    ended_at   AT TIME ZONE 'Asia/Tokyo' AS e_at,
    latitude, longitude
  FROM addon_l3_gpx_stays
)
SELECT
  (dt.transaction_at AT TIME ZONE 'Asia/Tokyo') AS transaction_at,
  t.total_amount,
  t.total_line_text,
  c.latitude,
  c.longitude
FROM receipt_dt dt
LEFT JOIN totals t ON t.file_hash = dt.file_hash
LEFT JOIN LATERAL (
  SELECT latitude, longitude
  FROM stays s
  WHERE dt.transaction_at >= s.s_at AND dt.transaction_at < s.e_at
  ORDER BY s.s_at DESC
  LIMIT 1
) c ON true
ORDER BY dt.transaction_at;
