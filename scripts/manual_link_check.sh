#!/usr/bin/env bash
# L1保存リンク確認を手動で叩くためのスクリプト
#
# 使い方:
#   ./scripts/manual_link_check.sh          存在確認 + 孤児検出を投入
#   ./scripts/manual_link_check.sh hash     ハッシュ再計算を含む確認を投入
#   ./scripts/manual_link_check.sh status   最近の実行記録を表示
#
# 投入は fastapi コンテナから行う (ブローカーへ伝言を入れるだけなので、
# どのコンテナからでも同じ)。実行は maintenance ワーカーが担当し、
# 結果は maintenance_job_runs テーブルに残る。
# ワーカーが落ちていれば、投入できても実行記録が増えないことで気づける。
set -euo pipefail
# scripts/ からリポジトリ直下へ移動して docker compose を実行する
cd "$(dirname "$0")/.."

MODE="${1:-check}"

case "$MODE" in
  check)
    docker compose exec -T fastapi python -c "
from app.tasks import celery_app
result = celery_app.send_task('maintenance.link_check', queue='maintenance')
print(result.id)
"
    echo "投入しました。少し待ってから ./scripts/manual_link_check.sh status で結果を見てください"
    ;;
  hash)
    docker compose exec -T fastapi python -c "
from app.tasks import celery_app
result = celery_app.send_task('maintenance.link_check_hash', queue='maintenance')
print(result.id)
"
    echo "投入しました。ハッシュ再計算は時間がかかることがあります"
    echo "結果は ./scripts/manual_link_check.sh status で見てください"
    ;;
  status)
    docker compose exec -T db sh -c \
      'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -x -c "SELECT job_name, status, started_at, finished_at, summary, error_message FROM maintenance_job_runs ORDER BY started_at DESC LIMIT 5;"'
    ;;
  *)
    echo "使い方: $0 [check|hash|status]" >&2
    exit 1
    ;;
esac
