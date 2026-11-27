"""Sentinel-2 COG windows and local products; no Sentinel Hub processing credits.

Public Earth Search indexes Copernicus imagery mirrored in public S3 buckets.
Only the parcel window is read. Geometry, dates, radiometry, masks and native
resolution are retained; no provider thumbnail supplies agricultural indices.
"""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import math
import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import numpy as np
import rasterio
import structlog
from PIL import Image
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from shapely.geometry import shape
from sqlalchemy import select

from app.core.config import settings
from app.db.models import SatelliteObservation
from app.services.spectral_palettes import INDEX_CLASSES, VISUAL_VERSION

logger = structlog.get_logger(__name__)
PROVIDER = "SENTINEL_2_L2A_OPEN_DATA"
PRODUCT_VERSION = "open-cog-v3-complete-coverage"
COVERAGE_POLICY_VERSION = "single-date-coverage-v1"
ASSETS = {
    "B02": "blue",
    "B03": "green",
    "B04": "red",
    "B05": "rededge1",
    "B07": "rededge3",
    "B08": "nir",
    "B8A": "nir08",
    "B11": "swir16",
    "B12": "swir22",
}
PUBLIC_BUCKETS = ("sentinel-cogs", "e84-earth-search-sentinel-data")


def asset_url(asset: dict) -> str:
    """The external catalog cannot redirect raster readers to private hosts."""
    href = str(asset.get("href") or "")
    parsed = urlsplit(href)
    host = (parsed.hostname or "").lower()
    allowed = {
        f"{bucket}.s3.{region}.amazonaws.com" for bucket in PUBLIC_BUCKETS for region in ("us-west-2",)
    } | {f"{bucket}.s3.amazonaws.com" for bucket in PUBLIC_BUCKETS}
    if (
        parsed.scheme != "https"
        or host not in allowed
        or parsed.port not in {None, 443}
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or not parsed.path.lower().endswith((".tif", ".tiff"))
    ):
        raise ValueError("La escena no contiene una banda COG del repositorio público permitido")
    return href


async def search_scenes(geometry: dict, start: date, end: date, runtime: dict) -> list[dict]:
    bounds = list(shape(geometry).bounds)
    payload = {
        "collections": [settings.satellite_open_data_collection],
        "bbox": bounds,
        "datetime": f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
        "limit": int(runtime["catalog_limit"]),
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
        "query": {"eo:cloud_cover": {"lte": runtime["provider_tile_cloud_ceiling_percentage"]}},
    }
    async with httpx.AsyncClient(timeout=settings.external_http_timeout_seconds) as client:
        for attempt in range(3):
            response = await client.post(settings.satellite_open_data_catalog_url, json=payload)
            if response.status_code not in {429, 502, 503, 504} or attempt == 2:
                response.raise_for_status()
                break
            await asyncio.sleep(min(10, 2 ** (attempt + 1)))
    features = response.json().get("features")
    if not isinstance(features, list):
        raise RuntimeError("El catálogo público no devolvió una lista de escenas válida")
    # Same-day neighboring tiles remain candidates: one may cover more of the AOI.
    return sorted(features, key=lambda item: item["properties"]["datetime"], reverse=True)


def grid_for_geometry(geometry: dict) -> tuple[Any, int, int, dict]:
    west, south, east, north = shape(geometry).bounds
    latitude = (south + north) / 2
    width_m = (east - west) * 111320 * max(0.01, math.cos(math.radians(latitude)))
    height_m = (north - south) * 111320
    resolution = max(
        10.0,
        width_m / settings.satellite_open_data_max_side,
        height_m / settings.satellite_open_data_max_side,
    )
    width, height = max(1, math.ceil(width_m / resolution)), max(1, math.ceil(height_m / resolution))
    transform = from_bounds(west, south, east, north, width, height)
    return (
        transform,
        width,
        height,
        {
            "width": width,
            "height": height,
            "output_resolution_m": round(resolution, 3),
            "target_resolution_m": 10,
            "native_resolution_m": [10, 20],
            "resampling": "NEAREST",
            "crs": "EPSG:4326",
            "note": "Recorte local de bandas Sentinel-2; sin detalle artificial a 5 m.",
        },
    )


def read_band(asset: dict, transform, width: int, height: int, *, categorical: bool = False) -> np.ndarray:
    href = asset_url(asset)
    # GDAL reads byte ranges for the requested window; it never needs credentials.
    with rasterio.Env(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        GDAL_HTTP_TIMEOUT="30",
        GDAL_HTTP_CONNECTTIMEOUT="10",
        GDAL_HTTP_MAX_RETRY="2",
        GDAL_HTTP_RETRY_DELAY="2",
        CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.tiff",
        GDAL_HTTP_UNSAFESSL="NO",
        GDAL_CACHEMAX=32,
    ):
        with (
            rasterio.open(href) as source,
            WarpedVRT(
                source,
                crs="EPSG:4326",
                transform=transform,
                width=width,
                height=height,
                resampling=Resampling.nearest,
                dtype="float32",
                nodata=float("nan"),
            ) as vrt,
        ):
            values = vrt.read(1, masked=True).filled(np.nan).astype(np.float32)
    if not categorical:
        metadata = (asset.get("raster:bands") or [{}])[0]
        if "scale" not in metadata or "offset" not in metadata:
            raise ValueError("La banda no declara escala y offset radiométricos; no se inventan índices")
        values = values * float(metadata["scale"]) + float(metadata["offset"])
    return values


def calculate_indices(bands: dict[str, np.ndarray], valid: np.ndarray) -> dict[str, np.ndarray]:
    def divide(a, b):
        out = np.full(valid.shape, np.nan, dtype=np.float32)
        return np.divide(a, b, out=out, where=valid & np.isfinite(a) & np.isfinite(b) & (np.abs(b) > 1e-6))

    def ratio(a, b):
        return divide(a - b, a + b)

    b = bands
    return {
        "ndvi": ratio(b["B08"], b["B04"]),
        "ndmi": ratio(b["B08"], b["B11"]),
        "ndwi": ratio(b["B03"], b["B08"]),
        "evi": 2.5 * divide(b["B08"] - b["B04"], b["B08"] + 6 * b["B04"] - 7.5 * b["B02"] + 1),
        "savi": 1.5 * divide(b["B08"] - b["B04"], b["B08"] + b["B04"] + 0.5),
        "ndre": ratio(b["B8A"], b["B05"]),
        "gndvi": ratio(b["B08"], b["B03"]),
        "nbr": ratio(b["B08"], b["B12"]),
        "msi": divide(b["B11"], b["B08"]),
        "recl": divide(b["B07"], b["B05"]) - 1,
    }


def index_rgba(name: str, values: np.ndarray) -> np.ndarray:
    config = INDEX_CLASSES[name]
    palette = np.array(
        [tuple(bytes.fromhex(color.removeprefix("#"))) for color in config["colors"]], dtype=np.uint8
    )
    classes = np.digitize(values, config["breaks"], right=True)
    rgba = np.zeros((*values.shape, 4), dtype=np.uint8)
    valid = np.isfinite(values)
    rgba[valid, :3] = palette[classes[valid]]
    rgba[valid, 3] = 255
    return rgba


def _statistics(values: np.ndarray, total: int) -> dict:
    pixels = values[np.isfinite(values)]
    if not pixels.size:
        return {}
    return {
        "mean": round(float(pixels.mean()), 4),
        "min": float(pixels.min()),
        "max": float(pixels.max()),
        "stdev": round(float(pixels.std()), 4),
        "sample_count": total,
        "no_data_count": total - int(pixels.size),
        "valid_pixel_count": int(pixels.size),
        "valid_coverage_percentage": round(100 * pixels.size / total, 2),
        "percentiles": {
            str(p): round(float(v), 4)
            for p, v in zip((10, 25, 50, 75, 90), np.percentile(pixels, (10, 25, 50, 75, 90)), strict=True)
        },
    }


def _cloud_mask(feature: dict, geometry: dict) -> tuple[np.ndarray, dict, dict]:
    """Screen only SCL, persisting the mask for reuse when reading spectral bands."""
    transform, width, height, grid = grid_for_geometry(geometry)
    inside = geometry_mask([geometry], out_shape=(height, width), transform=transform, invert=True)
    total = int(inside.sum())
    if not total:
        raise ValueError("La parcela no contiene centros de píxel a la resolución disponible")
    key = hashlib.sha256(
        json.dumps(
            {
                "scene": feature["id"],
                "collection": feature.get("collection"),
                "geometry": geometry,
                "grid": grid,
                "mask": "scl-v1",
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    folder = settings.storage_path / "satellite" / "open-data" / "masks"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{key}.npy"
    with (folder / f"{key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.is_file():
            valid = np.load(path, allow_pickle=False)
        else:
            scl = read_band(
                (feature.get("assets") or {}).get("scl") or {}, transform, width, height, categorical=True
            )
            valid = inside & np.isfinite(scl) & ~np.isin(scl, [0, 1, 3, 8, 9, 10, 11])
            temporary = folder / f"{key}-{uuid4().hex}.npy"
            np.save(temporary, valid, allow_pickle=False)
            os.replace(temporary, path)
    count = int(valid.sum())
    quality = {
        "status": "COMPLETED" if count else "NO_VALID_PIXELS",
        "total_pixels": total,
        "valid_pixels": count,
        "no_data_pixels": total - count,
        "interval_count": 1,
        "valid_coverage_percentage": 100 * count / total,
        "complete_coverage": count == total,
        "estimated_aoi_pixels": total,
        "statistics_resolution_m": grid["output_resolution_m"],
    }
    return valid, quality, grid


def _coverage_candidates(features: list[dict], geometry: dict, runtime: dict) -> list[tuple[dict, dict]]:
    """Bounded cloud screening; newest complete scene wins, otherwise best coverage."""
    from app.services.satellite import _quality_acceptance

    screened = []
    for feature in features[: int(runtime["scene_quality_candidates"])]:
        try:
            _, quality, _ = _cloud_mask(feature, geometry)
        except Exception:
            if screened:
                break  # Retain already verified candidates on a provider failure.
            raise
        screened.append((feature, quality))
        if _quality_acceptance(quality, runtime)[0] and quality["valid_coverage_percentage"] >= runtime.get(
            "target_valid_coverage_percentage", 100
        ):
            break
    target = runtime.get("target_valid_coverage_percentage", 100)
    return sorted(
        screened,
        key=lambda item: (
            item[1]["valid_coverage_percentage"] >= target,
            item[1]["valid_coverage_percentage"] if item[1]["valid_coverage_percentage"] < target else 100,
            item[0]["properties"]["datetime"],
        ),
        reverse=True,
    )


def _products(feature: dict, geometry: dict, runtime: dict) -> dict:
    from app.services.plot_satellite import pixel_inspection_point, spectral_review_candidates
    from app.services.satellite import _quality_acceptance

    key = hashlib.sha256(
        json.dumps(
            {
                "geometry": geometry,
                "scene": feature["id"],
                "collection": feature.get("collection"),
                "version": PRODUCT_VERSION,
                "visual": VISUAL_VERSION,
                "max_side": settings.satellite_open_data_max_side,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    folder = settings.storage_path / "satellite" / "open-data" / key
    folder.mkdir(parents=True, exist_ok=True)
    # Shared-volume lock also deduplicates identical geometry across browser sessions/workers.
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        manifest = folder / "manifest.json"
        if manifest.is_file():
            cached = json.loads(manifest.read_text())
            files = [
                cached.get("local_image_path"),
                cached.get("ndvi_raster_path"),
                *(cached.get("local_index_image_paths") or {}).values(),
            ]
            if cached.get("quality_only"):
                if not _quality_acceptance(cached["quality"], runtime)[0]:
                    return cached
            elif (
                all(path and Path(path).is_file() for path in files) and len(files) == len(INDEX_CLASSES) + 2
            ):
                return cached

        transform, width, height, grid = grid_for_geometry(geometry)
        inside = geometry_mask([geometry], out_shape=(height, width), transform=transform, invert=True)
        # Tiny valid parcels can have no pixel center on the bounded grid.
        if not inside.any():
            raise ValueError("La parcela no contiene centros de píxel a la resolución disponible")
        assets = feature.get("assets") or {}
        valid, quality, grid = _cloud_mask(feature, geometry)
        total = quality["total_pixels"]
        result: dict[str, Any] = {"quality": quality, "visual_grid": grid, "quality_only": True}
        if _quality_acceptance(quality, runtime)[0]:
            bands = {
                band: read_band(assets.get(asset) or {}, transform, width, height)
                for band, asset in ASSETS.items()
            }
            common = valid & np.logical_and.reduce([np.isfinite(values) for values in bands.values()])
            indices = calculate_indices(bands, common)
            statistics = {name: _statistics(values, total) for name, values in indices.items()}
            # No-data or singular spectral denominators must not manufacture usable pixels.
            ndvi_valid = int(np.isfinite(indices["ndvi"]).sum())
            quality.update(
                valid_pixels=ndvi_valid,
                no_data_pixels=total - ndvi_valid,
                valid_coverage_percentage=100 * ndvi_valid / total,
                complete_coverage=ndvi_valid == total,
                index_coverage_percentages={
                    name: value["valid_coverage_percentage"] for name, value in statistics.items()
                },
            )
            if not _quality_acceptance(quality, runtime)[0]:
                return result
            paths = {}
            for name, values in indices.items():
                path = folder / f"{name}-{VISUAL_VERSION}.png"
                Image.fromarray(index_rgba(name, values)).save(path, format="PNG")
                paths[name] = str(path)
            rgb = np.stack([bands[name] for name in ("B04", "B03", "B02")], axis=-1)
            rgb = np.nan_to_num(np.clip(rgb * 2.5, 0, 1), nan=0)
            rgb[~common] = 0
            image = folder / "image.jpg"
            Image.fromarray((rgb * 255).astype(np.uint8)).save(image, format="JPEG", quality=90)
            raster = folder / "ndvi-float32.tiff"
            with rasterio.open(
                raster,
                "w",
                driver="GTiff",
                width=width,
                height=height,
                count=1,
                dtype="float32",
                crs="EPSG:4326",
                transform=transform,
                nodata=np.nan,
                compress="deflate",
            ) as dst:
                dst.write(indices["ndvi"], 1)
            result.update(
                {
                    "quality_only": False,
                    "statistics": statistics,
                    "indices": {name: values.get("mean") for name, values in statistics.items()},
                    "local_image_path": str(image),
                    "local_index_image_paths": paths,
                    "ndvi_raster_path": str(raster),
                    "inspection_point": {
                        **(pixel_inspection_point(indices["ndvi"], geometry) or {}),
                        "spectral_candidates": spectral_review_candidates(indices, geometry),
                    },
                }
            )
        temporary = folder / f"manifest-{uuid4().hex}.tmp"
        temporary.write_text(json.dumps(result, allow_nan=False))
        os.replace(temporary, manifest)
        return result


def _open_cached_result(observation, plot, *, runtime, warning=None, checks=None):
    """Keep image provenance separate from the provider used by this refresh."""
    from app.services.satellite import _cached_observation_result, _warning_with_staleness

    raw = observation.raw_payload or {}
    source = raw.get("processing_backend") or "SENTINEL_HUB"
    refresh = raw.get("open_data_refresh") or {}
    if warning is None:
        warning = refresh.get("data_warning") or (raw.get("data_warning") if source == "OPEN_DATA" else None)
    result = _cached_observation_result(
        observation, plot, credentials_ready=False, runtime=runtime, warning=warning
    )
    result.update(
        processing_backend="OPEN_DATA",
        image_processing_backend=source,
        processing_error=None,
        candidate_checks=checks
        if checks is not None
        else refresh.get(
            "candidate_checks", raw.get("candidate_checks", []) if source == "OPEN_DATA" else []
        ),
        data_warning=_warning_with_staleness(warning, result),
    )
    return result


async def sync_open_data(
    db, plot, *, integration=None, force=False, target_date=None, scene_id=None, before=None
) -> dict:
    from app.services.satellite import (
        _feature_datetime,
        _latest_complete_observation,
        _parse_datetime,
        _quality_acceptance,
        plot_geometry,
        satellite_catalog_cache_is_stale,
        satellite_runtime_config,
    )

    runtime = satellite_runtime_config(integration)
    geometry = plot_geometry(plot)
    cutoff = before.replace(hour=0, minute=0, second=0, microsecond=0) if before else None
    latest = await _latest_complete_observation(db, plot.id, **({"before": cutoff} if cutoff else {}))
    if latest and (latest.raw_payload or {}).get("processing_geometry") != geometry:
        latest = None
    explicit = bool(target_date or scene_id or before)
    now = datetime.now(UTC)
    refresh_retry_at = _parse_datetime((latest.raw_payload or {}).get("refresh_retry_at")) if latest else None
    compatible_cache = bool(
        latest
        and (latest.raw_payload or {}).get("processing_backend") == "OPEN_DATA"
        and (latest.raw_payload or {}).get("coverage_policy_version") == COVERAGE_POLICY_VERSION
    )
    if compatible_cache and before and not target_date and not scene_id and not force:
        oldest = (
            datetime.now(UTC) - timedelta(days=max(runtime["lookback_days"], runtime["history_days"]))
        ).date()
        if oldest <= latest.captured_at.date() < before.date():
            return _open_cached_result(latest, plot, runtime=runtime)
    if (
        compatible_cache
        and not force
        and not explicit
        and not satellite_catalog_cache_is_stale(latest, runtime)
        and not (refresh_retry_at and now >= refresh_retry_at)
    ):
        return _open_cached_result(latest, plot, runtime=runtime)
    end = target_date or (before.date() - timedelta(days=1) if before else now.date())
    start = (
        target_date
        or (
            now
            - timedelta(
                days=max(runtime["lookback_days"], runtime["history_days"])
                if before
                else runtime["lookback_days"]
            )
        ).date()
    )
    if end < start:
        return {"status": "NO_SCENE", "plot_id": str(plot.id)}
    checks = []
    state_key = hashlib.sha256(
        json.dumps(
            {
                "geometry": geometry,
                "start": str(start),
                "end": str(end),
                "scene": scene_id,
                "runtime": runtime,
                "coverage_policy": COVERAGE_POLICY_VERSION,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    state_dir = settings.storage_path / "satellite" / "open-data" / "checks"
    state_dir.mkdir(parents=True, exist_ok=True)
    state_path = state_dir / f"{state_key}.json"
    if state_path.is_file():
        previous_check = json.loads(state_path.read_text())
        retry_at = datetime.fromisoformat(previous_check["retry_at"])
        if now < retry_at:
            if latest and not explicit:
                return _open_cached_result(
                    latest,
                    plot,
                    runtime=runtime,
                    warning=previous_check["data_warning"],
                    checks=previous_check.get("candidate_checks", []),
                )
            return {**previous_check, "plot_id": str(plot.id)}
    try:
        features = await search_scenes(geometry, start, end, runtime)
        if scene_id:
            features = [f for f in features if str(f.get("id")) == scene_id]
            if not features:
                raise ValueError("La escena seleccionada no está disponible en el catálogo de datos abiertos")
        if before:
            features = [f for f in features if _feature_datetime(f).date() < before.date()]
        screened = await asyncio.to_thread(_coverage_candidates, features, geometry, runtime)
        for feature, _ in screened:
            captured = _feature_datetime(feature)
            try:
                products = await asyncio.to_thread(_products, feature, geometry, runtime)
            except Exception as exc:
                logger.warning(
                    "open_satellite_scene_failed", scene_id=feature.get("id"), error=str(exc)[:500]
                )
                checks.append({"scene_id": feature.get("id"), "status": "FAILED"})
                # Stop on upstream failure; do not turn an outage into many downloads.
                break
            accepted, reason = _quality_acceptance(products["quality"], runtime)
            checks.append(
                {
                    "scene_id": feature["id"],
                    "accepted": accepted,
                    "reason": reason,
                    "status": "COMPLETED",
                    **products["quality"],
                }
            )
            if not accepted or products.get("quality_only"):
                continue
            row = await db.scalar(
                select(SatelliteObservation)
                .where(
                    SatelliteObservation.plot_id == plot.id,
                    SatelliteObservation.provider == PROVIDER,
                    SatelliteObservation.captured_at == captured,
                    SatelliteObservation.raw_payload["processing_geometry"] == geometry,
                )
                .limit(1)
            )
            row = row or SatelliteObservation(
                id=uuid4(), plot_id=plot.id, captured_at=captured, provider=PROVIDER
            )
            row.ndvi, row.ndmi, row.ndwi = (
                products["indices"].get(name) for name in ("ndvi", "ndmi", "ndwi")
            )
            row.cloud_percentage = feature.get("properties", {}).get("eo:cloud_cover")
            row.resolution_m = products["visual_grid"]["output_resolution_m"]
            row.raw_payload = {
                **products,
                "scene_id": feature["id"],
                "processing_geometry": geometry,
                "processing_status": "PROCESSED",
                "coverage_policy_version": COVERAGE_POLICY_VERSION,
                **(
                    {"coverage_selected_at": now.isoformat()}
                    if not explicit
                    else {"coverage_selected_at": (row.raw_payload or {}).get("coverage_selected_at")}
                ),
                "data_warning": (
                    "Cobertura válida del polígono: "
                    f"{products['quality']['valid_coverage_percentage']:.4f}%. "
                    "Las zonas sin observación válida quedan sin datos; no se rellenan."
                    if products["quality"]["valid_coverage_percentage"] < 100
                    else None
                ),
                "processing_backend": "OPEN_DATA",
                "data_source_mode": "OPEN_DATA_LOCAL_PROCESSING",
                "geometry_mode": "polygon",
                "catalog_checked_at": now.isoformat(),
                "candidate_checks": checks,
                "index_visual_versions": {name: VISUAL_VERSION for name in INDEX_CLASSES},
                "source_attribution": "Copernicus Sentinel-2 L2A / Element 84 Earth Search (AWS Open Data)",
                "source_collection": feature.get("collection"),
                "processing_units_used": 0,
            }
            db.add(row)
            await db.commit()
            await db.refresh(row)
            return _open_cached_result(row, plot, runtime=runtime)
        failed = any(check.get("status") == "FAILED" for check in checks)
        status = "UNAVAILABLE" if failed else "NO_VALID_SCENE" if features else "NO_SCENE"
        warning = (
            "El repositorio público no pudo completar la lectura. Se volverá a intentar más tarde."
            if failed
            else "No hay una escena nueva con suficientes píxeles válidos dentro de la parcela."
        )
    except (httpx.HTTPError, ValueError, RuntimeError) as exc:
        logger.warning("open_satellite_catalog_failed", error=str(exc)[:500])
        status, warning = (
            "UNAVAILABLE",
            "El catálogo público no está disponible. Se volverá a intentar más tarde.",
        )
    # Persist negative results too: an outage/cloudy scene must not trigger a
    # provider search on every page load or worker restart. Force respects this.
    state = {
        "status": status,
        "data_warning": warning,
        "processing_backend": "OPEN_DATA",
        "candidate_checks": checks,
        "retry_at": (now + timedelta(minutes=settings.satellite_open_data_retry_minutes)).isoformat(),
    }
    temporary_state = state_path.with_suffix(f".{uuid4().hex}.tmp")
    temporary_state.write_text(json.dumps(state))
    os.replace(temporary_state, state_path)
    if latest and not explicit:
        latest.raw_payload = {
            **latest.raw_payload,
            "catalog_checked_at": now.isoformat(),
            "candidate_checks": checks,
            "data_warning": warning,
            "data_source_mode": "LAST_VALID_CACHE",
            "fallback_used": True,
            "refresh_retry_at": state["retry_at"],
            "open_data_refresh": state,
        }
        await db.commit()
        return _open_cached_result(latest, plot, runtime=runtime, warning=warning, checks=checks)
    return {**state, "plot_id": str(plot.id)}
