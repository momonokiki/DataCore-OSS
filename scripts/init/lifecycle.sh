#!/usr/bin/env bash
# init.sh の部品: build、up、downなどサービス運用。
# init.sh から source される。単体では実行しない。

# ---------------------------------------------------------------------------
# 2. build: Docker イメージのビルド
# ---------------------------------------------------------------------------

cmd_build() {
    echo "=== [build] Docker イメージをビルドします ==="

    compose build

    echo "=== [build] 完了 ==="
}

# ---------------------------------------------------------------------------
# 3. up: サービス起動
# ---------------------------------------------------------------------------

ensure_analytics_db() {
    compose up -d db

    wait_for_db

    local mb_db
    local mb_user

    mb_db=$(get_env METABASE_POSTGRES_DB metabase_db)
    mb_user=$(get_env POSTGRES_USER postgres)

    if ! [[ "$mb_db" =~ ^[A-Za-z0-9_]+$ ]]; then
        echo "エラー: METABASE_POSTGRES_DB の値が不正です。" >&2
        exit 1
    fi

    echo "-> Metabase 用データベース '$mb_db' を確認します..."

    if compose exec -T db psql \
        -U "$mb_user" \
        -d postgres \
        -tAc "SELECT 1 FROM pg_database WHERE datname='$mb_db'" \
        | grep -q 1
    then
        echo "-> '$mb_db' はすでに存在します。"
    else
        compose exec -T db psql \
            -U "$mb_user" \
            -d postgres \
            -c "CREATE DATABASE \"$mb_db\""

        echo "-> '$mb_db' を作成しました。"
    fi
}

cmd_up() {
    local args=(
        "up"
        "-d"
    )

    local arg
    local analytics=0

    for arg in "$@"; do
        case "$arg" in
            --analytics)
                analytics=1
                ;;
            *)
                echo "エラー: 不明な up オプションです: $arg" >&2
                exit 1
                ;;
        esac
    done

    if [ "$analytics" -eq 1 ]; then
        ensure_analytics_db
        args=("--profile" "analytics" "${args[@]}")
    fi

    echo "=== [up] サービスを起動します ==="

    compose "${args[@]}"

    echo "=== [up] 完了 ==="

    cmd_status
}

# ---------------------------------------------------------------------------
# 4. down / stop / start / restart / status / logs
# ---------------------------------------------------------------------------

cmd_down() {
    compose down
}

cmd_stop() {
    compose stop
}

cmd_start() {
    compose start
}

cmd_restart() {
    compose restart "$@"
}

cmd_status() {
    compose ps
}

cmd_logs() {
    if [ $# -gt 0 ]; then
        compose logs -f --tail=100 "$@"
    else
        compose logs -f --tail=100
    fi
}

