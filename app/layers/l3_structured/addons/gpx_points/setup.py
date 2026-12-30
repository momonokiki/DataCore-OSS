# app/layers/l3_structured/addons/gpx_points/setup.py
import uuid

import app.db_all_models  # SQLAlchemyマッピングのインポート関係を解決
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.infrastructure.db.models.l3_tools import L3Tool
from app.infrastructure.db.session import get_sync_db_session, sync_engine
from app.layers.l3_structured.addons.gpx_points.models import GpxPoint
from app.layers.l3_structured.addons.gpx_points.service import TOOL_NAME, TOOL_VERSION


def main():
    print("Initializing GPX Point DB Tables...")
    with sync_engine.begin() as connection:
        GpxPoint.__table__.create(connection, checkfirst=True)

    with get_sync_db_session() as session:
        session.execute(
            insert(L3Tool).values(
                id=uuid.uuid4(),
                name=TOOL_NAME,
                model_name="gpx_track_point_parser",
                prompt_version=TOOL_VERSION,
                config={},
                is_active=True,
            ).on_conflict_do_nothing(index_elements=[L3Tool.name])
        )

        tool = session.execute(select(L3Tool).where(L3Tool.name == TOOL_NAME)).scalar_one()
        if tool.prompt_version != TOOL_VERSION:
            raise ValueError(f"Provenance mismatch for tool '{TOOL_NAME}'. Code version has been updated without updating tool records.")

        print(f"-> L3 Tool Configured: [ {TOOL_NAME} ] (Internal Version: {TOOL_VERSION})")

    print("GPX point tables and tools are fully configured.")


if __name__ == "__main__":
    main()
