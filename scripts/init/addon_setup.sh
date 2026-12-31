#!/usr/bin/env bash
# init.sh の部品: 有効化されたL3アドオンのセットアップ。
# init.sh から source される。単体では実行しない。

# ---------------------------------------------------------------------------
# 5. addon-setup: 有効化された L3 アドオンの setup.py を実行
# ---------------------------------------------------------------------------

cmd_addon_setup() {
    echo "=== [addon-setup] L3 アドオンのツール登録 ==="

    local enabled_addons
    enabled_addons=$(get_env ENABLED_L3_ADDONS "")

    if [ -z "$enabled_addons" ]; then
        echo "-> 有効化された L3 アドオンがありません。"
        return 0
    fi

    # アドオンの設定には対話端末が必要
    if ! is_interactive; then
        echo "エラー: アドオンのセットアップには対話端末が必要です。" >&2
        echo "対話端末から './init.sh addon-setup' を実行してください。" >&2
        return 1
    fi

    local addons_dir="app/layers/l3_structured/addons"
    local addon_list=()
    local addon
    local addon_path
    local setup_module

    local IFS=','
    read -r -a addon_list <<< "$enabled_addons"
    unset IFS

    # アドオン宣言 (addon.json) の整合性検証。副作用の前に矛盾を止める
    echo "-> アドオン宣言の整合性を確認します..."
    if ! compose run --rm --no-deps fastapi \
        python -m scripts.check_addon_declarations graph; then
        echo "エラー: アドオン宣言の検証に失敗しました。setup を中止します。" >&2
        return 1
    fi

    for addon in "${addon_list[@]}"; do
        addon=$(printf '%s' "$addon" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')

        [ -n "$addon" ] || continue

        if ! [[ "$addon" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
            echo "警告: 不正なアドオン名をスキップします: $addon" >&2
            continue
        fi

        addon_path="$addons_dir/$addon"

        if [ ! -d "$addon_path" ]; then
            echo "エラー: アドオンディレクトリが見つかりません: $addon_path" >&2
            return 1
        fi

        if [ ! -f "$addon_path/setup.py" ]; then
            echo "-> スキップ: $addon には setup.py がありません。"
            continue
        fi

        setup_module="app.layers.l3_structured.addons.$addon.setup"

        echo "----------------------------------------"
        echo "-> L3 アドオン setup を実行します: $addon"
        echo "   module: $setup_module"
        echo "----------------------------------------"

        # -T を付けないことでコンテナにTTYを割り当てる
        compose run --rm --no-deps fastapi \
            python -m "$setup_module"
    done

    # 宣言テーブルの DB 実在確認。setup が作ったテーブルと宣言を照合する
    echo "-> 宣言テーブルの実在を確認します..."
    if ! compose run --rm --no-deps fastapi \
        python -m scripts.check_addon_declarations tables; then
        echo "エラー: 宣言テーブルの実在確認に失敗しました。" >&2
        return 1
    fi

    echo "=== [addon-setup] 完了 ==="
}

