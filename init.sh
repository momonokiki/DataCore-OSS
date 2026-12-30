
#!/usr/bin/env bash
# ==============================================================================
# DataCore 初期化・運用スクリプト
#
# 使い方:
#   ./init.sh <サブコマンド>
#
# サブコマンド:
#   setup        初回導入: env → build → db → up → user
#   env          .env の作成・検証
#                --reconfigure でポート・アドオンを再設定
#   build        Docker イメージのビルド
#   up           サービスの起動
#                --analytics で Metabase も起動
#   down         サービスの停止・コンテナ削除（データ保持）
#   stop         サービスの一時停止（コンテナ保持）
#   start        stop で停止したサービスの再開
#   restart      サービスの再起動
#   status       サービスの状態表示
#   logs         ログのフォロー表示
#   db           DB起動待ち → マイグレーション → 初期化
#   addon-setup  有効化された L3 アドオンのセットアップ
#   user         初期ユーザーの作成
#   update       コード更新の反映（build → down → db → up）
#   reset        名前付きボリュームを削除（確認あり）
#   help         ヘルプ表示
# ==============================================================================

set -euo pipefail

ENV_FILE=".env"


# 部品は scripts/init/ に置き、ここで読み込む。
INIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/init/common.sh
source "$INIT_DIR/scripts/init/common.sh"
# shellcheck source=scripts/init/env.sh
source "$INIT_DIR/scripts/init/env.sh"
# shellcheck source=scripts/init/lifecycle.sh
source "$INIT_DIR/scripts/init/lifecycle.sh"
# shellcheck source=scripts/init/addon_setup.sh
source "$INIT_DIR/scripts/init/addon_setup.sh"
# shellcheck source=scripts/init/db.sh
source "$INIT_DIR/scripts/init/db.sh"
# shellcheck source=scripts/init/setup.sh
source "$INIT_DIR/scripts/init/setup.sh"
# shellcheck source=scripts/init/help.sh
source "$INIT_DIR/scripts/init/help.sh"

# ---------------------------------------------------------------------------
# 12. エントリポイント
# ---------------------------------------------------------------------------

main() {
    if [ $# -lt 1 ]; then
        cmd_help
        return 1
    fi

    local sub="$1"
    shift

    case "$sub" in
        env)
            cmd_env "$@"
            ;;
        build)
            [ $# -eq 0 ] || {
                echo "エラー: build に引数は指定できません。" >&2
                return 1
            }
            cmd_build
            ;;
        up)
            cmd_up "$@"
            ;;
        down)
            [ $# -eq 0 ] || return 1
            cmd_down
            ;;
        stop)
            [ $# -eq 0 ] || return 1
            cmd_stop
            ;;
        start)
            [ $# -eq 0 ] || return 1
            cmd_start
            ;;
        restart)
            cmd_restart "$@"
            ;;
        status)
            [ $# -eq 0 ] || return 1
            cmd_status
            ;;
        logs)
            cmd_logs "$@"
            ;;
        db)
            [ $# -eq 0 ] || return 1
            cmd_db
            ;;
        addon-setup)
            [ $# -eq 0 ] || return 1
            cmd_addon_setup
            ;;
        user)
            [ $# -eq 0 ] || return 1
            cmd_user
            ;;
        update)
            [ $# -eq 0 ] || return 1
            cmd_update
            ;;
        reset)
            [ $# -eq 0 ] || return 1
            cmd_reset
            ;;
        setup)
            [ $# -eq 0 ] || return 1
            cmd_setup
            ;;
        help|-h|--help)
            cmd_help
            ;;
        *)
            echo "不明なサブコマンド: $sub" >&2
            cmd_help
            return 1
            ;;
    esac
}

main "$@"

