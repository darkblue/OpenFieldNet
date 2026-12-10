from sqlalchemy import JSON, Column, Integer, String, Table, select

from .op_tables import metadata

risks = Table(
    "navigation_risk_events",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("device_id", String(48), nullable=False, index=True),
    Column("message_id", String(36), unique=True, nullable=False),
    Column("recorded_at", String(40), nullable=False),
    Column("signature", String(512), nullable=False),
    Column("assessment", JSON, nullable=False),
)


def record_transition(db, product: dict, identity: str, message_id: str, recorded_at: str) -> None:
    codes = ",".join(sorted(row["code"] for row in product["findings"]))
    signature = f"{product['state']}:{codes}"
    previous = db.execute(
        select(risks.c.signature)
        .where(risks.c.device_id == identity)
        .order_by(risks.c.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if signature != previous and (previous is not None or product["state"] != "NORMAL"):
        db.execute(
            risks.insert().values(
                device_id=identity,
                message_id=message_id,
                recorded_at=recorded_at,
                signature=signature,
                assessment=product,
            )
        )


def history(store, device: str | None) -> list[dict]:
    stmt = select(risks).order_by(risks.c.id.desc()).limit(60)
    if device:
        stmt = stmt.where(risks.c.device_id == device)
    with store.engine.connect() as db:
        return [dict(row) for row in db.execute(stmt).mappings()]
