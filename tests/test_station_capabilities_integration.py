"""Real HTTP source + disposable DB: capabilities never guess hardware or leak keys."""

import json
import os
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import pytest
from sqlalchemy import select
from test_plot_integration import setup as setup

from app.core.config import settings
from app.db.models import BackgroundJob, Role
from app.services.station_capabilities import PROFILE_KEY, audit_station_capabilities

pytestmark = pytest.mark.skipif(not os.environ.get("FECOCLIMA_TEST_DB_URL"), reason="Requires disposable DB")


@pytest.fixture
def provider(monkeypatch):
    state = {"status": 200, "calls": 0, "headers": []}
    payload = [
        {
            "fechaMuestreo": (datetime.now(UTC) - timedelta(minutes=2)).isoformat(),
            "temp": 25,
            "humid": 60,
            "rain": 0,
            "temperaturaSuelo": None,
            "humedadSuelo": None,
            "sensorHoja": None,
        }
    ]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["calls"] += 1
            state["headers"].append(self.headers.get("clima-key"))
            body = json.dumps(payload if state["status"] == 200 else {"error": "unavailable"}).encode()
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(settings, "fecoclima_api_key", "fixture-only-secret")
    monkeypatch.setattr(settings, "fecoclima_retry_count", 1)
    try:
        yield state, f"http://127.0.0.1:{server.server_port}/{{guid}}/{{year}}/{{month_from}}/{{month_to}}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.asyncio
async def test_admin_inventory_permissions_csrf_validation_and_server_owned_evidence(setup):  # noqa: F811
    from app.api.endpoints.stations import router

    db, user, _, station, client = setup
    client._transport.app.include_router(router)
    path = f"/stations/{station.id}/capabilities"
    assert (await client.get(path)).status_code == 403
    role = await db.get(Role, user.role_id)
    role.code = "administrador"
    await db.commit()
    payload = {
        "manufacturer": "Fixture brand",
        "model": "Fixture model",
        "sensors": {"soil_temperature_c": "not_installed"},
    }
    assert (await client.put(path, json=payload, headers={"X-CSRF-Token": "bad"})).status_code == 403
    assert (await client.put(path, json={"sensors": {"rain_mm": "guess"}})).status_code == 422
    assert (
        await client.put(
            path, json={"field_mapping": {"soil_moisture_pct": {"source_field": "soil", "source_unit": "cb"}}}
        )
    ).status_code == 422
    response = await client.put(path, json=payload)
    assert response.status_code == 200, response.text
    result = await client.get(path)
    assert result.status_code == 200
    assert result.json()["profile"]["fields"]["soil_temperature_c"]["state"] == "NOT_INSTALLED"
    assert result.json()["inventory"]["manufacturer"] == "Fixture brand"
    station.integration_config = {**station.integration_config, PROFILE_KEY: {"revision": "server-evidence"}}
    await db.commit()
    response = await client.put(
        f"/stations/{station.id}",
        json={
            "name": station.name,
            "integration_config": {PROFILE_KEY: {"revision": "fabricated-client-copy"}},
        },
    )
    assert response.status_code == 200, response.text
    await db.refresh(station)
    assert station.integration_config[PROFILE_KEY]["revision"] == "server-evidence"
    assert station.integration_config["sensor_inventory"]["manufacturer"] == "Fixture brand"


@pytest.mark.asyncio
async def test_real_http_audit_preserves_previous_evidence_on_provider_failure(setup, provider):  # noqa: F811
    db, _, _, station, _ = setup
    state, endpoint = provider
    station.source_type = "FECOCLIMA_API"
    station.external_guid = str(uuid4())
    station.endpoint_url = endpoint
    await db.commit()
    result = await audit_station_capabilities(db, station.id)
    assert result["status"] == "COMPLETED"
    profile = result["profile"]
    assert profile["fields"]["temperature_c"]["state"] == "AVAILABLE"
    assert profile["fields"]["soil_temperature_c"]["state"] == "NOT_REPORTED"
    assert profile["fields"]["rain_mm"]["minimum"] == 0
    assert state["calls"] == 1 and state["headers"] == ["fixture-only-secret"]
    assert "fixture-only-secret" not in json.dumps(profile)
    fields = json.loads(json.dumps(profile["fields"]))
    state["status"] = 503
    failure = await audit_station_capabilities(db, station.id)
    assert failure["status"] == "FAILED"
    assert failure["profile"]["fields"] == fields
    assert failure["profile"]["checked_at"] == profile["checked_at"]
    assert failure["profile"]["last_check_status"] == "FAILED"
    assert state["calls"] == 2
    await db.refresh(station)
    assert station.integration_config[PROFILE_KEY]["fields"] == fields


@pytest.mark.asyncio
async def test_bulk_audit_deduplicates_pending_work_and_reuses_recent_checks(setup):  # noqa: F811
    from app.api.endpoints.stations import router

    db, user, _, station, client = setup
    client._transport.app.include_router(router)
    role = await db.get(Role, user.role_id)
    role.code = "administrador"
    await db.commit()
    first = await client.post("/stations/capabilities/audit")
    assert first.status_code == 200, first.text
    count = len(
        (
            await db.scalars(
                select(BackgroundJob).where(BackgroundJob.job_type == "STATION_CAPABILITIES_AUDIT")
            )
        ).all()
    )
    second = await client.post("/stations/capabilities/audit")
    assert second.status_code == 200, second.text
    assert (
        len(
            (
                await db.scalars(
                    select(BackgroundJob).where(BackgroundJob.job_type == "STATION_CAPABILITIES_AUDIT")
                )
            ).all()
        )
        == count
    )
    station.integration_config = {
        **(station.integration_config or {}),
        PROFILE_KEY: {"last_attempt_at": datetime.now(UTC).isoformat()},
    }
    await db.commit()
    third = await client.post("/stations/capabilities/audit")
    assert (
        next(row for row in third.json()["items"] if row["station_id"] == str(station.id))["status"]
        == "RECENT_AUDIT_REUSED"
    )
