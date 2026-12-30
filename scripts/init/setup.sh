#!/usr/bin/env bash
# init.sh の部品: setup、update、reset。
# init.sh から source される。単体では実行しない。

# ---------------------------------------------------------------------------
# 8. update: コード・設定更新後の反映
# ---------------------------------------------------------------------------

cmd_update() {
    echo "=== [update] 変更を反映して再作成します ==="

    cmd_build
    compose down
    cmd_db
    compose up -d

    echo "=== [update] 完了 ==="

    cmd_status
}

# ---------------------------------------------------------------------------
# 9. reset: 名前付きボリューム削除
# ---------------------------------------------------------------------------

cmd_reset() {
    echo "【危険】この操作は名前付きボリュームを削除します。"
    echo "DB・モデルキャッシュなどのデータが削除されます。"
    echo "ホスト側 ./data の原本ファイルは削除されません。"

    local choice="n"

    if is_interactive; then
        read -r -p "本当に実行しますか？ (y/N): " choice
    fi

    if [[ "$choice" == "y" || "$choice" == "Y" ]]; then
        compose down -v

        echo "-> 名前付きボリュームを削除しました。"
        echo "-> 次は ./init.sh setup からやり直してください。"
        echo "-> ホスト側 ./data が残っている場合、L1 原本は保持されます。"
    else
        echo "-> キャンセルしました。"
    fi
}

# ---------------------------------------------------------------------------
# 10. setup: 初回導入
# ---------------------------------------------------------------------------

cmd_setup() {
    echo "=== DataCore セットアップを開始します ==="

    cmd_env
    cmd_build
    cmd_db
    cmd_up

    echo ""
    echo "初期ユーザーの登録"

    local do_user=""

    if is_interactive; then
        read -r -p "今すぐ登録しますか？ (Y/n): " do_user

        if [[ "$do_user" =~ ^[Nn]$ ]]; then
            echo "-> スキップしました。"
            echo "-> 後で './init.sh user' で実行できます。"
        else
            cmd_user
        fi
    else
        echo "-> 非対話モードのためスキップしました。"
        echo "-> 後で './init.sh user' で実行してください。"
    fi

    echo ""
    echo "=== すべての初期化が完了しました！ DataCore 稼働中 ==="

    echo "Web UI   : http://localhost:$(get_env WEBUI_PORT 3000)"
    echo "API Docs : http://localhost:$(get_env WEB_PORT 8000)/docs"
    echo "Flower   : http://localhost:$(get_env FLOWER_PORT 5555)"
    echo "Metabase : ./init.sh up --analytics で起動"
    echo "           http://localhost:$(get_env METABASE_PORT 3001)"
}

