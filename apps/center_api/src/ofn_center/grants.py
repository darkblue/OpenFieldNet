import json
import os
import secrets

from ofn_protocol import DEVICES
from ofn_protocol.operations import Aircraft
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    actor: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    token: SecretStr = Field(min_length=24)
    devices: set[Aircraft] = Field(min_length=1)


def load_grants(viewer: str) -> dict[str, Grant]:
    extra = json.loads(os.getenv("OFN_OPERATOR_GRANTS", "[]"))
    if not isinstance(extra, list):
        raise TypeError("OFN_OPERATOR_GRANTS must be a list")
    if token := os.getenv("OFN_OPERATOR_TOKEN"):
        extra.append({"actor": "demo-operator", "token": token, "devices": DEVICES})
    grants = {}
    used = {viewer}
    for raw in extra:
        grant = Grant.model_validate(raw)
        value = grant.token.get_secret_value()
        if grant.actor in grants or grant.actor == "viewer" or value in used:
            raise RuntimeError("Simulation credentials and principals must be distinct")
        grants[grant.actor] = grant
        used.add(value)
    return grants


def token_grant(value: str, grants: dict[str, Grant]) -> Grant | None:
    return next(
        (
            g
            for g in grants.values()
            if secrets.compare_digest(value.encode(), g.token.get_secret_value().encode())
        ),
        None,
    )
