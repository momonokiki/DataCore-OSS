-- レシート抽出ビュー。1行 = レシート1枚。
-- 決済日時と金額の「候補」を出す。確定した値ではない。
-- has_time は時刻まで取れたか（false は日付のみで時刻は0時扱い）。
-- amount_source は金額がどの行から決まったか。
-- 抽出ルールの持ち主は receipt_classify_exp アドオン。
CREATE OR REPLACE VIEW v_receipt_extracted AS
WITH line_labels AS (
  SELECT r.file_hash, l.line_index, l.line_text,
    bool_or(s.label = 'DATE') AS has_date,
    bool_or(s.label = 'TIME') AS has_time
  FROM addon_l3_receipt_classify_exp_lines l
  JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
  JOIN addon_l3_receipt_classify_exp_spans s ON s.line_id = l.id
  GROUP BY r.file_hash, l.line_index, l.line_text
),
candidates AS (
  SELECT file_hash, line_index, line_text, 0 AS priority
  FROM line_labels
  WHERE has_date AND has_time
  UNION ALL
  SELECT d.file_hash, d.line_index,
         d.line_text || ' ' || t.line_text AS line_text, 1 AS priority
  FROM line_labels d
  JOIN line_labels t
    ON t.file_hash = d.file_hash
   AND t.line_index BETWEEN d.line_index - 2 AND d.line_index + 2
   AND t.line_index <> d.line_index
  WHERE d.has_date AND NOT d.has_time
    AND t.has_time AND NOT t.has_date
  UNION ALL
  SELECT file_hash, line_index, line_text, 2 AS priority
  FROM line_labels
  WHERE has_date AND NOT has_time
),
parsed AS (
  SELECT
    file_hash, line_index, line_text, priority,
    regexp_match(line_text, '(\d{4})\s*[年/.]\s*(\d{1,2})\s*[月/.]\s*(\d{1,2})') AS d1,
    regexp_match(line_text, '(\d{4})-(\d{1,2})-(\d{1,2})') AS d2,
    regexp_match(line_text, '(\d{1,2}):(\d{2})(?::(\d{2}))?') AS t1,
    regexp_match(line_text, '(\d{1,2})時(\d{1,2})分(?:(\d{1,2})秒)?') AS t2
  FROM candidates
),
parts AS (
  SELECT
    file_hash, line_index, line_text, priority,
    COALESCE(d1[1], d2[1])::int AS y,
    COALESCE(d1[2], d2[2])::int AS m,
    COALESCE(d1[3], d2[3])::int AS d,
    COALESCE(t1[1], t2[1], '0')::int AS hh,
    COALESCE(t1[2], t2[2], '0')::int AS mm,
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
  SELECT DISTINCT ON (file_hash) file_hash, transaction_at, priority < 2 AS has_time
  FROM dedup
  ORDER BY file_hash, priority, line_index
),
totals_bare AS (
  SELECT DISTINCT ON (r.file_hash)
    r.file_hash,
    NULLIF(regexp_replace(
      (regexp_match(regexp_replace(l.line_text, '\s', '', 'g'),
                    '(\d[\d,]*)(?!.*\d)'))[1],
      '[^0-9]', '', 'g'), '')::bigint AS total_amount
  FROM addon_l3_receipt_classify_exp_lines l
  JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
  WHERE (regexp_replace(l.line_text, '\s', '', 'g') LIKE '%合計%'
      OR regexp_replace(l.line_text, '\s', '', 'g') LIKE '%支払%'
      OR regexp_replace(l.line_text, '\s', '', 'g') LIKE '%請求%')
    AND regexp_replace(l.line_text, '\s', '', 'g') NOT LIKE '%小計%'
    AND l.line_text ~ '\d'
  ORDER BY r.file_hash, l.line_index DESC
),
payments_bare AS (
  SELECT DISTINCT ON (r.file_hash)
    r.file_hash,
    l.line_text AS payment_line,
    NULLIF(regexp_replace(
      (regexp_match(regexp_replace(l.line_text, '\s', '', 'g'),
                    '(\d[\d,]*)(?!.*\d)'))[1],
      '[^0-9]', '', 'g'), '')::bigint AS payment_amount
  FROM addon_l3_receipt_classify_exp_lines l
  JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
  WHERE regexp_replace(l.line_text, '\s', '', 'g') ~
        '(クレジット|ｸﾚｼﾞｯﾄ|QUICPay|クイックペイ|ｸｲｯｸﾍﾟｲ|電子マネー|電子ﾏﾈｰ|カード|ｶｰﾄﾞ|iD|Suica|PASMO|PayPay|楽天ペイ|楽天ﾍﾟｲ|d払い|auPAY)'
    AND l.line_text ~ '\d'
  ORDER BY r.file_hash, l.line_index DESC
),
totals AS (
  SELECT DISTINCT ON (r.file_hash)
    r.file_hash,
    NULLIF(regexp_replace(s.span_text, '[^0-9]', '', 'g'), '')::bigint AS total_amount
  FROM addon_l3_receipt_classify_exp_spans s
  JOIN addon_l3_receipt_classify_exp_lines l ON l.id = s.line_id
  JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
  WHERE s.label = 'AMOUNT'
    AND (regexp_replace(l.line_text, '\s', '', 'g') LIKE '%合計%'
      OR regexp_replace(l.line_text, '\s', '', 'g') LIKE '%支払%'
      OR regexp_replace(l.line_text, '\s', '', 'g') LIKE '%請求%')
    AND regexp_replace(l.line_text, '\s', '', 'g') NOT LIKE '%小計%'
  ORDER BY r.file_hash, l.line_index DESC, s.span_index DESC
),
payments AS (
  SELECT DISTINCT ON (r.file_hash)
    r.file_hash,
    l.line_text AS payment_line,
    NULLIF(regexp_replace(s.span_text, '[^0-9]', '', 'g'), '')::bigint AS payment_amount
  FROM addon_l3_receipt_classify_exp_spans s
  JOIN addon_l3_receipt_classify_exp_lines l ON l.id = s.line_id
  JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
  WHERE s.label = 'AMOUNT'
    AND regexp_replace(l.line_text, '\s', '', 'g') ~
        '(クレジット|ｸﾚｼﾞｯﾄ|QUICPay|クイックペイ|ｸｲｯｸﾍﾟｲ|電子マネー|電子ﾏﾈｰ|カード|ｶｰﾄﾞ|iD|Suica|PASMO|PayPay|楽天ペイ|楽天ﾍﾟｲ|d払い|auPAY)'
  ORDER BY r.file_hash, l.line_index DESC, s.span_index DESC
),
receipts AS (
  SELECT DISTINCT file_hash FROM addon_l3_receipt_classify_exp_runs
),
base AS (
  SELECT
    rc.file_hash,
    dt.transaction_at,
    COALESCE(dt.has_time, false) AS has_time,
    COALESCE(p.payment_amount, t.total_amount, pb.payment_amount, tb.total_amount) AS total_amount,
    CASE
      WHEN p.payment_amount IS NOT NULL THEN 'payment_amount'
      WHEN t.total_amount IS NOT NULL THEN 'total_amount'
      WHEN pb.payment_amount IS NOT NULL THEN 'payment_bare'
      WHEN tb.total_amount IS NOT NULL THEN 'total_bare'
    END AS amount_source,
    t.total_amount AS receipt_total,
    p.payment_amount,
    p.payment_line
  FROM receipts rc
  LEFT JOIN receipt_dt dt ON dt.file_hash = rc.file_hash
  LEFT JOIN totals t ON t.file_hash = rc.file_hash
  LEFT JOIN payments p ON p.file_hash = rc.file_hash
  LEFT JOIN totals_bare tb ON tb.file_hash = rc.file_hash
  LEFT JOIN payments_bare pb ON pb.file_hash = rc.file_hash
)
SELECT file_hash, transaction_at, has_time, total_amount, amount_source,
       receipt_total, payment_amount, payment_line,
  (SELECT l.line_text
   FROM addon_l3_receipt_classify_exp_lines l
   JOIN addon_l3_receipt_classify_exp_runs r ON r.id = l.run_id
   WHERE r.file_hash = base.file_hash
   ORDER BY l.line_index
   LIMIT 1) AS first_line
FROM base;
