-- タイムラプス用 決済抽出。
-- 抽出は v_receipt_extracted ビューが担う。時刻まで取れた決済だけを返す。
-- 座標は決済時刻を含む滞在がある場合だけ付ける。
--   近い滞在の座標を付けると、そこに居たように見えてしまうため付けない。
-- transaction_at は JST の壁時計時刻として抽出し、timestamptz に変換して返す。
WITH stays AS (
  SELECT
    started_at AT TIME ZONE 'Asia/Tokyo' AS s_at,
    ended_at   AT TIME ZONE 'Asia/Tokyo' AS e_at,
    latitude, longitude
  FROM addon_l3_gpx_stays
)
SELECT
  (v.transaction_at AT TIME ZONE 'Asia/Tokyo') AS transaction_at,
  v.total_amount,
  v.payment_line AS total_line_text,
  c.latitude,
  c.longitude
FROM v_receipt_extracted v
LEFT JOIN LATERAL (
  SELECT latitude, longitude
  FROM stays s
  WHERE v.transaction_at >= s.s_at AND v.transaction_at < s.e_at
  ORDER BY s.s_at DESC
  LIMIT 1
) c ON true
WHERE v.has_time
ORDER BY v.transaction_at;
