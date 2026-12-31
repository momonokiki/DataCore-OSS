-- レシート確認用。抽出は v_receipt_extracted ビューが担い、
-- ここでは JCB 明細との突合判定だけを行う。
WITH base AS (
  SELECT file_hash, transaction_at, total_amount, receipt_total,
         payment_amount, payment_line
  FROM v_receipt_extracted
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
