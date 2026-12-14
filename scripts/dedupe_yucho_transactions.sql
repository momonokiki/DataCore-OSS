-- ゆうちょ明細の重複行を削除する一回限りのSQL。
--
-- 期間が重なるCSVを取り込んだことで、同じ入出金明細ＩＤ
-- (raw_row->>'tx_id') の行が複数入っている場合に使う。
-- 最初に取り込んだ明細書の行を残し、それ以外を削除する。
-- L1の原本CSVは触らない。
--
-- 実行前に重複の規模を確認すること:
--   SELECT t.raw_row->>'tx_id' AS tx_id, COUNT(*) AS dup_count
--   FROM addon_l3_kakeibo_transactions t
--   JOIN addon_l3_kakeibo_statements s ON s.id = t.statement_id
--   WHERE s.account_id = 'yucho_bank'
--   GROUP BY t.raw_row->>'tx_id'
--   HAVING COUNT(*) > 1;

BEGIN;

WITH ranked AS (
    SELECT
        t.id,
        ROW_NUMBER() OVER (
            PARTITION BY t.raw_row->>'tx_id'
            ORDER BY s.created_at, t.row_index
        ) AS rn
    FROM addon_l3_kakeibo_transactions t
    JOIN addon_l3_kakeibo_statements s ON s.id = t.statement_id
    WHERE s.account_id = 'yucho_bank'
      AND t.raw_row->>'tx_id' IS NOT NULL
)
DELETE FROM addon_l3_kakeibo_transactions
WHERE id IN (SELECT id FROM ranked WHERE rn > 1);

-- 明細書側の件数と合計を、残った行で再計算する。
UPDATE addon_l3_kakeibo_statements s
SET
    total_records = COALESCE(agg.tx_count, 0),
    total_amount = COALESCE(agg.total_amount, 0)
FROM addon_l3_kakeibo_statements target
LEFT JOIN (
    SELECT
        statement_id,
        COUNT(*) AS tx_count,
        SUM(amount) AS total_amount
    FROM addon_l3_kakeibo_transactions
    GROUP BY statement_id
) agg ON agg.statement_id = target.id
WHERE s.id = target.id
  AND s.account_id = 'yucho_bank';

COMMIT;
