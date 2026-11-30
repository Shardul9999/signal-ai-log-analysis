from fastapi.testclient import TestClient
from app.main import app
from app.demo import demo
from app.config import settings

HEADERS = {"X-API-Key": settings().api_key.get_secret_value()}


def test_auth_ingestion_redaction_grouping_and_replay():
    demo.logs.clear()
    demo.clusters.clear()
    demo.incidents.clear()
    with TestClient(app) as client:
        assert client.get("/api/logs").status_code == 401
        assert client.post("/logs/ingest", json={"events": []}, headers=HEADERS).status_code == 422
        payload = {"service": "payments", "severity": "ERROR", "message": "Timeout request 100 password=abc"}
        response = client.post("/logs/ingest", json={"events": [payload]}, headers=HEADERS)
        assert response.status_code == 202
        event_id = response.json()["ids"][0]
        client.post("/logs/ingest", json={"events": [{**payload, "id": event_id}]}, headers=HEADERS)
        client.post(
            "/logs/ingest",
            json={"events": [{**payload, "message": "Timeout request 200 password=xyz"}]},
            headers=HEADERS,
        )
        assert len(client.get("/api/logs", headers=HEADERS).json()) == 2
        clusters = client.get("/api/clusters", headers=HEADERS).json()
        assert len(clusters) == 1 and clusters[0]["count"] == 2
        assert "abc" not in str(client.get("/api/logs", headers=HEADERS).json())
        incidents = client.get("/api/incidents", headers=HEADERS).json()
        assert len(incidents) == 1 and incidents[0]["count"] == 2
        assert (
            client.patch(f"/api/incidents/{incidents[0]['id']}?status=resolved", headers=HEADERS).status_code
            == 200
        )


def test_maintenance_prevents_new_incident():
    with TestClient(app) as client:
        assert (
            client.post("/maintenance/maintenance-test", json={"minutes": 30}, headers=HEADERS).status_code
            == 200
        )
        client.post(
            "/logs/ingest",
            headers=HEADERS,
            json={"events": [{"service": "maintenance-test", "severity": "ERROR", "message": "failure"}]},
        )
        assert not any(
            row["service"] == "maintenance-test"
            for row in client.get("/api/incidents", headers=HEADERS).json()
        )


def test_websocket_requires_first_message_auth():
    with TestClient(app) as client, client.websocket_connect("/ws/dashboard") as ws:
        ws.send_json({"api_key": "wrong"})
        assert ws.receive()["type"] == "websocket.close"


def test_invalid_ws_origin_and_http_timestamp_are_rejected():
    with TestClient(app) as client:
        response = client.post(
            "/logs/ingest",
            headers=HEADERS,
            json={
                "events": [{"service": "payments", "message": "test", "timestamp": "2099-01-01T00:00:00Z"}]
            },
        )
        assert response.status_code == 422
        try:
            with client.websocket_connect("/ws/dashboard", headers={"origin": "https://evil.example"}):
                raise AssertionError("Cross-origin websocket accepted")
        except Exception as exc:
            from starlette.websockets import WebSocketDisconnect

            assert isinstance(exc, WebSocketDisconnect)


def test_oversized_body_rejected():
    with TestClient(app) as client:
        response = client.post("/logs/ingest", headers=HEADERS, content=b"x" * 3_000_001)
        assert response.status_code == 413
