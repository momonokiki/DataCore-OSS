-- 今月の決済（ニアリアルタイム）用レシート抽出。明細突合は含まない。
-- 抽出は v_receipt_extracted ビューが担う。
SELECT file_hash, transaction_at, total_amount, receipt_total,
       payment_amount, payment_line, false AS is_bonus, first_line
FROM v_receipt_extracted
ORDER BY transaction_at NULLS LAST, file_hash;
