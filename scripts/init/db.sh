#!/usr/bin/env bash
# init.sh の部品: DB構築と初期ユーザー作成。
# init.sh から source される。単体では実行しない。

# ---------------------------------------------------------------------------
# 6. db: DB 起動待ち → マイグレーション → 初期化
# ---------------------------------------------------------------------------

cmd_db() {
    echo "=== [db] データベースの構築・更新 ==="

    compose up -d db

    wait_for_db

    # Alembic マイグレーション
    echo "-> Alembic マイグレーションを実行します..."

    compose run --rm -T --no-deps fastapi \
        alembic upgrade head

    # DB 初期化
    echo "-> データベース初期化スクリプトを実行します..."

    compose run --rm -T --no-deps fastapi \
        python -m app.infrastructure.db.initializer

    # 有効化された L3 アドオンのセットアップ
    cmd_addon_setup

    echo "=== [db] 完了 ==="
}

# ---------------------------------------------------------------------------
# 7. user: 初期ユーザー作成
# ---------------------------------------------------------------------------

cmd_user() {
    echo "=== [user] 初期ユーザーの登録 ==="

    compose run --rm fastapi \
        python -m scripts.create_initial_user
}

