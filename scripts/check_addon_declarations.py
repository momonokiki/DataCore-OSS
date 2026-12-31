"""L3 アドオン宣言 (addon.json) の設定時検証。

init.sh addon-setup の前後で呼ばれる運用スクリプト。

  graph  : setup ループ前。宣言同士の整合性を確認する。DB は見ない。
           addon_ 接頭語のテーブルだけを宣言同士で解決し、
           接頭語のないテーブル (l1_files / l2_artifacts 等) はここでは見ない。
  tables : setup ループ後。宣言に出てくる全テーブルの DB 実在を確認する。

検証対象は有効なアドオン (ENABLED_L3_ADDONS) のみ。
満たされていない requires については、発見した全部の宣言から
作るアドオンを検索し、有効化すべきアドオンを伝える。
違反があれば終了コード 1 で止める。

artifact 型名の照合と実行時の前提確認は、今回は対象外 (保留)。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ADDONS_DIR = (
    Path(__file__).resolve().parent.parent
    / "app" / "layers" / "l3_structured" / "addons"
)
PAGES_DIR = Path(__file__).resolve().parent.parent / "app" / "pages"
ADDON_TABLE_PREFIX = "addon_"
NEEDS_PATH_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(\[\])?(\.[A-Za-z_][A-Za-z0-9_]*(\[\])?)*$"
)
REQUIRES_KEYS = {"table", "view", "artifact", "needs"}


def load_declarations() -> tuple[dict[str, dict], dict[str, str]]:
    """addons/*/addon.json を全部読む。

    戻り値は (宣言 dict, 読み込み・形のエラー dict)。どちらもキー=フォルダ名。
    """
    declarations: dict[str, dict] = {}
    errors: dict[str, str] = {}
    if not ADDONS_DIR.is_dir():
        return declarations, errors
    for addon_dir in sorted(ADDONS_DIR.iterdir()):
        if not addon_dir.is_dir():
            continue
        path = addon_dir / "addon.json"
        if not path.is_file():
            continue
        try:
            decl = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            errors[addon_dir.name] = f"addon.json を読めません: {e}"
            continue
        problem = validate_shape(addon_dir.name, decl)
        if problem:
            errors[addon_dir.name] = problem
            continue
        declarations[addon_dir.name] = decl

    # 読み側アドオン（ページ）の宣言も同じ語彙で読む。
    # produces を持たないページは空リストとして扱う。
    if PAGES_DIR.is_dir():
        for page_dir in sorted(PAGES_DIR.iterdir()):
            if not page_dir.is_dir():
                continue
            path = page_dir / "page.json"
            if not path.is_file():
                continue
            try:
                decl = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as e:
                errors[page_dir.name] = f"page.json を読めません: {e}"
                continue
            if isinstance(decl, dict):
                decl.setdefault("produces", [])
            problem = validate_shape(page_dir.name, decl)
            if problem:
                errors[page_dir.name] = problem
                continue
            declarations[page_dir.name] = decl
    return declarations, errors


def validate_shape(folder_name: str, decl: object) -> str | None:
    """宣言の形を確認する。問題があれば説明文、なければ None。"""
    if not isinstance(decl, dict):
        return "宣言が JSON オブジェクトではありません"
    if decl.get("name") != folder_name:
        return (
            f"name ({decl.get('name')!r}) がフォルダ名 ({folder_name}) "
            "と一致しません"
        )
    produces = decl.get("produces")
    if not isinstance(produces, list) or not all(
        isinstance(t, str) for t in produces
    ):
        return "produces はテーブル名のリストである必要があります"
    for table in produces:
        if not table.startswith(ADDON_TABLE_PREFIX):
            return (
                f"produces の {table} は {ADDON_TABLE_PREFIX} で始まっていません"
                " (アドオンテーブルの接頭語ルール)"
            )
    views = decl.get("views", [])
    if not isinstance(views, list) or not all(
        isinstance(v, str) and v.startswith("v_") for v in views
    ):
        return "views は v_ で始まるビュー名のリストである必要があります"
    requires = decl.get("requires")
    if not isinstance(requires, list):
        return "requires はリストである必要があります"
    for entry in requires:
        if not isinstance(entry, dict):
            return "requires の要素はオブジェクトである必要があります"
        unknown = set(entry) - REQUIRES_KEYS
        if unknown:
            return f"requires に未知のキーがあります: {sorted(unknown)}"
        has_table = isinstance(entry.get("table"), str) and bool(entry["table"])
        has_view = isinstance(entry.get("view"), str) and entry["view"].startswith("v_")
        if has_table == has_view:
            return "requires には table か view のどちらか一方だけが必要です"
        if "artifact" in entry and not isinstance(entry["artifact"], str):
            return "requires の artifact は型名である必要があります"
        needs = entry.get("needs", [])
        if not isinstance(needs, list) or not all(
            isinstance(n, str) and NEEDS_PATH_RE.match(n) for n in needs
        ):
            return f"needs の形が不正です: {needs!r}"
    return None


def producers_of(table: str, declarations: dict[str, dict]) -> list[str]:
    """table を produces に宣言しているアドオン名の一覧。"""
    return [name for name, d in declarations.items() if table in d["produces"]]


def view_producers_of(view: str, declarations: dict[str, dict]) -> list[str]:
    """view を views に宣言しているアドオン名の一覧。"""
    return [name for name, d in declarations.items() if view in d.get("views", [])]


def transitive_needs(
    candidate: str, enabled: set[str], declarations: dict[str, dict]
) -> tuple[set[str], list[str]]:
    """candidate を有効化した場合に追加で必要になるアドオンと解決不能テーブル。

    作る候補が複数いるテーブルは「どれか1つ」で満たせるため、
    ここでは追加対象に含めず、解決可能として扱う。
    """
    planned = set(enabled) | {candidate}
    additional: set[str] = set()
    unresolvable: list[str] = []
    queue = [candidate]
    while queue:
        current = queue.pop()
        for entry in declarations[current]["requires"]:
            table = entry.get("table")
            if not table or not table.startswith(ADDON_TABLE_PREFIX):
                continue
            makers = producers_of(table, declarations)
            if any(m in planned for m in makers):
                continue
            if not makers:
                if table not in unresolvable:
                    unresolvable.append(table)
                continue
            if len(makers) == 1:
                planned.add(makers[0])
                additional.add(makers[0])
                queue.append(makers[0])
    return additional, unresolvable


def find_cycle(enabled: list[str], declarations: dict[str, dict]) -> list[str]:
    """有効なアドオン同士の依存循環を探す。なければ空リスト。"""
    enabled_set = set(enabled)
    graph: dict[str, list[str]] = {}
    for name in enabled:
        deps: list[str] = []
        for entry in declarations[name]["requires"]:
            table = entry.get("table")
            makers = []
            if table and table.startswith(ADDON_TABLE_PREFIX):
                makers = producers_of(table, declarations)
            elif entry.get("view"):
                makers = view_producers_of(entry["view"], declarations)
            for maker in makers:
                if maker in enabled_set and maker != name and maker not in deps:
                    deps.append(maker)
        graph[name] = deps

    white, gray, black = 0, 1, 2
    color = {n: white for n in enabled}
    stack: list[str] = []

    def dfs(node: str) -> list[str] | None:
        color[node] = gray
        stack.append(node)
        for dep in graph[node]:
            if color[dep] == gray:
                return stack[stack.index(dep):] + [dep]
            if color[dep] == white:
                found = dfs(dep)
                if found:
                    return found
        stack.pop()
        color[node] = black
        return None

    for name in enabled:
        if color[name] == white:
            found = dfs(name)
            if found:
                return found
    return []


def check_graph(
    enabled: list[str],
    declarations: dict[str, dict],
    load_errors: dict[str, str],
) -> list[str]:
    """宣言同士の整合性を確認し、違反メッセージのリストを返す。"""
    problems: list[str] = []
    enabled_set = set(enabled)

    for name in enabled:
        if name in load_errors:
            problems.append(f"{name}: {load_errors[name]}")
        elif name not in declarations:
            problems.append(
                f"{name}: addon.json がありません (宣言なしでは検証できません)"
            )

    usable = [n for n in enabled if n in declarations]

    # produces の重複
    owner: dict[str, str] = {}
    for name in usable:
        for table in declarations[name]["produces"]:
            if table in owner:
                problems.append(
                    f"{table} を {owner[table]} と {name} の両方が "
                    "produces に宣言しています"
                )
            else:
                owner[table] = name

    # views の重複
    view_owner: dict[str, str] = {}
    for name in usable:
        for view in declarations[name].get("views", []):
            if view in view_owner:
                problems.append(
                    f"{view} を {view_owner[view]} と {name} の両方が "
                    "views に宣言しています"
                )
            else:
                view_owner[view] = name

    # requires の解決 (addon_ テーブルとビュー)
    for name in usable:
        for entry in declarations[name]["requires"]:
            if entry.get("view"):
                table = entry["view"]
                makers = view_producers_of(table, declarations)
            else:
                table = entry["table"]
                if not table.startswith(ADDON_TABLE_PREFIX):
                    continue
                makers = producers_of(table, declarations)
            if any(m in enabled_set for m in makers):
                continue
            if not makers:
                problems.append(
                    f"{name} が {table} を要求していますが、"
                    "作るアドオンが存在しません (宣言の誤りか、アドオンの欠落)"
                )
                continue
            suggestions = []
            for maker in makers:
                additional, unresolvable = transitive_needs(
                    maker, enabled_set, declarations
                )
                note = ""
                if additional:
                    note += (
                        f" (あわせて {', '.join(sorted(additional))} も必要です)"
                    )
                if unresolvable:
                    note += (
                        f" (ただし {', '.join(unresolvable)} は"
                        "作るアドオンがありません)"
                    )
                suggestions.append(f"{maker} を有効化してください{note}")
            problems.append(
                f"{name} が {table} を要求していますが、"
                "作るアドオンが有効になっていません。\n"
                + "\n".join(f"    -> {s}" for s in suggestions)
            )

    cycle = find_cycle(usable, declarations)
    if cycle:
        problems.append("依存が循環しています: " + " -> ".join(cycle))

    return problems


def check_tables(
    enabled: list[str],
    declarations: dict[str, dict],
    existing_tables: set[str],
) -> list[str]:
    """宣言に出てくる全テーブルが DB に実在するか確認する。"""
    problems: list[str] = []
    for name in enabled:
        decl = declarations.get(name)
        if decl is None:
            problems.append(f"{name}: addon.json がありません")
            continue
        declared = (
            list(decl["produces"])
            + list(decl.get("views", []))
            + [e.get("table") or e.get("view") for e in decl["requires"]]
        )
        for table in dict.fromkeys(declared):
            if table not in existing_tables:
                problems.append(
                    f"{name} の宣言にある {table} が DB に実在しません"
                )
    return problems


def enabled_addons() -> list[str]:
    from app.core.config import settings

    enabled = [
        n.strip() for n in settings.ENABLED_L3_ADDONS.split(",") if n.strip()
    ]
    enabled += [n.strip() for n in settings.CORE_PAGE_ADDONS.split(",") if n.strip()]
    enabled += [
        n.strip() for n in settings.ENABLED_PAGE_ADDONS.split(",") if n.strip()
    ]
    return list(dict.fromkeys(enabled))


def fetch_existing_tables() -> set[str]:
    from sqlalchemy import text

    from app.infrastructure.db.session import get_sync_db_session

    with get_sync_db_session() as session:
        rows = session.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
        )
        return {row[0] for row in rows}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in ("graph", "tables"):
        print(
            "使い方: python -m scripts.check_addon_declarations graph|tables",
            file=sys.stderr,
        )
        return 2
    phase = argv[1]
    enabled = enabled_addons()
    declarations, load_errors = load_declarations()

    # 無効なアドオンの宣言エラーは警告に留める (検索対象から外れるだけ)
    for name, message in sorted(load_errors.items()):
        if name not in enabled:
            print(
                f"警告: 無効なアドオン {name} の宣言を読めません: {message}",
                file=sys.stderr,
            )

    if phase == "graph":
        problems = check_graph(enabled, declarations, load_errors)
    else:
        try:
            existing = fetch_existing_tables()
        except Exception as e:
            print(f"エラー: DB に接続できません: {e}", file=sys.stderr)
            return 1
        problems = check_tables(enabled, declarations, existing)

    if problems:
        print(f"エラー: アドオン宣言の検証に失敗しました ({phase})", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print(f"-> アドオン宣言の検証 OK ({phase}, 有効: {', '.join(enabled) or 'なし'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
