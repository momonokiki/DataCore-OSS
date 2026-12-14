"""読み側アドオン（UI アドオン）の機構。

app/pages/ 直下のフォルダを走査し、page.json（宣言）を持ち、
有効化されているものをページアドオンとして登録する。
有効化は必須ページ（config の CORE_PAGE_ADDONS、既定値つき）と
env の ENABLED_PAGE_ADDONS（追加分）で決まる。

    app/pages/<name>/
      page.json    宣言（名前、表示名、メニュー順、読むテーブル）
      api.py       データ取得 API のルーター（任意）
      *.sql        抽出 SQL（任意）
      web/         ブラウザへ配る HTML/CSS/JS（任意）

登録の内容:
  - api.py の router を FastAPI へ登録する
  - web/ を /web/<name>/ に静的マウントする
  - GET /api/v1/pages で宣言一覧を返し、common.js がメニューを組み立てる

共通部品（app/web/）は最後に /web へマウントする。
ページが増えても main.py は触らない。
"""

import importlib.util
import json
import logging
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes.auth import get_current_user_id
from app.core.config import settings

logger = logging.getLogger("datacore.pages")

PAGES_DIR = Path(__file__).resolve().parent
COMMON_WEB_DIR = PAGES_DIR.parent / "web"

def enabled_page_addons() -> set[str]:
    """有効なページアドオン名の集合。必須ページ＋env の追加分。

    必須ページは config の CORE_PAGE_ADDONS（既定値つき）で決まる。
    """
    names = settings.CORE_PAGE_ADDONS.split(",") + settings.ENABLED_PAGE_ADDONS.split(",")
    return {name.strip() for name in names if name.strip()}


def discover_page_addons() -> list[dict]:
    """app/pages/ 直下から page.json を持つフォルダを宣言として集める。"""
    addons = []
    for child in sorted(PAGES_DIR.iterdir()):
        declaration_path = child / "page.json"
        if not child.is_dir() or not declaration_path.is_file():
            continue
        declaration = json.loads(declaration_path.read_text(encoding="utf-8"))
        if declaration.get("name") != child.name:
            logger.warning(
                "page.json の name がフォルダ名と一致しません: %s", child.name
            )
            continue
        declaration["_dir"] = child
        addons.append(declaration)
    enabled = enabled_page_addons()
    addons = [d for d in addons if d["name"] in enabled]
    addons.sort(key=lambda d: (d.get("menu_order", 100), d["name"]))
    return addons


def _load_api_router(addon_dir: Path):
    """アドオンの api.py を読み込み、router を返す。無ければ None。"""
    api_path = addon_dir / "api.py"
    if not api_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(
        f"datacore_page_{addon_dir.name}_api", api_path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, "router", None)


def register_page_addons(app: FastAPI) -> None:
    """ページアドオンを発見して登録し、最後に共通部品を配る。"""
    addons = discover_page_addons()

    for declaration in addons:
        name = declaration["name"]
        addon_dir = declaration["_dir"]

        router = _load_api_router(addon_dir)
        if router is not None:
            app.include_router(router)

        web_dir = addon_dir / "web"
        if web_dir.is_dir():
            app.mount(
                f"/web/{name}",
                StaticFiles(directory=web_dir, html=True),
                name=f"page-{name}",
            )

        logger.info("ページアドオンを登録しました: %s", name)

    # メニュー生成用の宣言一覧。common.js がこれを取得して組み立てる。
    menu_router = APIRouter(prefix="/api/v1/pages", tags=["pages"])

    @menu_router.get("")
    async def list_pages(user_id: str = Depends(get_current_user_id)):
        return [
            {
                "name": d["name"],
                "title": d.get("title", d["name"]),
                "path": f"/web/{d['name']}/",
            }
            for d in addons
        ]

    app.include_router(menu_router)

    # 共通部品（common.css / common.js / login.html / template.html）。
    # ページアドオンのマウントより後に置き、/web/<name>/ を先に当てる。
    if COMMON_WEB_DIR.is_dir():
        app.mount(
            "/web",
            StaticFiles(directory=COMMON_WEB_DIR, html=True),
            name="web-common",
        )
