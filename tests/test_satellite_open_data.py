"""Local products retain radiometry, masks and cache behavior without paid APIs."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import numpy as np
import pytest
import rasterio
from PIL import Image

from app.core.config import settings
from app.services import satellite
from app.services import satellite_open_data as open_data
from app.services.spectral_palettes import INDEX_CLASSES

# Synthetic public test area, unrelated to any user's parcel.
GEOMETRY = {
    "type": "Polygon",
    "coordinates": [[[2.29, 48.85], [2.30, 48.85], [2.30, 48.86], [2.29, 48.86], [2.29, 48.85]]],
}
FEATURE = {
    "id": "fixture-scene",
    "collection": "sentinel-2-c1-l2a",
    "properties": {"datetime": "2026-11-25T10:00:00Z"},
    "assets": {},
}


@pytest.fixture
def local_setup(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "storage_path", tmp_path)
    monkeypatch.setattr(settings, "satellite_open_data_max_side", 64)
    return satellite.satellite_runtime_config(None)


def test_index_formulas_and_zero_denominators():
    b = {
        name: np.full((2, 2), value, dtype=np.float32)
        for name, value in {
            "B02": 0.1,
            "B03": 0.2,
            "B04": 0.2,
            "B05": 0.1,
            "B07": 0.3,
            "B08": 0.6,
            "B8A": 0.5,
            "B11": 0.3,
            "B12": 0.2,
        }.items()
    }
    valid = np.ones((2, 2), dtype=bool)
    valid[1, 1] = False
    b["B08"][0, 1] = 0
    b["B04"][0, 1] = 0
    indices = open_data.calculate_indices(b, valid)
    assert set(indices) == set(INDEX_CLASSES)
    assert indices["ndvi"][0, 0] == pytest.approx(0.5)
    assert indices["ndmi"][0, 0] == pytest.approx(1 / 3)
    assert indices["ndwi"][0, 0] == pytest.approx(-0.5)
    assert indices["ndre"][0, 0] == pytest.approx(2 / 3)
    assert indices["recl"][0, 0] == pytest.approx(2)
    assert indices["msi"][0, 0] == pytest.approx(0.5)
    assert np.isnan(indices["ndvi"][0, 1])
    assert all(np.isnan(values[1, 1]) for values in indices.values())


def test_palette_boundaries_and_transparency():
    values = np.array([[0.30, 0.31, 0.60, 0.61, np.nan]])
    rgba = open_data.index_rgba("ndvi", values)
    assert rgba[0, 0, :3].tolist() == [255, 34, 0]
    assert rgba[0, 1, :3].tolist() == [255, 153, 0]
    assert rgba[0, 2, :3].tolist() == [122, 171, 0]
    assert rgba[0, 3, :3].tolist() == [0, 97, 0]
    assert rgba[0, 4, 3] == 0


@pytest.mark.parametrize(
    "href",
    [
        "http://localhost/private.tif",
        "https://127.0.0.1/data.tif",
        "file:///etc/passwd",
        "https://example.org/scene.tif",
        "https://sentinel-cogs.s3.amazonaws.com/file.jp2",
    ],
)
def test_catalog_cannot_send_gdal_to_arbitrary_hosts(href):
    with pytest.raises(ValueError):
        open_data.asset_url({"href": href})


def test_products_download_bands_once_and_reuse_all_files(local_setup, monkeypatch):
    calls = []

    def band(_asset, _transform, width, height, *, categorical=False):
        calls.append(categorical)
        values = np.full((height, width), 4 if categorical else 0.4, dtype=np.float32)
        if categorical:
            values[: height // 4] = 9  # clouds
        return values

    monkeypatch.setattr(open_data, "read_band", band)
    first = open_data._products(FEATURE, GEOMETRY, local_setup)
    second = open_data._products(FEATURE, GEOMETRY, local_setup)
    assert first == second
    assert len(calls) == 10  # SCL and nine spectral bands, once each.
    assert len(first["local_index_image_paths"]) == 10
    assert first["quality"]["valid_coverage_percentage"] < 100
    assert first["indices"]["ndvi"] == 0
    assert Image.open(first["local_image_path"]).format == "JPEG"
    for path in first["local_index_image_paths"].values():
        assert Image.open(path).mode == "RGBA"
    with rasterio.open(first["ndvi_raster_path"]) as raster:
        assert raster.crs.to_epsg() == 4326
        assert np.isnan(raster.read(1)).any()


def test_cloudy_scene_reads_only_scl_and_caches_rejection(local_setup, monkeypatch):
    def reader(_asset, _transform, width, height, **_kwargs):
        return np.full((height, width), 9)

    calls = []

    def band(*args, **kwargs):
        calls.append(1)
        return reader(*args, **kwargs)

    monkeypatch.setattr(open_data, "read_band", band)
    result = open_data._products(FEATURE, GEOMETRY, local_setup)
    assert result["quality_only"] and result["quality"]["valid_pixels"] == 0
    assert open_data._products(FEATURE, GEOMETRY, local_setup) == result
    assert len(calls) == 1


async def test_dispatch_uses_open_data_without_oauth(monkeypatch):
    plot = SimpleNamespace(id=uuid4(), active=True, deleted_at=None)
    db = SimpleNamespace(get=AsyncMock(return_value=plot))
    monkeypatch.setattr(settings, "satellite_processing_backend", "OPEN_DATA")
    monkeypatch.setattr(satellite, "_integration", AsyncMock(return_value=None))
    monkeypatch.setattr(satellite, "_acquire_station_refresh_lock", AsyncMock())
    oauth = AsyncMock(side_effect=AssertionError("Must not consume Sentinel Hub credits"))
    monkeypatch.setattr(satellite, "_access_token", oauth)
    worker = AsyncMock(return_value={"status": "PROCESSED", "processing_units_used": 0})
    monkeypatch.setattr(open_data, "sync_open_data", worker)
    result = await satellite.sync_satellite_for_station(db, None, plot_id=plot.id)
    assert result["status"] == "PROCESSED"
    worker.assert_awaited_once()
    oauth.assert_not_awaited()


async def test_catalog_outage_cooldown_survives_repeat_requests(local_setup, monkeypatch):
    monkeypatch.setattr(satellite, "_latest_complete_observation", AsyncMock(return_value=None))
    search = AsyncMock(side_effect=httpx.ConnectError("upstream unavailable"))
    monkeypatch.setattr(open_data, "search_scenes", search)
    plot = SimpleNamespace(id=uuid4(), geojson=GEOMETRY)
    db = SimpleNamespace()
    first = await open_data.sync_open_data(db, plot)
    second = await open_data.sync_open_data(db, plot, force=True)
    assert first["status"] == second["status"] == "UNAVAILABLE"
    assert search.await_count == 1
    assert "retry_at" in second


async def test_stored_scene_survives_catalog_outage(local_setup, monkeypatch):
    row = SimpleNamespace(raw_payload={"processing_geometry": GEOMETRY})
    monkeypatch.setattr(satellite, "_latest_complete_observation", AsyncMock(return_value=row))
    monkeypatch.setattr(satellite, "satellite_catalog_cache_is_stale", lambda *_: True)
    monkeypatch.setattr(
        satellite,
        "_cached_observation_result",
        lambda *_args, **kwargs: {
            "status": "PROCESSED",
            "observation_id": "stored",
            "data_warning": kwargs.get("warning"),
        },
    )
    monkeypatch.setattr(open_data, "search_scenes", AsyncMock(side_effect=httpx.ConnectError("down")))
    result = await open_data.sync_open_data(
        SimpleNamespace(commit=AsyncMock()), SimpleNamespace(id=uuid4(), geojson=GEOMETRY)
    )
    assert result["observation_id"] == "stored"
    assert row.raw_payload["fallback_used"] is True


async def test_historical_scene_reused_without_catalog(local_setup, monkeypatch):
    row = SimpleNamespace(
        raw_payload={
            "processing_geometry": GEOMETRY,
            "processing_backend": "OPEN_DATA",
            "coverage_policy_version": open_data.COVERAGE_POLICY_VERSION,
        },
        captured_at=datetime(2026, 11, 20, tzinfo=UTC),
    )
    lookup = AsyncMock(return_value=row)
    monkeypatch.setattr(satellite, "_latest_complete_observation", lookup)
    monkeypatch.setattr(
        satellite, "_cached_observation_result", lambda *_args, **_kwargs: {"status": "PROCESSED"}
    )
    search = AsyncMock(side_effect=AssertionError("History already stored"))
    monkeypatch.setattr(open_data, "search_scenes", search)
    before = datetime(2026, 11, 25, 10, tzinfo=UTC)
    result = await open_data.sync_open_data(
        SimpleNamespace(), SimpleNamespace(id=uuid4(), geojson=GEOMETRY), before=before
    )
    assert result["status"] == "PROCESSED"
    assert lookup.await_args.kwargs["before"] == datetime(2026, 11, 25, tzinfo=UTC)
    search.assert_not_awaited()


def test_raster_window_uses_declared_scale_offset_and_nodata(local_setup, monkeypatch, tmp_path):
    transform, width, height, grid = open_data.grid_for_geometry(GEOMETRY)
    path = tmp_path / "synthetic-band.tif"
    pixels = np.full((height, width), 4000, dtype=np.uint16)
    pixels[0, 0] = 0
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype="uint16",
        crs="EPSG:4326",
        transform=transform,
        nodata=0,
    ) as dst:
        dst.write(pixels, 1)
    monkeypatch.setattr(open_data, "asset_url", lambda _: str(path))
    values = open_data.read_band(
        {"raster:bands": [{"scale": 0.0001, "offset": -0.1}]}, transform, width, height
    )
    assert values[1, 1] == pytest.approx(0.3)
    assert np.isnan(values[0, 0])
    assert max(width, height) <= settings.satellite_open_data_max_side
    assert grid["output_resolution_m"] >= 10


async def test_legacy_station_catalog_uses_same_open_scene_ids(local_setup, monkeypatch):
    monkeypatch.setattr(settings, "satellite_processing_backend", "OPEN_DATA")
    monkeypatch.setattr(satellite, "_integration", AsyncMock(return_value=None))
    monkeypatch.setattr(satellite, "station_geometry", lambda _: GEOMETRY)
    search = AsyncMock(return_value=[FEATURE])
    monkeypatch.setattr(open_data, "search_scenes", search)
    result = await satellite.catalog_scenes_for_station(SimpleNamespace(), SimpleNamespace(id=uuid4()))
    assert result["features"][0]["id"] == FEATURE["id"]
    assert result["catalog_mode"] == "OPEN_DATA"
    search.assert_awaited_once()


async def test_outage_cache_retries_after_cooldown_instead_of_waiting_a_day(local_setup, monkeypatch):
    from datetime import timedelta

    row = SimpleNamespace(
        raw_payload={
            "processing_geometry": GEOMETRY,
            "refresh_retry_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
        }
    )
    monkeypatch.setattr(satellite, "_latest_complete_observation", AsyncMock(return_value=row))
    monkeypatch.setattr(satellite, "satellite_catalog_cache_is_stale", lambda *_: False)
    monkeypatch.setattr(
        satellite, "_cached_observation_result", lambda *_args, **_kwargs: {"status": "PROCESSED"}
    )
    search = AsyncMock(side_effect=httpx.ConnectError("down"))
    monkeypatch.setattr(open_data, "search_scenes", search)
    await open_data.sync_open_data(
        SimpleNamespace(commit=AsyncMock()), SimpleNamespace(id=uuid4(), geojson=GEOMETRY)
    )
    search.assert_awaited_once()


async def test_switch_to_open_data_does_not_reuse_legacy_quota_failure(local_setup, monkeypatch):
    from app.services.satellite_errors import satellite_job_failure

    row = SimpleNamespace(
        raw_payload={
            "processing_geometry": GEOMETRY,
            "processing_backend": "SENTINEL_HUB",
            "processing_error": "ACCESS_INSUFFICIENT_PROCESSING_UNITS",
            "candidate_checks": [{"status": "FAILED", "error_code": "ACCESS_INSUFFICIENT_PROCESSING_UNITS"}],
            "data_warning": "Copernicus no tiene unidades de procesamiento",
        }
    )
    monkeypatch.setattr(satellite, "_latest_complete_observation", AsyncMock(return_value=row))
    monkeypatch.setattr(satellite, "satellite_catalog_cache_is_stale", lambda *_: False)
    monkeypatch.setattr(
        satellite,
        "_cached_observation_result",
        lambda observation, *_args, **_kwargs: {
            "status": "PROCESSED",
            "processing_backend": observation.raw_payload["processing_backend"],
            "processing_error": observation.raw_payload["processing_error"],
            "candidate_checks": observation.raw_payload["candidate_checks"],
        },
    )
    search = AsyncMock(return_value=[])
    monkeypatch.setattr(open_data, "search_scenes", search)
    plot = SimpleNamespace(id=uuid4(), geojson=GEOMETRY)
    db = SimpleNamespace(commit=AsyncMock())
    result = await open_data.sync_open_data(db, plot)
    search.assert_awaited_once()  # A recent legacy check cannot skip the new provider.
    assert result["processing_backend"] == "OPEN_DATA"
    assert result["image_processing_backend"] == "SENTINEL_HUB"
    assert result["processing_error"] is None
    assert "unidades de procesamiento" not in result["data_warning"]
    job = SimpleNamespace(status="COMPLETED", result={"sentinel_2": result}, error_message=None)
    assert satellite_job_failure(job) is None
    again = await open_data.sync_open_data(db, plot)
    assert search.await_count == 1  # Preserve the public-provider cooldown.
    assert again["processing_error"] is None


async def test_legacy_historical_scene_does_not_skip_open_catalog(local_setup, monkeypatch):
    row = SimpleNamespace(
        raw_payload={"processing_geometry": GEOMETRY, "processing_backend": "SENTINEL_HUB"},
        captured_at=datetime.now(UTC),
    )
    monkeypatch.setattr(satellite, "_latest_complete_observation", AsyncMock(return_value=row))
    search = AsyncMock(return_value=[])
    monkeypatch.setattr(open_data, "search_scenes", search)
    result = await open_data.sync_open_data(
        SimpleNamespace(), SimpleNamespace(id=uuid4(), geojson=GEOMETRY), before=datetime.now(UTC)
    )
    search.assert_awaited_once()
    assert result["status"] == "NO_SCENE"


def test_screen_prefers_complete_scene_and_reuses_mask_for_bands(local_setup, monkeypatch):
    from copy import deepcopy

    scenes = []
    for number, day in enumerate((25, 20, 15)):
        feature = deepcopy(FEATURE)
        feature["id"] = f"coverage-{number}"
        feature["properties"]["datetime"] = f"2026-11-{day}T10:00:00Z"
        feature["assets"] = {"scl": {"coverage": number}}
        scenes.append(feature)
    calls = []

    def reader(asset, transform, width, height, *, categorical=False):
        calls.append(("scl" if categorical else "band", asset.get("coverage")))
        pixels = np.full((height, width), 4 if categorical else 0.4, dtype=np.float32)
        if categorical and asset.get("coverage") == 0:
            pixels[: height // 2] = 9
        return pixels

    monkeypatch.setattr(open_data, "read_band", reader)
    ranked = open_data._coverage_candidates(scenes, GEOMETRY, local_setup)
    assert ranked[0][0]["id"] == "coverage-1"
    assert ranked[0][1]["complete_coverage"] is True
    assert len(calls) == 2  # Stop screening at the first complete capture.
    product = open_data._products(ranked[0][0], GEOMETRY, local_setup)
    assert product["quality"]["valid_coverage_percentage"] == 100
    assert len(calls) == 11  # Two SCL windows + nine bands; no second SCL download.
    for path in product["local_index_image_paths"].values():
        assert np.array(Image.open(path))[:, :, 3].max() == 255
    open_data._coverage_candidates(scenes, GEOMETRY, local_setup)
    open_data._products(ranked[0][0], GEOMETRY, local_setup)
    assert len(calls) == 11


def test_screen_reports_best_partial_without_inventing_full_coverage(local_setup, monkeypatch):
    from copy import deepcopy

    features = [deepcopy(FEATURE) for _ in range(2)]
    for i, feature in enumerate(features):
        feature["id"] = str(i)

    def mask(feature, geometry):
        count = 40 if feature["id"] == "0" else 75
        return (
            None,
            {
                "total_pixels": 100,
                "valid_pixels": count,
                "valid_coverage_percentage": count,
                "complete_coverage": False,
            },
            {},
        )

    monkeypatch.setattr(open_data, "_cloud_mask", mask)
    ranked = open_data._coverage_candidates(features, GEOMETRY, local_setup)
    assert ranked[0][0]["id"] == "1"
    assert ranked[0][1]["valid_coverage_percentage"] == 75
    assert ranked[0][1]["complete_coverage"] is False


def test_screen_is_bounded_and_does_not_round_missing_pixels_to_complete(local_setup, monkeypatch):
    from copy import deepcopy

    features = [deepcopy(FEATURE) for _ in range(4)]
    for i, feature in enumerate(features):
        feature["id"] = str(i)
    seen = []

    def mask(feature, geometry):
        seen.append(feature["id"])
        return (
            None,
            {"total_pixels": 1_000_000, "valid_pixels": 999_999, "valid_coverage_percentage": 99.9999},
            {},
        )

    monkeypatch.setattr(open_data, "_cloud_mask", mask)
    runtime = {**local_setup, "scene_quality_candidates": 2}
    ranked = open_data._coverage_candidates(features, GEOMETRY, runtime)
    assert len(seen) == 2
    assert all(quality["valid_coverage_percentage"] < 100 for _, quality in ranked)
