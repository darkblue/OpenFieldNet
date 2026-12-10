from uuid import uuid4

from fastapi.testclient import TestClient
from ofn_center import api, ingest
from ofn_center.media import MediaMetadata
from ofn_center.store import Store, metadata
from ofn_transport import MockTransport


def test_media_is_authenticated_size_limited_and_session_bound(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "media.db")
    metadata.create_all(Store(url).engine)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", "development-viewer-for-test")
    monkeypatch.setattr(ingest, "MqttTransport", lambda _: MockTransport())
    session = uuid4()
    closed = []

    class Source:
        def status(self):
            return MediaMetadata(session_id=session, stream_status="ready")

        def offer(self, body):
            assert body == b"v=0\r\n"
            return session, body

        def close(self, identifier):
            closed.append(identifier)

    monkeypatch.setattr(api, "configured_source", Source)
    with TestClient(api.create_app()) as viewer:
        assert viewer.get("/api/v1/media/source").status_code == 401
        login = {"token": "development-viewer-for-test"}
        viewer.post("/api/v1/session", json=login).raise_for_status()
        assert viewer.get("/api/v1/media/source").json()["capture_timestamp"] is None
        headers = {"Content-Type": "application/sdp"}
        path = "/api/v1/media/whep"
        assert (
            viewer.post(
                path, content=b"v=0", headers=headers | {"Origin": "https://wrong.invalid"}
            ).status_code
            == 403
        )
        assert viewer.post(path, content=b"v=0" * 12000, headers=headers).status_code == 413
        response = viewer.post(path, content=b"v=0\r\n", headers=headers)
        assert response.status_code == 201
        resource = response.headers["location"]
        old_cookie = viewer.cookies.get("ofn_viewer")
        viewer.post("/api/v1/session", json=login).raise_for_status()
        assert viewer.delete(resource).status_code == 404
        viewer.cookies.set("ofn_viewer", old_cookie, domain="testserver.local", path="/")
        assert viewer.delete(resource).status_code == 204
        assert closed == [session]
