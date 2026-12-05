from celery import Celery
from celery.schedules import crontab

import app.db_all_models
from app.core.config import settings


print("=== [Celery Config] Initializing Celery App ===")

# Celery application instance
celery_app = Celery(
    "datacore_tasks",
    broker=settings.CELERY_BROKER_URL,
)

# Result backend
RESULT_BACKEND_URL = settings.CELERY_BROKER_URL.replace(
    "sqla+postgresql://",
    "db+postgresql://",
)

# Celery configuration
celery_app.conf.update(
    task_ignore_result=False,
    task_store_errors_even_if_ignored=True,
    result_backend=RESULT_BACKEND_URL,
    worker_send_task_events=True,
    broker_transport_options={},
    timezone=settings.TIMEZONE,
    # ---------------------------------------------------------
    # Beat schedule (周期ジョブはここに集約する)
    # 定期実行の一覧が1か所で見えるようにするため、
    # スケジュールは各ジョブ側ではなくここに並べる。
    # ---------------------------------------------------------
    beat_schedule={
        # L1保存リンク確認 (存在確認 + 孤児検出): 毎日
        # 時刻は .env (LINK_CHECK_HOUR / LINK_CHECK_MINUTE) で変更できる
        "maintenance-link-check-daily": {
            "task": "maintenance.link_check",
            "schedule": crontab(
                hour=settings.LINK_CHECK_HOUR,
                minute=settings.LINK_CHECK_MINUTE,
            ),
            "options": {"queue": "maintenance"},
        },
        # L1保存リンク確認 (ハッシュ再計算を含む): 毎週
        # 曜日は .env (LINK_CHECK_HASH_DAY_OF_WEEK) で変更できる
        "maintenance-link-check-hash-weekly": {
            "task": "maintenance.link_check_hash",
            "schedule": crontab(
                day_of_week=settings.LINK_CHECK_HASH_DAY_OF_WEEK,
                hour=settings.LINK_CHECK_HASH_HOUR,
                minute=settings.LINK_CHECK_HASH_MINUTE,
            ),
            "options": {"queue": "maintenance"},
        },
    },
)

