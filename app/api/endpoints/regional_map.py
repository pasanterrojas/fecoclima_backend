"""Open-data regional map. Measurements and spatial estimates stay distinguishable."""

from __future__ import annotations

import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from shapely.geometry import box, mapping, shape
from sqlalchemy import select

from app.api.deps import DbSession
from app.db.models import BackgroundJob
from app.services.jobs import enqueue_job
from app.services.map_terrain import atomic_write, cache_dir, cached_download, terrain_tile
from app.services.parcel_browser import BrowserParcelActor, browser_actor
from app.services.regional_map import VARIABLES, climate_tile, map_variables

router = APIRouter(prefix="/public/map", tags=["Mapa regional sin WebGL"])
Actor = Annotated[BrowserParcelActor, Depends(browser_actor)]


@router.get('/latest')
async def latest_stations(db: DbSession, response: Response):
    from datetime import UTC, datetime
    from app.services.regional_map import build_latest_snapshot

    response.headers['Cache-Control'] = 'no-store'
    reference = datetime.now(UTC)
    key = reference.strftime('%Y%m%d%H%M')
    path = cache_dir() / 'live-snapshots' / f'{key}.json'
    if path.is_file():
        return json.loads(path.read_text())
    from sqlalchemy import text
    await db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))'),
                     {'key': 'regional-live:' + key})
    if path.is_file():
        return json.loads(path.read_text())
    snapshot = await build_latest_snapshot(db, reference)
    snapshot['tile_key'] = key
    snapshot['live_variables'] = map_variables([s for s in snapshot['stations'] if not s['stale']
                                               and s['latitude'] is not None and s['longitude'] is not None])
    for variable in snapshot['live_variables']:
        if variable['id'] in {'rain', 'et'}:
            variable['available_stations'] = 0  # Different delivery intervals are not comparable totals.
    atomic_write(path, json.dumps(snapshot, ensure_ascii=False, allow_nan=False).encode())
    from datetime import timedelta
    import asyncio
    import shutil
    cutoff = (reference - timedelta(hours=2)).strftime('%Y%m%d%H%M')
    def prune():
        for folder in ('live-snapshots', 'live-climate-v1', 'live-climate-v2'):
            root = cache_dir() / folder
            if root.is_dir():
                for entry in root.iterdir():
                    stamp = entry.stem if entry.is_file() else entry.name
                    if len(stamp) == 12 and stamp.isdigit() and stamp < cutoff:
                        if entry.is_dir():
                            shutil.rmtree(entry, ignore_errors=True)
                        else:
                            entry.unlink(missing_ok=True)
    await asyncio.to_thread(prune)
    return snapshot


@router.get('/latest/{key}/tiles/{variable}/{z}/{x}/{y}.png')
async def latest_climate(key: str, variable: str, z: int, x: int, y: int, request: Request,
                         domain: Literal['regional', 'influence'] = 'regional',
                         scale: Literal['relative', 'absolute'] = 'relative'):
    import re

    _validate_tile(z, x, y)
    if not re.fullmatch(r'\d{12}', key) or variable not in VARIABLES:
        raise HTTPException(404, 'Capa no disponible')
    if variable in {'rain', 'et'}:
        raise HTTPException(409, 'Para comparar acumulados use el análisis de 72 horas')
    path = cache_dir() / 'live-snapshots' / f'{key}.json'
    if not path.is_file():
        raise HTTPException(410, 'Actualice las lecturas del mapa')
    snapshot = json.loads(path.read_text())
    # Stale values remain visible as dated markers, never as current spatial evidence.
    snapshot['network_stations'] = snapshot['stations']
    snapshot['stations'] = [s for s in snapshot['stations'] if not s['stale']]
    if next(v for v in map_variables(snapshot['stations']) if v['id'] == variable)['available_stations'] < 3:
        raise HTTPException(409, 'Se necesitan tres estaciones con lecturas recientes')
    tile = cache_dir() / f'live-climate-v2/{key}/{variable}/{domain}/{scale}/{z}/{x}/{y}.png'
    if tile.is_file():
        return Response(tile.read_bytes(), media_type='image/png',
                        headers={'Cache-Control': 'public,max-age=60'})
    _rate(request, 240)
    data = await climate_tile(snapshot, variable, z, x, y, regional=domain == 'regional',
                              relative=scale == 'relative')
    atomic_write(tile, data)
    return Response(data, media_type='image/png', headers={'Cache-Control': 'public,max-age=60'})


def _rate(request, limit):
    from app.api.endpoints.agent_public import _check_rate_limit

    _check_rate_limit(request, limit=limit)


def _validate_tile(z, x, y):
    if not (0 <= z <= 14 and 0 <= x < 2**z and 0 <= y < 2**z):
        raise HTTPException(404, "Tesela fuera de rango")


@router.post(
    "/analyses",
    description="Actualiza todas las estaciones activas y analiza exactamente las últimas 72 horas. Requiere la sesión firmada del navegador.",
)
async def analyze(request: Request, db: DbSession, actor: Actor):
    _rate(request, 3)
    # Serialize repeated clicks for this browser, without locking another visitor.
    from sqlalchemy import text

    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:owner, 0))"),
        {"owner": "regional-map:" + str(actor.browser_id)},
    )
    existing = await db.scalar(
        select(BackgroundJob)
        .where(
            BackgroundJob.job_type == "REGIONAL_MAP_ANALYSIS",
            BackgroundJob.status.in_(["PENDING", "RUNNING"]),
            BackgroundJob.payload["browser_id"].as_string() == str(actor.browser_id),
        )
        .order_by(BackgroundJob.created_at.desc())
        .limit(1)
    )
    if existing:
        return {"job_id": str(existing.id), "status": existing.status}
    job = await enqueue_job(
        db,
        "REGIONAL_MAP_ANALYSIS",
        {"browser_id": str(actor.browser_id), "window_hours": 72},
        priority=60,
        max_attempts=1,
    )
    return {"job_id": str(job.id), "status": job.status}


async def _job(db, job_id, actor=None):
    job = await db.get(BackgroundJob, job_id)
    if (
        not job
        or job.job_type != "REGIONAL_MAP_ANALYSIS"
        or (actor and job.payload.get("browser_id") != str(actor.browser_id))
    ):
        raise HTTPException(404, "Análisis de mapa no encontrado")
    return job


def _snapshot(job_id):
    path = cache_dir() / "snapshots" / f"{job_id}.json"
    if not path.is_file():
        raise HTTPException(410, "La captura ya no está disponible; vuelva a analizar")
    return json.loads(path.read_text())


@router.get("/analyses/{job_id}")
async def analysis(job_id: UUID, db: DbSession, actor: Actor, response: Response):
    job = await _job(db, job_id, actor)
    response.headers["Cache-Control"] = "no-store"
    result = {"job_id": str(job.id), "status": job.status, "snapshot": None}
    if job.status == "COMPLETED":
        result["snapshot"] = _snapshot(job_id)
        result["snapshot"]["variables"] = map_variables(result["snapshot"]["stations"])
    elif job.status == "FAILED":
        result["message"] = "No se pudo preparar el mapa. Puede volver a analizar."
    return result


@router.get(
    "/analyses/{job_id}/tiles/{variable}/{z}/{x}/{y}.png",
    description="PNG público con tendencia regional estimada o interpolación limitada a las influencias, según domain. La escala relative resalta diferencias observadas. Solo contiene observaciones públicas de estaciones, sin parcelas ni identidad del navegador.",
)
async def climate(
    job_id: UUID,
    variable: str,
    z: int,
    x: int,
    y: int,
    db: DbSession,
    request: Request,
    altitude: bool = False,
    domain: Literal["regional", "influence"] = "regional",
    scale: Literal["relative", "absolute"] = "relative",
):
    _validate_tile(z, x, y)
    if variable not in VARIABLES:
        raise HTTPException(404, "Variable no disponible")
    job = await _job(db, job_id)
    if job.status != "COMPLETED":
        raise HTTPException(409, "El análisis todavía no está listo")
    snapshot = _snapshot(job_id)
    snapshot['network_stations'] = snapshot['stations']
    adjusted = altitude and variable == "temperature"
    path = cache_dir() / f"climate-v8/{job_id}/{variable}/{domain}/{scale}/{int(adjusted)}/{z}/{x}/{y}.png"
    if path.is_file():
        return Response(
            path.read_bytes(), media_type="image/png", headers={"Cache-Control": "public,max-age=86400"}
        )
    _rate(request, 240)
    try:
        data = await climate_tile(
            snapshot, variable, z, x, y, adjusted, domain == "regional", scale == "relative"
        )
    except Exception:
        raise HTTPException(503, "No se pudo preparar la capa; pruebe sin corrección por altitud") from None
    atomic_write(path, data)
    return Response(data, media_type="image/png", headers={"Cache-Control": "public,max-age=86400"})


@router.get("/terrain/{kind}/{z}/{x}/{y}.png")
async def terrain(
    kind: Literal["hillshade", "altitude", "slope", "aspect"], z: int, x: int, y: int, request: Request
):
    _validate_tile(z, x, y)
    _rate(request, 240)
    try:
        data = await terrain_tile(kind, z, x, y)
    except Exception:
        raise HTTPException(503, "La fuente abierta de relieve no está disponible temporalmente") from None
    return Response(data, media_type="image/png", headers={"Cache-Control": "public,max-age=604800"})


@router.get(
    "/rivers",
    description="Ríos principales de Natural Earth, dominio público, escala 1:10 millones. No representa cursos menores ni límites de parcela.",
)
async def rivers(
    request: Request,
    west: float = Query(ge=-180, le=180),
    south: float = Query(ge=-85, le=85),
    east: float = Query(ge=-180, le=180),
    north: float = Query(ge=-85, le=85),
):
    if west >= east or south >= north or east - west > 15 or north - south > 15:
        raise HTTPException(422, "Acérquese al área para consultar ríos (máximo 15 grados)")
    _rate(request, 12)
    try:
        raw = await cached_download(
            "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_rivers_lake_centerlines.geojson",
            "rivers/ne_10m_rivers.geojson",
            max_bytes=35_000_000,
        )
        data = json.loads(raw)
    except Exception:
        raise HTTPException(503, "No se pudo consultar la fuente abierta de ríos") from None
    boundary = box(west, south, east, north)
    features = []
    for feature in data["features"]:
        geometry = shape(feature["geometry"])
        if geometry.intersects(boundary):
            clipped = geometry.intersection(boundary)
            features.append(
                {
                    "type": "Feature",
                    "geometry": mapping(clipped),
                    "properties": {
                        "name": feature["properties"].get("name") or "Río",
                        "source": "Natural Earth",
                    },
                }
            )
    return {
        "type": "FeatureCollection",
        "features": features,
        "source": "Natural Earth · dominio público · escala 1:10 millones",
    }

