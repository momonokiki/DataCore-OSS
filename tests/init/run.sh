#!/usr/bin/env bash
# init.sh のスタブ試験。
#
# 本物の docker の代わりに docker-stub を PATH の先頭に置き、
# コンテナを立てずに呼び出し順序と、失敗したときの止まり方を確認する。
# DB の中身やコンテナの起動そのものは確認しない。
#
# 使い方: ./tests/init/run.sh

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PASS=0
FAIL=0
FAILED_CASES=()

# ケースごとに一時ディレクトリを作り直す。
# init.sh と scripts と env.example をコピーし、スタブを bin/docker に置く。
setup_case() {
    CASE_DIR="$(mktemp -d)"
    mkdir -p "$CASE_DIR/bin" "$CASE_DIR/work"
    cp "$ROOT/init.sh" "$CASE_DIR/work/"
    cp -r "$ROOT/scripts" "$CASE_DIR/work/"
    cp -r "$ROOT/app" "$CASE_DIR/work/"
    cp "$ROOT/env.example" "$CASE_DIR/work/"
    cp "$ROOT/tests/init/docker-stub" "$CASE_DIR/bin/docker"
    chmod +x "$CASE_DIR/bin/docker" "$CASE_DIR/work/init.sh"
    export DOCKER_LOG="$CASE_DIR/calls.log"
    : > "$DOCKER_LOG"
    unset FAIL_MATCH
}

teardown_case() {
    rm -rf "$CASE_DIR"
}

# 一時ディレクトリの中で init.sh を実行する。標準入力は端末ではない。
run_init() {
    (cd "$CASE_DIR/work" && PATH="$CASE_DIR/bin:$PATH" ./init.sh "$@" </dev/null)
}

# 対話端末がある状態で init.sh を実行する。
run_init_tty() {
    (cd "$CASE_DIR/work" && PATH="$CASE_DIR/bin:$PATH" script -qec "./init.sh $*" /dev/null </dev/null)
}

report() {
    local name="$1"
    local ok="$2"
    if [ "$ok" -eq 0 ]; then
        echo "PASS: $name"
        PASS=$((PASS + 1))
    else
        echo "FAIL: $name"
        FAIL=$((FAIL + 1))
        FAILED_CASES+=("$name")
        echo "--- docker 呼び出し記録 ---"
        cat "$DOCKER_LOG"
        echo "---------------------------"
    fi
}

# 記録の中に文字列が含まれるか
log_contains() {
    grep -qF "$1" "$DOCKER_LOG"
}

# 記録の中に文字列が含まれないか
log_not_contains() {
    ! grep -qF "$1" "$DOCKER_LOG"
}

# --- ケース1: ヘルプが出る ---
setup_case
out="$(run_init help 2>&1)"
code=$?
[ "$code" -eq 0 ] && [[ "$out" == *"使い方"* ]]
report "help が出る" $?
teardown_case

# --- ケース2: 不明なサブコマンドは失敗する ---
setup_case
run_init bogus >/dev/null 2>&1
code=$?
[ "$code" -ne 0 ]
report "不明なサブコマンドは失敗する" $?
teardown_case

# --- ケース3: db の正常な順序 ---
setup_case
cp "$CASE_DIR/work/env.example" "$CASE_DIR/work/.env"
run_init db >/dev/null 2>&1
code=$?
expected="docker compose up -d db
docker compose exec -T db pg_isready -U postgres -d datacore_db
docker compose run --rm -T --no-deps fastapi alembic upgrade head
docker compose run --rm -T --no-deps fastapi python -m app.infrastructure.db.initializer"
actual="$(cat "$DOCKER_LOG")"
[ "$code" -eq 0 ] && [ "$actual" = "$expected" ]
report "db が正しい順序で呼ばれる" $?
teardown_case

# --- ケース4: マイグレーション失敗で止まる ---
setup_case
cp "$CASE_DIR/work/env.example" "$CASE_DIR/work/.env"
export FAIL_MATCH="alembic"
run_init db >/dev/null 2>&1
code=$?
[ "$code" -ne 0 ] && log_not_contains "initializer"
report "マイグレーション失敗で止まり初期化が呼ばれない" $?
teardown_case

# --- ケース5: addon-setup は非対話でエラーになる ---
setup_case
cp "$CASE_DIR/work/env.example" "$CASE_DIR/work/.env"
sed -i 's/^ENABLED_L3_ADDONS=.*/ENABLED_L3_ADDONS=gpx_points/' "$CASE_DIR/work/.env"
run_init addon-setup >/dev/null 2>&1
code=$?
[ "$code" -ne 0 ] && log_not_contains "check_addon_declarations"
report "addon-setup は非対話でエラーになる" $?
teardown_case

# --- ケース6: 宣言確認が失敗したら setup が呼ばれない ---
if command -v script >/dev/null 2>&1; then
    setup_case
    cp "$CASE_DIR/work/env.example" "$CASE_DIR/work/.env"
    sed -i 's/^ENABLED_L3_ADDONS=.*/ENABLED_L3_ADDONS=gpx_points/' "$CASE_DIR/work/.env"
    export FAIL_MATCH="check_addon_declarations graph"
    run_init_tty addon-setup >/dev/null 2>&1
    code=$?
    [ "$code" -ne 0 ] && log_contains "check_addon_declarations graph" && log_not_contains "addons.gpx_points.setup"
    report "宣言確認が失敗したら setup が呼ばれない" $?
    teardown_case
else
    echo "SKIP: 宣言確認の失敗（script コマンドがない）"
fi

# --- ケース7: env は非対話でアドオン選択に進めずエラーになる ---
setup_case
# ポート確認で止まらないよう、使われにくいポートへ寄せる
sed -i 's/^POSTGRES_PORT=.*/POSTGRES_PORT=15432/; s/^FLOWER_PORT=.*/FLOWER_PORT=15555/; s/^WEB_PORT=.*/WEB_PORT=18000/; s/^METABASE_PORT=.*/METABASE_PORT=13001/' "$CASE_DIR/work/env.example"
out="$(run_init env 2>&1)"
code=$?
[ "$code" -ne 0 ] && [[ "$out" == *"対話端末が必要"* ]]
report "env は非対話でエラーになる" $?
teardown_case

# --- ケース8: reset は非対話でキャンセルされ、ボリュームを消さない ---
setup_case
cp "$CASE_DIR/work/env.example" "$CASE_DIR/work/.env"
run_init reset >/dev/null 2>&1
code=$?
[ "$code" -eq 0 ] && log_not_contains "down -v"
report "reset は非対話でキャンセルされる" $?
teardown_case

# --- ケース9: up --analytics の流れ ---
setup_case
cp "$CASE_DIR/work/env.example" "$CASE_DIR/work/.env"
run_init up --analytics >/dev/null 2>&1
code=$?
[ "$code" -eq 0 ] && log_contains "CREATE DATABASE" && log_contains "docker compose --profile analytics up -d" && log_contains "docker compose ps"
report "up --analytics が Metabase 用 DB を作って起動する" $?
teardown_case

echo ""
echo "結果: PASS $PASS / FAIL $FAIL"
if [ "$FAIL" -gt 0 ]; then
    printf '失敗: %s\n' "${FAILED_CASES[@]}"
    exit 1
fi
exit 0
