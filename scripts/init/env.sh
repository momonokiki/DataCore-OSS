#!/usr/bin/env bash
# init.sh の部品: .envの作成・検証とアドオン選択。
# init.sh から source される。単体では実行しない。

# ---------------------------------------------------------------------------
# 1. env: .env の作成・検証
# ---------------------------------------------------------------------------

cmd_env() {
    echo "=== [env] 環境変数ファイルの準備 ==="

    local reconfigure=0

    if [ "${1:-}" = "--reconfigure" ]; then
        reconfigure=1
    elif [ $# -gt 0 ]; then
        echo "エラー: 不明な env オプションです: $1" >&2
        exit 1
    fi

    # .env の初回作成
    local created=0

    if [ ! -f "$ENV_FILE" ]; then
        if [ -f env.example ]; then
            cp env.example "$ENV_FILE"
            echo "-> env.example から .env を作成しました。"
            created=1
        else
            echo "エラー: env.example が見つかりません。" >&2
            exit 1
        fi
    else
        echo "-> .env はすでに存在するため、既存の値を保持します。"
    fi

    # JWT_SECRET_KEY の生成
    local jwt

    jwt=$(get_env JWT_SECRET_KEY "")

    if [ -z "$jwt" ] || \
       [ "$jwt" = "change_this_to_a_secure_random_key_for_jwt" ]; then

        if ! command -v openssl >/dev/null 2>&1; then
            echo "エラー: openssl が必要です。" >&2
            exit 1
        fi

        local jwt_secret
        jwt_secret=$(openssl rand -hex 32)

        set_env JWT_SECRET_KEY "$jwt_secret"

        echo "-> JWT_SECRET_KEY を生成しました。"
    else
        echo "-> JWT_SECRET_KEY は設定済みです。"
    fi

    # 既存環境では再設定要求がない限りポートとアドオンを保持
    if [ "$created" -eq 0 ] && [ "$reconfigure" -eq 0 ]; then
        echo "-> ポート・L3 アドオンの設定は変更しません。"
        echo "   再設定: ./init.sh env --reconfigure"
        echo "=== [env] 完了 ==="
        return 0
    fi

    # ホスト側公開ポートの確認
    local port_defs=(
        "POSTGRES_PORT:5432"
        "FLOWER_PORT:5555"
        "WEBUI_PORT:3000"
        "WEB_PORT:8000"
        "METABASE_PORT:3001"
    )

    local def
    local env_key
    local default_port
    local current_port
    local new_port

    for def in "${port_defs[@]}"; do
        env_key="${def%%:*}"
        default_port="${def##*:}"

        current_port=$(get_env "$env_key" "$default_port")

        [ -n "$current_port" ] || current_port="$default_port"

        if ! [[ "$current_port" =~ ^[0-9]+$ ]] || \
           [ "$current_port" -lt 1 ] || \
           [ "$current_port" -gt 65535 ]; then
            echo "エラー: ${env_key} のポート番号が不正です: $current_port" >&2
            exit 1
        fi

        while port_in_use "$current_port"; do
            echo ""
            echo "【警告】ポート $current_port ($env_key) は使用されています。"

            if is_interactive; then
                read -r -p "変更後のポート番号を入力してください: " new_port

                if [[ "$new_port" =~ ^[0-9]+$ ]] && \
                   [ "$new_port" -ge 1 ] && \
                   [ "$new_port" -le 65535 ]; then
                    current_port="$new_port"
                else
                    echo "無効なポート番号です。"
                fi
            else
                echo "-> .env の $env_key を手動で変更してください。" >&2
                exit 1
            fi
        done

        set_env "$env_key" "$current_port"

        echo "-> ポート設定: $env_key = $current_port"
    done

    # L3 アドオンの有効化
    echo "----------------------------------------"
    echo "L3 アドオンの有効化設定"
    echo "----------------------------------------"

    local addons_dir="app/layers/l3_structured/addons"
    local addons_str=""
    local addon_path
    local addon_name
    local choice

    if [ -d "$addons_dir" ]; then
        for addon_path in "$addons_dir"/*/; do
            [ -d "$addon_path" ] || continue

            addon_name=$(basename "$addon_path")

            if ! [[ "$addon_name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
                continue
            fi

            if is_interactive; then
                read -r -p "L3 アドオン '$addon_name' を有効化しますか？ (y/N): " choice

                if [[ "$choice" =~ ^[Yy]$ ]]; then
                    addons_str="${addons_str:+$addons_str,}$addon_name"
                fi
            else
                echo "エラー: L3 アドオンの有効化には対話端末が必要です。" >&2
                exit 1
            fi
        done
    else
        echo "-> 注意: $addons_dir が見つかりません。"
    fi

    set_env ENABLED_L3_ADDONS "$addons_str"

    echo "-> 設定された L3 アドオン: [ ${addons_str:-なし} ]"

    # 読み側アドオン（ページ）の有効化
    # upload と maintenance は必須ページとして常時有効なので選択対象外。
    echo "----------------------------------------"
    echo "読み側アドオン（ページ）の有効化設定"
    echo "----------------------------------------"

    local pages_dir="app/pages"
    local pages_str=""
    local page_path
    local page_name

    if [ -d "$pages_dir" ]; then
        for page_path in "$pages_dir"/*/; do
            [ -d "$page_path" ] || continue
            [ -f "$page_path/page.json" ] || continue

            page_name=$(basename "$page_path")

            if ! [[ "$page_name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
                continue
            fi

            if [ "$page_name" = "upload" ] || [ "$page_name" = "maintenance" ]; then
                continue
            fi

            if is_interactive; then
                read -r -p "ページアドオン '$page_name' を有効化しますか？ (y/N): " choice

                if [[ "$choice" =~ ^[Yy]$ ]]; then
                    pages_str="${pages_str:+$pages_str,}$page_name"
                fi
            else
                echo "エラー: ページアドオンの有効化には対話端末が必要です。" >&2
                exit 1
            fi
        done
    else
        echo "-> 注意: $pages_dir が見つかりません。"
    fi

    set_env ENABLED_PAGE_ADDONS "$pages_str"

    echo "-> 設定されたページアドオン: [ ${pages_str:-なし} ] (upload, maintenance は常時有効)"
    echo "=== [env] 完了 ==="
}

