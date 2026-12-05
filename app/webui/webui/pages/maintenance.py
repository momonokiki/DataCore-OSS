# app/webui/webui/pages/maintenance.py

from typing import Any, Dict

import reflex as rx

from ..state import WebUIState
from ..styles import COLOR_THEME, CARD_STYLE
from ..layout import common_layout


def status_badge(status: rx.Var[str]) -> rx.Component:
    """状態キー (ok / anomaly / failed / running / never_run) からバッジを作る"""
    return rx.match(
        status,
        ("ok", rx.badge("正常", variant="surface", color_scheme="teal")),
        ("anomaly", rx.badge("異常あり", variant="surface", color_scheme="amber")),
        ("failed", rx.badge("失敗", variant="surface", color_scheme="red")),
        ("running", rx.badge("実行中", variant="surface", color_scheme="blue")),
        ("never_run", rx.badge("未実行", variant="surface", color_scheme="gray")),
        rx.badge("不明", variant="surface", color_scheme="gray"),
    )


def maintenance_job_item(job: rx.Var[Dict[str, Any]]) -> rx.Component:
    """周期ジョブ1件の状態 (最終実行・要約・次回予定・実行ボタン)"""
    return rx.vstack(
        rx.hstack(
            rx.text(
                job["display_name"],
                font_weight="bold",
                size="3",
                color=COLOR_THEME["text_main"],
            ),
            rx.spacer(),
            status_badge(job["status"]),
            width="100%",
            align_items="center",
        ),
        rx.hstack(
            rx.text("最終実行", size="2", color="gray", width="80px"),
            rx.text(
                job["last_run_text"],
                size="2",
                color=COLOR_THEME["text_main"],
            ),
            width="100%",
            align_items="center",
        ),
        rx.cond(
            job["summary_text"] != "",
            rx.hstack(
                rx.text("結果", size="2", color="gray", width="80px"),
                rx.text(
                    job["summary_text"],
                    size="2",
                    color=COLOR_THEME["text_main"],
                ),
                width="100%",
                align_items="center",
            ),
        ),
        rx.hstack(
            rx.text("次回予定", size="2", color="gray", width="80px"),
            rx.text(
                job["next_run_text"],
                size="2",
                color=COLOR_THEME["text_main"],
            ),
            width="100%",
            align_items="center",
        ),
        rx.cond(
            job["is_overdue"],
            rx.text(
                "⚠ 予定を過ぎても実行されていません",
                size="2",
                color="red",
                font_weight="bold",
            ),
        ),
        rx.cond(
            job["error_text"] != "",
            rx.text(
                job["error_text"],
                size="1",
                color="red",
            ),
        ),
        rx.hstack(
            rx.button(
                "今すぐ実行",
                on_click=WebUIState.run_maintenance_job(job["job_name"]),
                disabled=job["is_running"],
                size="2",
            ),
            width="100%",
        ),
        width="100%",
        border_bottom=f"1px solid {COLOR_THEME['border']}",
        padding_y="3",
        align_items="start",
        spacing="2",
    )


def maintenance_content() -> rx.Component:
    """管理画面: 周期ジョブの状態一覧と手動実行"""
    return rx.vstack(
        rx.box(
            rx.vstack(
                rx.heading(
                    "周期ジョブの状態",
                    size="4",
                    color=COLOR_THEME["text_main"],
                ),
                rx.text(
                    "maintenance ジョブ (リンク確認など) の最終実行と次回予定です。次回予定を過ぎても最終実行が更新されない場合、確認自体が止まっている可能性があります。",
                    size="2",
                    color="gray",
                ),
                rx.divider(
                    border_color=COLOR_THEME["border"],
                ),
                rx.foreach(
                    WebUIState.maintenance_jobs,
                    maintenance_job_item,
                ),
                rx.cond(
                    WebUIState.maintenance_message,
                    rx.text(
                        WebUIState.maintenance_message,
                        size="2",
                        color=COLOR_THEME["text_main"],
                    ),
                ),
                rx.cond(
                    WebUIState.maintenance_error,
                    rx.text(
                        WebUIState.maintenance_error,
                        size="1",
                        color="red",
                    ),
                ),
                rx.button(
                    "更新",
                    on_click=WebUIState.load_maintenance_status,
                    loading=WebUIState.is_maintenance_loading,
                    size="2",
                ),
                spacing="3",
                width="100%",
            ),
            **CARD_STYLE,
        ),
        spacing="4",
        width="100%",
    )


def maintenance_page() -> rx.Component:
    """管理画面 (周期ジョブ)"""
    return common_layout(
        maintenance_content(),
        "🛠️ 管理 (Maintenance)",
    )
