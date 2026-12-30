#!/usr/bin/env bash
# init.sh の部品: ヘルプ表示。
# init.sh から source される。単体では実行しない。

# ---------------------------------------------------------------------------
# 11. help: ヘルプ表示
# ---------------------------------------------------------------------------

cmd_help() {
    cat <<'EOF'
DataCore 初期化・運用スクリプト

使い方:
  ./init.sh <サブコマンド> [オプション]

初回導入:
  setup                   初回セットアップ
  env                     .env の作成・検証
  env --reconfigure       ポート・L3 アドオンの再設定
  build                   Docker イメージのビルド

サービス運用:
  up                      サービス起動
  up --analytics          Metabase を含めて起動
  down                    サービス停止・コンテナ削除
  stop                    サービス一時停止
  start                   サービス再開
  restart [service]       サービス再起動
  status                  サービス状態表示
  logs [service]          ログ表示

DB・アドオン:
  db                      DB マイグレーション・初期化
  addon-setup             有効化された L3 アドオンの登録
  user                    初期ユーザー作成

更新・リセット:
  update                  コード更新の反映
  reset                   名前付きボリューム削除（確認あり）

その他:
  help                    このヘルプを表示
EOF
}

