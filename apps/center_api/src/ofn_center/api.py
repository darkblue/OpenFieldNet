import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener
from urllib.request import Request as ServiceRequest
from uuid import UUID, uuid4

from anyio import CapacityLimiter
from fastapi import FastAPI, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from ofn_mavlink.backends import ARDU, PX4, SITLSource
from ofn_mavlink.evidence import STATIONS, StationId
from ofn_protocol.observation import StationObservation
from ofn_protocol.operations import ControllerStep, Intent
from ofn_transport.mqtt import MqttTransport
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .communications import network_view
from .edge_history import EdgeArchive
from .edge_history import records as edge_records
from .grants import Grant, load_grants, token_grant
from .history_catalogue import HistoryStore
from .history_routes import configuration as history_config
from .history_routes import routes as history_routes
from .ingest import Ingest, log
from .integrity import assess
from .mavlink import Capture
from .media import configured_source
from .media import routes as media_routes
from .observations import history as observation_history
from .operations import Conflict, Operations
from .review import routes as review_routes
from .risk_events import history as risk_history
from .sitl_stations import StationArchive
from .store import Store
from .telemetry_observation import Protocol, current, query_history
from .terrain import DEMO_ROUTES, SyntheticTerrain
from .terrain_constraints import DEMO_AREAS, Candidate, Candidates, compare
from .traffic import traffic
from .video import correlate
from .video_records import VIDEO_SOURCE, VideoMark
from .video_records import add as add_video_mark
from .video_records import history as video_mark_history

OP_COOKIE = "ofn_sim_operator"
COOKIE = "ofn_viewer"


class ManualObservation(BaseModel):
    station_id: str = Field(pattern=r"^station-(fixed|mobile)-[0-9]{2,8}$")
    device_id: str = Field(pattern=r"^sim-[0-9]{2,8}$")
    note: str = Field(min_length=1, max_length=240)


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
        app.state.media = configured_source()
        app.state.media_threads = CapacityLimiter(4)
        app.state.review_threads = CapacityLimiter(1)
        store = Store(os.environ["DATABASE_URL"])
        app.state.store = store
        history_root, history_policy = history_config()
        app.state.history_store = HistoryStore(store.engine, history_root, history_policy)
        app.state.grants = load_grants(secret)
        app.state.operations = Operations(store.engine)
        ingest = Ingest(store, app.state.operations)
        app.state.ingest = ingest
        history = None
        if os.getenv("OFN_EDGE_HISTORY") == "1":
            history = EdgeArchive(store.engine, ingest.transport)
            ingest.edge_history = history
            history.start()
        app.state.edge_archive = history

        def capture_for(source: SITLSource, env: str) -> Capture:
            host = os.getenv(f"OFN_{env}_BROKER")
            transport = (
                MqttTransport(
                    "mavlink-center",
                    host=host,
                    port=int(os.getenv(f"OFN_{env}_MQTT_PORT", "8883")),
                    certs=os.environ[f"OFN_{env}_CERTS"],
                )
                if host
                else None
            )
            return Capture(store.engine, transport, source)

        captures = {
            PX4.identity: capture_for(PX4, "SITL"),
            ARDU.identity: capture_for(ARDU, "ARDU"),
        }
        app.state.captures = captures
        for capture in captures.values():
            capture.start()
        station_host = os.getenv("OFN_ARDU_BROKER")
        archive = StationArchive(
            store.engine,
            MqttTransport(
                "station-center",
                host=station_host,
                port=int(os.getenv("OFN_ARDU_MQTT_PORT", "8883")),
                certs=os.environ["OFN_ARDU_CERTS"],
            )
            if station_host and os.getenv("OFN_SITL_STATIONS") == "1"
            else None,
        )
        app.state.station_archive = archive
        archive.start()

        async def retain_history():
            while True:
                await asyncio.sleep(history_policy.get("interval_s", 300))
                try:
                    await asyncio.to_thread(app.state.history_store.automatic)
                except (OSError, ValueError, SQLAlchemyError):
                    logging.getLogger(__name__).warning("history_retention_failed")

        task = asyncio.create_task(ingest.run())
        retention = (
            asyncio.create_task(retain_history())
            if history_policy or history_root or history
            else None
        )
        try:
            yield
        finally:
            if retention:
                retention.cancel()
                with suppress(asyncio.CancelledError):
                    await retention
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            for capture in captures.values():
                await asyncio.to_thread(capture.stop)
            await asyncio.to_thread(archive.stop)
            if history:
                await asyncio.to_thread(history.stop)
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

    app.include_router(media_routes(require))
    app.include_router(history_routes(require))

    def grant_for(cookie: str | None) -> Grant | None:
        if not cookie:
            return None
        actor, _, ticket = cookie.partition(":")
        grant = app.state.grants.get(actor)
        if grant and authorized(ticket, grant.token.get_secret_value()):
            return grant
        return None

    def review_operator(request: Request) -> None:
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "origin_mismatch")
        if grant_for(request.cookies.get(OP_COOKIE)) is None:
            raise HTTPException(403, "operator_session_required")

    def snapshot(operator_cookie: str | None = None):
        grant = grant_for(operator_cookie)
        connected = app.state.ingest.ready
        now = datetime.now(UTC)
        devices = app.state.store.snapshot(include_previous=True)
        for device in devices:
            previous = device.pop("previous")
            device["queue_counters"] = app.state.ingest.queue.counters(device["device_id"])
            received = datetime.fromisoformat(device["received_at"])
            if received.tzinfo is None:
                device["received_at"] = received.replace(tzinfo=UTC).isoformat()
            if previous and device["sequence"] > previous["sequence"] + 1:
                device["sequence_gap"] = {
                    "start": previous["sequence"] + 1,
                    "end": device["sequence"] - 1,
                    "reason": "UNKNOWN",
                }
            if device.get("kind", "aircraft") == "aircraft":
                if previous and device.get("session_id") != previous.get("session_id"):
                    previous = None
                # SQLite test fixtures store naive receive time; Postgres uses timestamptz.
                device["integrity"] = assess(device, previous, now, connected)
        oldest = app.state.ingest.queue.oldest()
        return {
            "devices": devices,
            "simulation": app.state.operations.snapshot(),
            "operator": None
            if not grant
            else {"actor": grant.actor, "devices": sorted(grant.devices)},
            "broker_connected": connected,
            "server_time": now.isoformat(),
            "stale_after_s": 5,
            "telemetry_queue": {
                "depth": app.state.ingest.queue.qsize(),
                "oldest_receive_age_s": max(0, (now - oldest).total_seconds()) if oldest else None,
            },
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

    @app.get("/api/v1/mavlink/live")
    def mavlink_live(request: Request, source: Literal["px4-sih", "arducopter"] = "px4-sih"):
        require(request)
        return app.state.captures[source].summary()

    @app.get("/api/v1/mavlink/history")
    def mavlink_history(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        before: Annotated[int | None, Query(ge=1)] = None,
        source: Literal["px4-sih", "arducopter"] = "px4-sih",
    ):
        require(request)
        rows = app.state.captures[source].history(limit, before)
        return {
            "mode": "REPLAY",
            "frames": rows,
            "next_before": rows[-1]["id"] if len(rows) == limit else None,
        }

    @app.get("/api/v1/edge-history")
    def edge_history(
        request: Request,
        node_id: Annotated[str, Query(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")],
        limit: Annotated[int, Query(ge=1, le=100)] = 40,
    ):
        require(request)
        if not app.state.edge_archive:
            raise HTTPException(404, "edge_history_disabled")
        return {"mode": "REPLAY", "records": app.state.edge_archive.summary(node_id, limit)}

    @app.get("/api/v1/telemetry-observation/live")
    def telemetry_overview(
        request: Request,
        node_id: Annotated[str, Query(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")],
    ):
        require(request)
        archive = app.state.edge_archive
        if archive is None:
            raise HTTPException(404, "edge_history_disabled")
        return current(archive.db, edge_records, node_id, datetime.now(UTC))

    @app.get("/api/v1/telemetry-observation/history")
    def telemetry_history(
        request: Request,
        node_id: Annotated[str, Query(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")],
        protocol: Protocol | None = None,
        session: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_-]{1,63}$")] = None,
        message: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9_-]{1,63}$")] = None,
        start: AwareDatetime | None = None,
        end: AwareDatetime | None = None,
        before: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ):
        require(request)
        archive = app.state.edge_archive
        if archive is None:
            raise HTTPException(404, "edge_history_disabled")
        if start is not None and end is not None and start > end:
            raise HTTPException(422, "invalid_time_range")
        try:
            return query_history(
                archive.db,
                edge_records,
                node_id,
                protocol,
                session,
                message,
                start,
                end,
                str(before) if before else None,
                limit,
            )
        except ValueError:
            raise HTTPException(400, "invalid_observation_cursor") from None

    @app.get("/api/v1/traffic")
    def traffic_overview(
        request: Request,
        node_id: Annotated[str, Query(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")],
    ):
        require(request)
        archive = app.state.edge_archive
        if archive is None:
            raise HTTPException(404, "edge_history_disabled")
        return traffic(archive.db, edge_records, node_id, datetime.now(UTC))

    @app.get("/api/v1/traffic/risk-lab")
    def traffic_lab(request: Request):
        from ofn_edge.traffic_risk import REFERENCE, SCENARIOS, evaluate

        require(request)
        return {name: evaluate(REFERENCE, target, 0) for name, target in SCENARIOS.items()}

    @app.get("/api/v1/sitl-stations")
    def station_receptions(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 40,
        observed_through: AwareDatetime | None = None,
    ):
        require(request)
        return app.state.station_archive.summary(limit, observed_through=observed_through)

    @app.get("/api/v1/sitl-topology")
    def station_topology(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=100)] = 40,
        before: Annotated[int | None, Query(ge=1)] = None,
    ):
        require(request)
        archive = app.state.station_archive
        return archive.membership.summary(
            connected=archive.ready.is_set(), now=datetime.now(UTC), limit=limit, before=before
        )

    @app.get("/api/v1/sitl-topology/history/{event_id}")
    def station_topology_replay(request: Request, event_id: int):
        require(request)
        view = app.state.station_archive.membership.replay(event_id)
        if view is None:
            raise HTTPException(404, "topology_event_not_found")
        return view

    @app.put("/api/v1/sitl-topology/access/{station_id}", status_code=204)
    def station_access(request: Request, station_id: StationId, allowed: bool):
        token_file = os.getenv("OFN_STATION_ADMIN_FILE")
        archive = app.state.station_archive
        if not token_file or not archive.transport:
            raise HTTPException(503, "station_administration_disabled")
        expected = "Bearer " + Path(token_file).read_text().strip()
        provided = request.headers.get("authorization", "").encode()
        if not hmac.compare_digest(provided, expected.encode()):
            logging.getLogger(__name__).warning("Denied station access mutation")
            raise HTTPException(401, "station_admin_required")
        if not station_id.startswith("station-lab-") or station_id in STATIONS:
            raise HTTPException(400, "dynamic_simulation_identity_required")
        archive.membership.set_access(station_id, allowed, datetime.now(UTC))
        return Response(status_code=204)

    @app.get("/api/v1/protocol-lab/reports")
    def protocol_reports(request: Request):
        require(request)
        directory = Path("docs/benchmarks/phase-05")
        reports = {}
        for filename in ("loopback", "media-competition", "historical", "formats"):
            file = directory / f"{filename}.json"
            if file.is_file():
                reports[filename] = json.loads(file.read_text())
        return {"reports": reports}

    def lab_call(action: str, body: dict | None = None):
        base = os.getenv("OFN_LAB_URL")
        if not base:
            raise HTTPException(503, "simulation_controller_unavailable")
        payload = None if body is None else json.dumps(body).encode()
        try:
            with build_opener(ProxyHandler({})).open(
                ServiceRequest(
                    f"{base}/{action}", data=payload, headers={"Content-Type": "application/json"}
                ),
                timeout=4,
            ) as result:
                return json.load(result)
        except HTTPError as exc:
            raise HTTPException(exc.code, "invalid_scenario_or_transition") from exc
        except (URLError, TimeoutError) as exc:
            raise HTTPException(503, "simulation_controller_unavailable") from exc

    app.include_router(review_routes(require, review_operator, lab_call))

    @app.post("/api/v1/lab/controller-input")
    def controller_input(sample: ControllerStep, request: Request):
        require(request)
        review_operator(request)
        grant = grant_for(request.cookies.get(OP_COOKIE))
        if grant is None or sample.device_id not in grant.devices:
            raise HTTPException(403, "insufficient_grant")
        if not sample.valid_at(datetime.now(UTC)):
            raise HTTPException(422, "stale_controller_input")
        return lab_call(
            "controller-input",
            sample.model_dump(mode="json", exclude_none=True) | {"actor": grant.actor},
        )

    @app.get("/api/v1/lab")
    def lab_state(request: Request):
        require(request)
        return lab_call("state")

    @app.post("/api/v1/lab/{action}")
    def lab_action(
        request: Request,
        action: Literal["start", "pause", "end", "reset", "advance", "load", "duplicate"],
        body: dict,
    ):
        require(request)
        origin = request.headers.get("origin")
        if (origin and urlsplit(origin).netloc != request.headers.get("host")) or not grant_for(
            request.cookies.get(OP_COOKIE)
        ):
            raise HTTPException(403, "insufficient_grant")
        return lab_call(action, body)

    @app.get("/api/v1/lab/fixtures")
    def lab_fixtures(request: Request):
        require(request)
        return lab_call("fixtures")

    @app.get("/api/v1/lab/experiments")
    def experiment_list(request: Request):
        require(request)
        return lab_call("experiments")

    @app.get("/api/v1/lab/experiments/{identifier}")
    def experiment_detail(request: Request, identifier: UUID):
        require(request)
        return lab_call(f"experiments/{identifier}")

    @app.get("/api/v1/lab/experiments/{identifier}/csv")
    def experiment_csv(request: Request, identifier: UUID):
        require(request)
        result = lab_call(f"experiments/{identifier}/csv")
        return Response(
            result["csv"],
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{identifier}.csv"'},
        )

    @app.post("/api/v1/terrain/compare")
    def terrain_compare(body: Candidates, request: Request):
        require(request)
        terrain = SyntheticTerrain()
        return {
            "candidates": [compare(terrain, x, DEMO_AREAS) for x in body.candidates],
            "scope": "SIMULATION",
        }

    @app.get("/api/v1/video/sources")
    def video_sources(request: Request):
        require(request)
        return {"sources": [VIDEO_SOURCE]}

    @app.get("/api/v1/video/landmarks")
    def video_marks(request: Request, device_id: str | None = None):
        require(request)
        return video_mark_history(app.state.store, device_id)

    @app.post("/api/v1/video/landmarks")
    def video_mark(mark: VideoMark, request: Request):
        require(request)
        origin = request.headers.get("origin")
        grant = grant_for(request.cookies.get(OP_COOKIE))
        if (
            not grant
            or mark.device_id not in grant.devices
            or (origin and urlsplit(origin).netloc != request.headers.get("host"))
        ):
            raise HTTPException(403, "insufficient_grant")
        return add_video_mark(app.state.store, mark, grant.actor)

    @app.get("/api/v1/terrain/{route}")
    def terrain(route: str, request: Request):
        require(request)
        if route not in DEMO_ROUTES:
            raise HTTPException(404, "unknown_synthetic_route")
        provider = SyntheticTerrain()
        candidate = Candidate(
            name=route,
            horizontal_crs=provider.metadata.horizontal_crs,
            vertical_datum=provider.metadata.vertical_datum,
            position_quality="known_simulated",
            route=DEMO_ROUTES[route],
        )
        return compare(provider, candidate, DEMO_AREAS)

    @app.get("/api/v1/video/alignment")
    def alignment(request: Request, frame_at: AwareDatetime, telemetry_at: AwareDatetime):
        require(request)
        return correlate(frame_at, telemetry_at, datetime.now(UTC))

    @app.get("/api/v1/observations")
    def observations(request: Request, device_id: str | None = None):
        require(request)
        return observation_history(app.state.store, device_id)

    @app.post("/api/v1/observations")
    def add_observation(body: ManualObservation, request: Request):
        require(request)
        grant = grant_for(request.cookies.get(OP_COOKIE))
        origin = request.headers.get("origin")
        if (
            not grant
            or body.device_id not in grant.devices
            or (origin and urlsplit(origin).netloc != request.headers.get("host"))
        ):
            raise HTTPException(403, "insufficient_grant")
        station = next(
            (item for item in app.state.store.snapshot() if item["device_id"] == body.station_id),
            None,
        )
        if not station or not station["position_valid"] or not station["position"]:
            raise HTTPException(409, "station_position_unavailable")
        now = datetime.now(UTC)
        received = datetime.fromisoformat(station["received_at"])
        if (now - received.replace(tzinfo=received.tzinfo or UTC)).total_seconds() > 5:
            raise HTTPException(409, "station_position_stale")
        observation = StationObservation.model_validate(
            {
                "observation_id": uuid4(),
                "station_id": body.station_id,
                "observed_device_id": body.device_id,
                "observed_at": now,
                "station_position": station["position"],
                "position_uncertainty_m": station["position"]["accuracy_m"],
                "source": "manual",
                "observation_type": "manual_note",
                "observer_position_quality": "reported",
                "quality": "reported",
                "station_session_id": station["session_id"],
                "note": body.note,
                "observer": grant.actor,
            }
        )
        app.state.store.save_observation(observation)
        return observation

    @app.get("/api/v1/navigation/events")
    def navigation_events(request: Request, device_id: str | None = None):
        require(request)
        return risk_history(app.state.store, device_id)

    @app.get("/api/v1/network/{device_id}")
    def node_network(request: Request, device_id: str):
        require(request)
        return network_view(app.state.store, device_id, datetime.now(UTC))

    @app.get("/api/v1/events")
    def events(request: Request, device_id: str | None = None):
        require(request)
        return app.state.store.history(device_id)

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
