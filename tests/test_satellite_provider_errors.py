"""Provider rejection is an operational failure, not a cloudy parcel."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from app.api.endpoints import parcel_imagery, parcels
from app.services import plot_satellite, satellite
from app.services.satellite_errors import provider_failure_details, satellite_job_failure

POLYGON = {"type": "Polygon", "coordinates": [[
    [-55.2, -26.1], [-55.1, -26.1], [-55.1, -26.0], [-55.2, -26.1],
]]}
FEATURES = [
    {"id": "latest", "properties": {"datetime": "2026-11-25T14:00:00Z"}},
    {"id": "older", "properties": {"datetime": "2026-11-20T14:00:00Z"}},
]


def job(status="COMPLETED", optical=None):
    return SimpleNamespace(status=status, result={"sentinel_2": optical or {}})


class FakeDb:
    def __init__(self, plot=None):
        self.plot = plot

    async def get(self, *_args):
        return self.plot

    async def scalars(self, _query):
        return SimpleNamespace(all=lambda: [])

    async def commit(self):
        pass

    async def refresh(self, _row):
        pass


@pytest.mark.parametrize("status,code,expected", [
    (403, "ACCESS_INSUFFICIENT_PROCESSING_UNITS", "ACCESS_INSUFFICIENT_PROCESSING_UNITS"),
    (429, "RATE_LIMIT_EXCEEDED", "RATE_LIMIT_EXCEEDED"),
    (401, "UNAUTHORIZED", "COPERNICUS_ACCESS_DENIED"),
    (403, "FORBIDDEN", "COPERNICUS_ACCESS_DENIED"),
])
@pytest.mark.parametrize("has_cache", [False, True])
async def test_account_failure_stops_after_one_statistics_request(
    monkeypatch, status, code, expected, has_cache,
):
    monkeypatch.setattr(satellite.settings, "satellite_processing_backend", "SENTINEL_HUB")
    plot = SimpleNamespace(id=uuid4(), active=True, deleted_at=None, geojson=POLYGON)
    db = FakeDb(plot)
    monkeypatch.setattr(satellite, "_integration", AsyncMock(return_value=None))
    monkeypatch.setattr(satellite, "_oauth_credentials", lambda _: ("fixture", "fixture"))
    monkeypatch.setattr(satellite, "_access_token", AsyncMock(return_value="fixture"))
    monkeypatch.setattr(satellite, "_acquire_station_refresh_lock", AsyncMock())
    cached = SimpleNamespace(raw_payload={"processing_geometry": POLYGON}) if has_cache else None
    monkeypatch.setattr(satellite, "_latest_complete_observation", AsyncMock(return_value=cached))
    monkeypatch.setattr(satellite, "_cached_observation_result", lambda row, *_args, **_kwargs: {
        "status": "PROCESSED", "candidate_checks": row.raw_payload["candidate_checks"],
        "data_warning": row.raw_payload["data_warning"], "observation_id": "previous-scene",
    })
    monkeypatch.setattr(satellite, "_search_copernicus_catalog_for_geometry",
                        AsyncMock(return_value={"features": FEATURES}))
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(status, json={"error": {"code": code}})

    client = httpx.AsyncClient
    monkeypatch.setattr(satellite.httpx, "AsyncClient",
                        lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    result = await satellite.sync_satellite_for_station(db, None, plot_id=plot.id, force=True)

    assert result["status"] == ("PROCESSED" if has_cache else "UNAVAILABLE")
    assert result["error_code"] == expected
    assert len(result["candidate_checks"]) == len(calls) == 1
    assert calls[0].url.path == "/statistics/v1"
    assert "mínimo de píxeles" not in result["data_warning"]
    if has_cache:
        assert result["observation_id"] == "previous-scene"
        assert cached.raw_payload["data_source_mode"] == "LAST_VALID_CACHE"


def test_legacy_completed_job_reports_quota_failure_without_raw_details():
    legacy = job(optical={"status": "NO_VALID_SCENE", "candidate_checks": [{
        "status": "FAILED", "reason": 'HTTP 403 ACCESS_INSUFFICIENT_PROCESSING_UNITS private-request-details',
    }]})
    failure = satellite_job_failure(legacy)
    assert failure["error_code"] == "ACCESS_INSUFFICIENT_PROCESSING_UNITS"
    assert "cupo" in failure["message"]
    assert "private-request-details" not in str(failure)


def test_cloud_rejection_is_not_an_operational_failure():
    assert satellite_job_failure(job(optical={"status": "NO_VALID_SCENE", "candidate_checks": [
        {"accepted": False, "reason": "0 píxeles válidos", "status": "NO_VALID_PIXELS"},
    ]})) is None
    assert provider_failure_details("Statistical API HTTP 400: invalid geometry") is None


@pytest.mark.parametrize("with_history", [False, True])
async def test_preview_surfaces_legacy_quota_and_keeps_history(monkeypatch, with_history):
    legacy = job(optical={"status": "NO_VALID_SCENE", "candidate_checks": [
        {"status": "FAILED", "reason": "HTTP 403 ACCESS_INSUFFICIENT_PROCESSING_UNITS"},
    ]})
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[None, legacy]))
    history = [{"id": str(uuid4()), "image_available": True}] if with_history else []
    monkeypatch.setattr(parcel_imagery, "plot_optical_history", AsyncMock(return_value=history))
    monkeypatch.setattr(parcel_imagery, "create_token", lambda *_args: "fixture")
    plot = SimpleNamespace(id=uuid4(), geojson=POLYGON, area_ha=10)

    result = await parcel_imagery.snapshot(db, plot)

    assert result["status"] == "FAILED"
    assert result["error_code"] == "ACCESS_INSUFFICIENT_PROCESSING_UNITS"
    assert result["history_count"] == int(with_history)
    assert (result["satellite"] is not None) == with_history
    assert "cupo" in result["message"]


async def test_saved_parcel_reports_same_quota_failure(monkeypatch):
    quota = job(optical={"status": "UNAVAILABLE", "error_code": "ACCESS_INSUFFICIENT_PROCESSING_UNITS"})
    db = SimpleNamespace(scalar=AsyncMock(return_value=quota))
    plot = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(parcels, "_plot", AsyncMock(return_value=plot))
    monkeypatch.setattr(parcels, "plot_satellite_context", AsyncMock(return_value=(None, None, None)))
    monkeypatch.setattr(parcels, "plot_optical_history", AsyncMock(return_value=[]))

    result = await parcels.parcel_satellite_status(plot.id, db, None)

    assert result["status"] == "FAILED"
    assert result["error_code"] == "ACCESS_INSUFFICIENT_PROCESSING_UNITS"
    assert "cupo" in result["message"]


async def test_quota_does_not_start_historical_raster_or_radar_requests(monkeypatch):
    quota = {"status": "UNAVAILABLE", "error_code": "ACCESS_INSUFFICIENT_PROCESSING_UNITS",
             "data_warning": "Copernicus no tiene cupo."}
    sync = AsyncMock(return_value=quota)
    monkeypatch.setattr(plot_satellite, "sync_satellite_for_station", sync)
    monkeypatch.setattr(plot_satellite, "sync_plot_influences", AsyncMock(return_value=([], [])))
    raster = AsyncMock(side_effect=AssertionError("Must not request another raster"))
    catalog = AsyncMock(side_effect=AssertionError("Must not request radar"))
    monkeypatch.setattr(plot_satellite, "_raster", raster)
    monkeypatch.setattr(plot_satellite, "_search_copernicus_catalog_for_geometry", catalog)
    plot = SimpleNamespace(id=uuid4(), station_id=None, crop_id=None)

    result = await plot_satellite.sync_plot_satellite(FakeDb(), plot)

    assert result["sentinel_2"]["error_code"] == quota["error_code"]
    assert result["sentinel_2"]["history_count"] == 0
    assert result["sentinel_1"]["status"] == "UNAVAILABLE"
    assert sync.await_count == 1
    raster.assert_not_awaited()
    catalog.assert_not_awaited()


async def test_cached_scene_is_counted_before_stopping_history_on_quota(monkeypatch):
    cached = {"status": "PROCESSED", "error_code": "ACCESS_INSUFFICIENT_PROCESSING_UNITS",
              "observation_id": str(uuid4()), "captured_at": "2026-11-20T14:00:00Z",
              "ndvi": 0.6, "image_available": True, "data_warning": "Copernicus no tiene cupo."}
    sync = AsyncMock(return_value=cached)
    monkeypatch.setattr(plot_satellite, "sync_satellite_for_station", sync)
    plot = SimpleNamespace(id=uuid4(), station_id=None, crop_id=None)

    result = await plot_satellite.sync_plot_optical_history(FakeDb(), plot)

    assert result["history_count"] == 1
    assert result["history"][0]["observation_id"] == cached["observation_id"]
    assert sync.await_count == 1
