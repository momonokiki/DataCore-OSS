-- レシート × JCB明細 不一致63枚の内訳 v2（2026-12-18 13:02 JST 訂正版）
-- 前提: 2026-12-18_receipt_jcb_match_rate.sql の結果（不一致63枚）。
-- v1からの訂正: 分類の優先順位を入れ替えた。v1は「同日に明細あり」を
--   「同額が前後3日にあり」より先に判定していたため、その日に無関係な
--   カード決済が1件でもあると、現金払いも日付誤りも全部「金額違い」に
--   寄ってしまう形だった。v2は強い手がかり（同額が前後3日）を先に置き、
--   「同日に明細あり」は最後の弱い手がかりとして扱う。
-- 読み方: 明細期間外は明細未取込の可能性、同額が前後3日にありは日付抽出
--   誤りの疑い、同日に明細ありは金額抽出誤りの弱い疑い（同日の別決済でも
--   当たる）、候補なしは現金払いの可能性。
-- 注意: 明細期間は明細の取引日の最小〜最大で代用している。明細の取込期間
--   そのものではない。SELECTのみ。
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
  SELECT DISTINCT ON (file_hash) file_hash, transaction_at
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
    COALESCE(p.payment_amount, t.total_amount, pb.payment_amount, tb.total_amount) AS total_amount,
    t.total_amount AS receipt_total,
    p.payment_amount,
    p.payment_line
  FROM receipts rc
  LEFT JOIN receipt_dt dt ON dt.file_hash = rc.file_hash
  LEFT JOIN totals t ON t.file_hash = rc.file_hash
  LEFT JOIN payments p ON p.file_hash = rc.file_hash
  LEFT JOIN totals_bare tb ON tb.file_hash = rc.file_hash
  LEFT JOIN payments_bare pb ON pb.file_hash = rc.file_hash
),
matched AS (
  SELECT
    b.file_hash,
    b.transaction_at,
    b.total_amount,
    b.receipt_total,
    b.payment_amount,
    b.payment_line,
    (SELECT count(*)
     FROM addon_l3_kakeibo_transactions tx
     JOIN addon_l3_kakeibo_statements st ON st.id = tx.statement_id
     WHERE st.account_id = 'jcb_card'
       AND tx.transaction_date = b.transaction_at::date
       AND abs(tx.amount) = b.total_amount
    ) AS candidate_count
  FROM base b
),
jcb AS (
  SELECT tx.transaction_date, abs(tx.amount) AS amount, tx.description
  FROM addon_l3_kakeibo_transactions tx
  JOIN addon_l3_kakeibo_statements st ON st.id = tx.statement_id
  WHERE st.account_id = 'jcb_card'
),
jcb_range AS (
  SELECT min(transaction_date) AS min_date, max(transaction_date) AS max_date FROM jcb
),
classified AS (
  SELECT
    m.file_hash,
    m.transaction_at,
    m.total_amount,
    m.receipt_total,
    m.payment_amount,
    m.payment_line,
    CASE
      WHEN m.transaction_at IS NULL OR m.total_amount IS NULL THEN '抽出不足'
      WHEN m.candidate_count > 0 THEN '一致'
      WHEN m.transaction_at::date < (SELECT min_date FROM jcb_range)
        OR m.transaction_at::date > (SELECT max_date FROM jcb_range)
        THEN '明細期間外'
      WHEN EXISTS (SELECT 1 FROM jcb j
                   WHERE j.amount = m.total_amount
                     AND j.transaction_date BETWEEN m.transaction_at::date - 3
                                                AND m.transaction_at::date + 3)
        THEN '同額が前後3日にあり（日付違いの疑い）'
      WHEN EXISTS (SELECT 1 FROM jcb j
                   WHERE j.transaction_date = m.transaction_at::date)
        THEN '同日に明細あり（金額違いの弱い疑い）'
      ELSE '候補なし（現金払いの可能性）'
    END AS status
  FROM matched m
)
SELECT
  c.file_hash,
  c.transaction_at,
  c.total_amount,
  c.receipt_total,
  c.payment_amount,
  c.payment_line,
  c.status,
  (SELECT min(u.original_filename) FROM l1_file_uploads u
   WHERE u.file_hash = c.file_hash) AS original_filename,
  (SELECT string_agg(j.amount::text || ' ' || j.description, ' / ')
   FROM jcb j WHERE j.transaction_date = c.transaction_at::date) AS same_day_jcb
FROM classified c
ORDER BY c.transaction_at NULLS LAST, c.file_hash;
