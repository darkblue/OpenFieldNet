from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from ofn_protocol.operations import Aircraft
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Column, String, Table, select

from .op_tables import metadata

marks = Table(
    "video_landmarks",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("device_id", String(48), nullable=False, index=True),
    Column("created_at", String(40), nullable=False),
    Column("payload", JSON, nullable=False),
)

VIDEO_SOURCE = {
    "source_id": "synthetic-test-pattern",
    "origin": "generated_webm_fixture",
    "url": "/fixtures/synthetic-video.webm",
    "transport": "HTTP",
    "state": "configured",
    "recorded_fixture": True,
    "scope": "SIMULATION",
}


class VideoMark(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source_id: Literal["synthetic-test-pattern"]
    device_id: Aircraft
    frame_at: AwareDatetime
    seconds_in_clip: float = Field(ge=0, le=12)
    x_normalized: float | None = Field(default=None, ge=0, le=1)
    y_normalized: float | None = Field(default=None, ge=0, le=1)
    note: str = Field(min_length=1, max_length=240)


def add(store, mark: VideoMark, actor: str) -> dict:
    key, now = str(uuid4()), datetime.now(UTC).isoformat()
    result = mark.model_dump(mode="json") | {
        "annotation_id": key,
        "recorded_at": now,
        "actor": actor,
        "provenance": "manual_video_observation",
        "scope": "SIMULATION",
    }
    with store.engine.begin() as db:
        db.execute(
            marks.insert().values(id=key, device_id=mark.device_id, created_at=now, payload=result)
        )
    return result


def history(store, device_id: str | None) -> list[dict]:
    query = select(marks.c.payload).order_by(marks.c.created_at.desc()).limit(60)
    if device_id:
        query = query.where(marks.c.device_id == device_id)
    with store.engine.connect() as db:
        return list(db.scalars(query))
