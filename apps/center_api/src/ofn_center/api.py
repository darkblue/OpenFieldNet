import asyncio
import hashlib
import hmac
import os
import secrets
import time
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from ofn_protocol.operations import Intent
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .grants import Grant, load_grants, token_grant
from .ingest import Ingest, log
from .operations import Conflict, Operations
from .store import Store

OP_COOKIE = "ofn_sim_operator"
COOKIE = "ofn_viewer"


class Login(BaseModel):
    token: str = Field(min_length=1, max_length=256)


def signature(value: str, secret: str) -> str:
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def authorized(cookie: str | None, secret: str) -> bool:
    if not cookie or len(cookie) > 200:
        return False
    try:
        expiry, nonce, sig = cookie.split(".")
        return int(expiry) > time.time() and hmac.compare_digest(
            signature(f"{expiry}.{nonce}", secret), sig
        )
    except (ValueError, TypeError):
        return False


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        secret = os.environ["OFN_VIEWER_TOKEN"]
        if len(secret) < 16:
            raise RuntimeError("Provide a viewer token of at least 16 characters")
        app.state.secret = secret
        store = Store(os.environ["DATABASE_URL"])
        app.state.store = store
        app.state.grants = load_grants(secret)
        app.state.operations = Operations(store.engine)
        ingest = Ingest(store, app.state.operations)
        app.state.ingest = ingest
        task = asyncio.create_task(ingest.run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            store.engine.dispose()

    app = FastAPI(
        title="OpenFieldNet",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    def require(request: Request) -> None:
        if not authorized(request.cookies.get(COOKIE), app.state.secret):
            raise HTTPException(401, "Viewer session required")

    def grant_for(cookie: str | None) -> Grant | None:
        if not cookie:
            return None
        actor, _, ticket = cookie.partition(":")
        grant = app.state.grants.get(actor)
        if grant and authorized(ticket, grant.token.get_secret_value()):
            return grant
        return None

    def snapshot(operator_cookie: str | None = None):
        grant = grant_for(operator_cookie)
        return {
            "devices": app.state.store.snapshot(),
            "simulation": app.state.operations.snapshot(),
            "operator": None
            if not grant
            else {"actor": grant.actor, "devices": sorted(grant.devices)},
            "broker_connected": app.state.ingest.ready,
            "server_time": datetime.now(UTC).isoformat(),
            "stale_after_s": 5,
        }

    @app.get("/healthz")
    def health():
        try:
            with app.state.store.engine.connect() as conn:
                conn.execute(text("SELECT device_id FROM device_state LIMIT 1"))
        except SQLAlchemyError:
            raise HTTPException(503, "database unavailable")
        if not app.state.ingest.ready:
            raise HTTPException(503, "MQTT subscription unavailable")
        return {"status": "ready"}

    @app.post("/api/v1/session")
    def login(body: Login, request: Request, response: Response):
        grant = token_grant(body.token, app.state.grants)
        if not grant and not secrets.compare_digest(body.token.encode(), app.state.secret.encode()):
            log("session_login", granted=False)
            raise HTTPException(401, "Invalid viewer token")
        value = f"{int(time.time()) + 3600}.{secrets.token_hex(16)}"
        response.set_cookie(
            COOKIE,
            f"{value}.{signature(value, app.state.secret)}",
            max_age=3600,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https" or os.getenv("OFN_SECURE_COOKIE") == "1",
        )
        response.headers["Cache-Control"] = "no-store"
        log("session_login", granted=True, actor=grant.actor if grant else "viewer")
        if grant:
            response.set_cookie(
                OP_COOKIE,
                f"{grant.actor}:{value}.{signature(value, grant.token.get_secret_value())}",
                max_age=3600,
                httponly=True,
                samesite="strict",
                secure=request.url.scheme == "https" or os.getenv("OFN_SECURE_COOKIE") == "1",
            )
        else:
            response.delete_cookie(OP_COOKIE)
        return {"role": "operator" if grant else "viewer"}

    @app.post("/api/v1/simulation/requests")
    def operation(body: Intent, request: Request):
        require(request)
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "origin_mismatch")
        grant = grant_for(request.cookies.get(OP_COOKIE))
        if not grant or body.device_id not in grant.devices:
            app.state.operations.denied(grant.actor if grant else "viewer", body)
            raise HTTPException(403, "insufficient_grant")
        try:
            return app.state.operations.submit(
                grant.actor, body, app.state.ingest.dispatcher(), datetime.now(UTC)
            )
        except Conflict:
            app.state.operations.denied(grant.actor, body, "request_id_conflict")
            raise HTTPException(409, "request_id_conflict")

    @app.get("/api/v1/simulation/requests/{request_id}")
    def operation_result(request_id: UUID, request: Request):
        require(request)
        result = app.state.operations.lookup(request_id, datetime.now(UTC))
        if result is None:
            raise HTTPException(404, "unknown_request")
        return result

    @app.get("/api/v1/state")
    def state(request: Request):
        require(request)
        return snapshot(request.cookies.get(OP_COOKIE))

    @app.get("/api/v1/events")
    def events(request: Request):
        require(request)
        return app.state.store.history()

    @app.get("/metrics")
    def metrics(request: Request):
        require(request)
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.websocket("/api/v1/live")
    async def live(ws: WebSocket):
        cookie = ws.cookies.get(COOKIE)
        origin = ws.headers.get("origin")
        if (origin and urlsplit(origin).netloc != ws.headers.get("host")) or not authorized(
            cookie, app.state.secret
        ):
            await ws.close(code=1008)
            return
        await ws.accept()
        try:
            while authorized(cookie, app.state.secret):
                data = await asyncio.to_thread(snapshot, ws.cookies.get(OP_COOKIE))
                await asyncio.wait_for(ws.send_json(data), timeout=3)
                await asyncio.sleep(1)
            await ws.close(code=1008)
        except (WebSocketDisconnect, RuntimeError, TimeoutError):
            return

    return app


app = create_app()
