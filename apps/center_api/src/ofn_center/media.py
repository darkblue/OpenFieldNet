"""WHEP signaling and metadata for the optional simulation media service."""

import base64
import hmac
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from urllib.request import Request as UpstreamRequest
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

PATH = "synthetic"
COOKIE = "ofn_viewer"
SIGNAL_LIMIT = 32768


class MediaMetadata(BaseModel):
    device_id: str = "sim-01"
    camera_id: str = "synthetic-camera"
    stream_id: str = PATH
    session_id: UUID | None = None
    source_type: Literal["synthetic", "recorded", "virtual_camera", "desktop_uvc"] = "synthetic"
    codec: str = "H264"
    resolution: tuple[int, int] | None = None
    frame_rate: float | None = None
    bitrate: int | None = None
    capture_timestamp: datetime | None = None
    status_observed_at: datetime | None = None
    receive_timestamp: datetime | None = None
    presentation_timestamp: datetime | None = None
    clock_quality: Literal["unknown", "synchronized"] = "unknown"
    stream_status: Literal["disabled", "unavailable", "ready"] = "unavailable"
    frame_age: float | None = None
    data_provenance: str = "ffmpeg.testsrc2"


class VideoSource(Protocol):
    def status(self) -> MediaMetadata: ...


class MediaSignaling(Protocol):
    def offer(self, payload: bytes) -> tuple[UUID, bytes]: ...
    def close(self, session: UUID) -> None: ...


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class MediaMTX:
    def __init__(self, host: str, credential: str, desktop: bool = False):
        self.path = "desktop" if desktop else PATH
        self.host = host
        token = base64.b64encode(f"viewer-gateway:{credential}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}"}

    def _request(self, path: str, port: int, method: str = "GET", data: bytes | None = None):
        headers = self.headers | ({"Content-Type": "application/sdp"} if data is not None else {})
        with build_opener(ProxyHandler({}), NoRedirect()).open(
            UpstreamRequest(f"http://{self.host}:{port}/{path}", data, headers, method=method),
            timeout=3,
        ) as response:
            body = response.read(SIGNAL_LIMIT + 1)
            if len(body) > SIGNAL_LIMIT:
                raise ValueError("Media response too large")
            return response.headers, body

    def status(self) -> MediaMetadata:
        _, body = self._request(f"v3/paths/get/{self.path}", 9997)
        info = json.loads(body)
        source = info.get("source") or {}
        session = UUID(source["id"]) if source.get("id") else None
        return self.metadata().model_copy(
            update={
                "session_id": session,
                "stream_status": "ready" if info["ready"] else "unavailable",
                "status_observed_at": datetime.now(UTC),
            }
        )

    def metadata(self):
        if self.path == "desktop":
            return MediaMetadata(
                device_id="bench",
                camera_id="USB · 桌面",
                stream_id=self.path,
                source_type="desktop_uvc",
                data_provenance="mediamtx.path_status/operator_declared_uvc",
            )
        return MediaMetadata(data_provenance="mediamtx.path_status/ffmpeg.testsrc2")

    def offer(self, payload: bytes) -> tuple[UUID, bytes]:
        headers, answer = self._request(f"{self.path}/whep", 8889, "POST", payload)
        location = urlsplit(headers["Location"])
        prefix = f"/{self.path}/whep/"
        if location.netloc or not location.path.startswith(prefix):
            raise ValueError("Unexpected media session resource")
        return UUID(location.path.removeprefix(prefix)), answer

    def close(self, session: UUID) -> None:
        self._request(f"{self.path}/whep/{session}", 8889, "DELETE")


def configured_source() -> MediaMTX | None:
    host = os.getenv("OFN_MEDIA_HOST")
    if not host:
        return None
    try:
        credential = Path(os.environ["OFN_MEDIA_READER"]).read_text().strip()
    except (OSError, KeyError):
        return None
    return MediaMTX(host, credential, os.getenv("OFN_MEDIA_DESKTOP") == "1") if credential else None


def routes(require: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/media")

    async def call(request: Request, fn: Callable, *args):
        try:
            with anyio.fail_after(4):
                return await anyio.to_thread.run_sync(
                    fn, *args, limiter=request.app.state.media_threads, abandon_on_cancel=True
                )
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError) as exc:
            raise HTTPException(503, "Media source unavailable") from exc

    def check_origin(request: Request) -> None:
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "origin_mismatch")

    def owner(request: Request, session: UUID) -> str:
        return hmac.digest(request.cookies[COOKIE].encode(), session.bytes, "sha256").hex()

    @router.get("/source")
    async def status(request: Request):
        require(request)
        source: VideoSource | None = request.app.state.media
        if source is None:
            return MediaMetadata(stream_status="disabled")
        try:
            return await call(request, source.status)
        except HTTPException:
            return source.metadata() if isinstance(source, MediaMTX) else MediaMetadata()

    @router.post("/whep", status_code=201)
    async def offer(request: Request):
        require(request)
        check_origin(request)
        source: MediaSignaling | None = request.app.state.media
        if source is None:
            raise HTTPException(503, "Media profile disabled")
        if request.headers.get("content-type") != "application/sdp":
            raise HTTPException(415, "Expected application/sdp")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > SIGNAL_LIMIT:
                raise HTTPException(413, "SDP too large")
        if not body.startswith(b"v=0"):
            raise HTTPException(400, "Invalid SDP offer")
        session, answer = await call(request, source.offer, bytes(body))
        return Response(
            answer,
            status_code=201,
            media_type="application/sdp",
            headers={"Location": f"/api/v1/media/whep/{session}/{owner(request, session)}"},
        )

    @router.delete("/whep/{session}/{token}", status_code=204)
    async def close(request: Request, session: UUID, token: str):
        require(request)
        check_origin(request)
        if not hmac.compare_digest(token, owner(request, session)):
            raise HTTPException(404)
        source: MediaSignaling | None = request.app.state.media
        if source is not None:
            await call(request, source.close, session)
        return Response(status_code=204)

    return router
