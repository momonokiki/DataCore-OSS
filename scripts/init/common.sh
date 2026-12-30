#!/usr/bin/env bash
# init.sh の部品: 共通部品。compose呼び出し、.env読み書き、対話判定、DB起動待ち。
# init.sh から source される。単体では実行しない。

# ---------------------------------------------------------------------------
# Docker Compose
# ---------------------------------------------------------------------------

compose() {
    docker compose "$@"
}

# ---------------------------------------------------------------------------
# 共通ユーティリティ
# ---------------------------------------------------------------------------

# .env の KEY を VALUE に更新する。存在しなければ追記する。
set_env() {
    local key="$1"
    local value="$2"
    local escaped_value

    escaped_value=$(printf '%s' "$value" | sed 's/[\\&|]/\\&/g')

    if grep -q "^${key}=" "$ENV_FILE" 2>/dev/null; then
        perl -pi -e "s|^${key}=.*|${key}=${escaped_value}|" "$ENV_FILE"
    else
        printf '%s=%s\n' "$key" "$value" >> "$ENV_FILE"
    fi
}

# .env から KEY の値を取得する。
get_env() {
    local key="$1"
    local default="${2:-}"
    local value

    value=$(grep "^${key}=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d '=' -f2-)

    if [ -n "$value" ]; then
        printf '%s' "$value"
    else
        printf '%s' "$default"
    fi
}

# ポートが使用中か確認する。
port_in_use() {
    local port="$1"

    if command -v ss >/dev/null 2>&1; then
        ss -tulpn 2>/dev/null | grep -qE ":${port}\b"
    elif command -v lsof >/dev/null 2>&1; then
        lsof -i :"$port" >/dev/null 2>&1
    elif command -v nc >/dev/null 2>&1; then
        nc -z 127.0.0.1 "$port" >/dev/null 2>&1
    else
        return 1
    fi
}

# 対話的な端末か確認する。
is_interactive() {
    [ -t 0 ] && [ -t 1 ]
}

# ---------------------------------------------------------------------------
# DB 起動待ち
# ---------------------------------------------------------------------------

wait_for_db() {
    echo "-> データベースの起動を待っています..."

    local waited=0
    local db_user
    local db_name

    db_user=$(get_env POSTGRES_USER postgres)
    db_name=$(get_env POSTGRES_DB datacore_db)

    until compose exec -T db pg_isready \
        -U "$db_user" \
        -d "$db_name" >/dev/null 2>&1
    do
        waited=$((waited + 2))

        if [ "$waited" -ge 60 ]; then
            echo "エラー: データベースが60秒以内に起動しませんでした。" >&2
            echo "'./init.sh logs db' で確認してください。" >&2
            exit 1
        fi

        sleep 2
    done

    echo "-> データベース接続を確認しました。"
}

