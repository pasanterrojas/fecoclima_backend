from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select, text

from app.api.deps import AdminUser, AnalystUser, DbSession, SuperAdminUser
from app.db.models import BackgroundJob, IntegrationConfig, IntegrationLog, Station, WeatherReading
from app.schemas.resources import StationPayload, StationSensorInventoryPayload
from app.services.audit import write_audit
from app.services.jobs import enqueue_job
from app.services.serialization import model_dict
from app.services.satellite import ensure_station_plot
from app.services.station_registration import generated_station_code
from app.core.config import settings
from app.services.geospatial import station_footprint
from pydantic import BaseModel, Field

router = APIRouter(prefix="/stations", tags=["Estaciones"])


class StationLocationRequest(BaseModel):
    location: str = Field(min_length=3, max_length=4096)


@router.post("/location/resolve")
async def resolve_location(payload: StationLocationRequest, _: AdminUser) -> dict:
    from app.services.station_location import resolve_station_location
    try:
        return await resolve_station_location(payload.location)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="No se pudo consultar la ubicación. Pegue las coordenadas completas o ingréselas manualmente.") from exc


async def _mark_copernicus_retest_required(db: DbSession, station: Station, detail: str) -> None:
    integrations = list((await db.scalars(
        select(IntegrationConfig).where(
            IntegrationConfig.provider == "COPERNICUS_DATA_SPACE",
            IntegrationConfig.active.is_(True),
            IntegrationConfig.deleted_at.is_(None),
        )
    )).all())
    now = datetime.now(UTC)
    for integration in integrations:
        integration.last_result = "RETEST_REQUIRED"
        db.add(
            IntegrationLog(
                integration_id=integration.id,
                station_id=station.id,
                operation="STATION_GEOZONE_CHANGED",
                status="RETEST_REQUIRED",
                started_at=now,
                finished_at=now,
                duration_ms=0,
                extra_data={
                    "detail": detail,
                    "station_id": str(station.id),
                    "station": station.name,
                },
            )
        )


async def _sync_station_geozone(db: DbSession, station: Station) -> None:
    if station.influence_geojson or (station.latitude is not None and station.longitude is not None):
        await ensure_station_plot(db, station)


@router.get("")
async def list_stations(db: DbSession, _: AnalystUser, limit: int = 100, offset: int = 0) -> dict:
    rows = (await db.scalars(select(Station).where(Station.deleted_at.is_(None)).order_by(Station.name).offset(offset).limit(min(limit, 250)))).all()
    return {"items": [_station_record(station) for station in rows], "limit": limit, "offset": offset}


def _station_record(station: Station) -> dict:
    endpoint = station.endpoint_url
    if not endpoint and station.external_guid:
        endpoint = (f"{settings.fecoclima_base_url.rstrip('/')}/estacion/lectura-guid-por-periodo/"
                    f"{station.external_guid}/{{year}}/{{month_from}}/{{month_to}}")
    return {**model_dict(station, exclude={"deleted_at"}), "influence_area": station_footprint(station), "effective_endpoint_url": endpoint}


@router.get("/capabilities")
async def station_capabilities(db: DbSession, _: AnalystUser) -> dict:
    from app.services.station_capabilities import capability_summary
    rows = (await db.scalars(select(Station).where(Station.deleted_at.is_(None)).order_by(Station.name))).all()
    return {"items": [{"station_id": str(station.id), "name": station.name, "active": station.active,
                       "source_type": station.source_type, "profile": capability_summary(station)} for station in rows]}


@router.post("/capabilities/audit")
async def audit_station_inventory(request: Request, db: DbSession, actor: AdminUser) -> dict:
    from app.services.jobs import enqueue_unique
    from app.services.station_capabilities import PROFILE_KEY, instant
    rows = (await db.scalars(select(Station).where(Station.deleted_at.is_(None)).order_by(Station.name))).all()
    results = []
    for station in rows:
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"station-capabilities:{station.id}"})
        await db.refresh(station)
        last = instant(((station.integration_config or {}).get(PROFILE_KEY) or {}).get('last_attempt_at'))
        if last and last > datetime.now(UTC) - timedelta(minutes=15):
            results.append({"station_id": str(station.id), "status": "RECENT_AUDIT_REUSED"})
            await db.commit()
            continue
        job = await enqueue_unique(db, 'STATION_CAPABILITIES_AUDIT', {"station_id": str(station.id)}, priority=80)
        results.append({"station_id": str(station.id), "status": "PENDING" if job else "ALREADY_PENDING", "job_id": str(job.id) if job else None})
        await db.commit()
    await write_audit(db, action='STATION_CAPABILITIES_AUDIT_REQUEST', user=actor, request=request,
                      entity_type='station', after={"stations": len(results)})
    await db.commit()
    return {"items": results, "cooldown_minutes": 15}


@router.get("/{station_id}/capabilities")
async def get_sensor_inventory(station_id: uuid.UUID, db: DbSession, _: AnalystUser) -> dict:
    from app.services.station_capabilities import capability_summary, INVENTORY_KEY, MAPPING_KEY
    from app.services.station_variables import VARIABLES
    station = await db.get(Station, station_id)
    if not station or station.deleted_at:
        raise HTTPException(status_code=404, detail='Estación no encontrada')
    config = station.integration_config or {}
    return {"profile": capability_summary(station), "inventory": config.get(INVENTORY_KEY) or {},
            "field_mapping": config.get(MAPPING_KEY) or {},
            "variables": [{"field": key, "source_field": value[0], "label": value[1], "unit": value[2]} for key, value in VARIABLES.items()]}


@router.put("/{station_id}/capabilities")
async def save_sensor_inventory(station_id: uuid.UUID, payload: StationSensorInventoryPayload,
                                request: Request, db: DbSession, actor: AdminUser) -> dict:
    from app.services.station_capabilities import INVENTORY_KEY, MAPPING_KEY, PROFILE_KEY, build_capabilities
    from app.services.weather import effective_soil_moisture_unit
    station = await db.scalar(select(Station).where(Station.id == station_id).with_for_update())
    if not station or station.deleted_at:
        raise HTTPException(status_code=404, detail='Estación no encontrada')
    config = station.integration_config or {}
    before = {key: config.get(key) for key in [INVENTORY_KEY, MAPPING_KEY]}
    mapping = {key: entry.model_dump(exclude_none=True) for key, entry in payload.field_mapping.items()}
    soil_mapping = mapping.get('soil_moisture_pct') or {}
    if soil_mapping.get('source_unit') and soil_mapping['source_unit'] != effective_soil_moisture_unit(station):
        raise HTTPException(status_code=422, detail='La unidad del canal de suelo debe coincidir con la configuración del sensor; no se convierte entre cb y %.')
    station.integration_config = {**config, INVENTORY_KEY: payload.model_dump(exclude={'field_mapping'}), MAPPING_KEY: mapping}
    readings = list((await db.scalars(select(WeatherReading).where(WeatherReading.station_id == station.id,
                    WeatherReading.sampled_at >= datetime.now(UTC) - timedelta(days=32)).order_by(WeatherReading.sampled_at.desc()).limit(10000))).all())
    pending = sorted(key for key in set(config.get(MAPPING_KEY) or {}) | set(mapping)
                     if (config.get(MAPPING_KEY) or {}).get(key) != mapping.get(key))
    previous_pending = ((config.get(PROFILE_KEY) or {}).get('mapping_pending_fields') or [])
    station.integration_config = {**station.integration_config, PROFILE_KEY: {**(config.get(PROFILE_KEY) or {}),
        'mapping_pending_fields': sorted(set(previous_pending) | set(pending))}}
    profile = build_capabilities(station, readings)
    station.integration_config = {**station.integration_config, PROFILE_KEY: profile}
    await write_audit(db, action='STATION_SENSOR_INVENTORY_UPDATE', user=actor, request=request,
                      entity_type='station', entity_id=str(station.id), before=before,
                      after={INVENTORY_KEY: station.integration_config[INVENTORY_KEY], MAPPING_KEY: mapping})
    await db.commit()
    return {"ok": True, "profile": profile, "requires_sync": bool(profile.get('mapping_requires_sync'))}


@router.get("/{station_id}")
async def get_station(station_id: uuid.UUID, db: DbSession, _: AnalystUser) -> dict:
    station = await db.get(Station, station_id)
    if not station or station.deleted_at:
        raise HTTPException(status_code=404, detail="Estación no encontrada")
    return _station_record(station)


@router.post("")
async def create_station(payload: StationPayload, request: Request, db: DbSession, actor: AdminUser) -> dict:
    code = payload.code or generated_station_code()
    if await db.scalar(select(Station).where(Station.code == code)):
        raise HTTPException(status_code=409, detail="El código de estación ya existe")
    if payload.external_guid and await db.scalar(select(Station).where(Station.external_guid == payload.external_guid)):
        raise HTTPException(status_code=409, detail="El GUID externo ya pertenece a otra estación")
    data = payload.model_dump()
    data["code"] = code
    water = dict(data["integration_config"].get("water_aggregation") or {})
    water.setdefault("rain_mm", "daily_counter")
    data["integration_config"]["water_aggregation"] = water
    data['integration_config'].pop('sensor_capabilities_audit', None)
    station = Station(**data, created_by=actor.id)
    db.add(station)
    await db.flush()

    # Los valores generados por PostgreSQL (created_at/updated_at) pueden
    # quedar expirados después del flush. En AsyncSession no se debe permitir
    # que model_dict dispare una carga implícita, porque produce MissingGreenlet.
    await db.refresh(station)
    station_data = model_dict(station, exclude={"deleted_at"})
    await _sync_station_geozone(db, station)
    await _mark_copernicus_retest_required(
        db,
        station,
        "La estación fue creada o actualizada. Ejecute una prueba Copernicus para esta estación.",
    )

    await write_audit(
        db,
        action="STATION_CREATE",
        user=actor,
        request=request,
        entity_type="station",
        entity_id=str(station.id),
        after=station_data,
    )
    await db.commit()
    return station_data


@router.put("/{station_id}")
async def update_station(station_id: uuid.UUID, payload: StationPayload, request: Request, db: DbSession, actor: AdminUser) -> dict:
    station = await db.scalar(select(Station).where(Station.id == station_id).with_for_update().execution_options(populate_existing=True))
    if not station or station.deleted_at:
        raise HTTPException(status_code=404, detail="Estación no encontrada")
    code = payload.code or station.code
    duplicate = await db.scalar(select(Station).where(Station.code == code, Station.id != station.id))
    if duplicate:
        raise HTTPException(status_code=409, detail="El código de estación ya existe")
    if payload.external_guid and await db.scalar(select(Station).where(Station.external_guid == payload.external_guid, Station.id != station.id)):
        raise HTTPException(status_code=409, detail="El GUID externo ya pertenece a otra estación")
    before = model_dict(station, exclude={"deleted_at"})
    for key, value in payload.model_dump(include=payload.model_fields_set).items():
        if key == 'integration_config':
            from app.services.station_capabilities import PROFILE_KEY
            value = {**value, **{name: (station.integration_config or {}).get(name) for name in [PROFILE_KEY, 'sensor_inventory', 'reading_field_mapping'] if name in (station.integration_config or {})}}
            if PROFILE_KEY not in (station.integration_config or {}):
                value.pop(PROFILE_KEY, None)
        setattr(station, key, code if key == "code" else value)
    await db.flush()

    # updated_at usa una expresión SQL onupdate. El flush expira ese atributo y
    # accederlo de forma síncrona desde model_dict provoca MissingGreenlet.
    # refresh realiza la lectura de forma explícita y esperada dentro del flujo async.
    await db.refresh(station)
    after = model_dict(station, exclude={"deleted_at"})
    geozone_fields = {"influence_geojson", "latitude", "longitude", "influence_radius_m"}
    geozone_changed = any(before.get(field) != after.get(field) for field in geozone_fields)
    if geozone_changed:
        await _sync_station_geozone(db, station)
        await _mark_copernicus_retest_required(
            db,
            station,
            "Cambió el polígono, las coordenadas o el radio. La prueba anterior ya no representa esta geozona.",
        )

    await write_audit(
        db,
        action="STATION_UPDATE",
        user=actor,
        request=request,
        entity_type="station",
        entity_id=str(station.id),
        before=before,
        after=after,
    )
    await db.commit()
    return after


@router.delete("/{station_id}")
async def delete_station(station_id: uuid.UUID, request: Request, db: DbSession, actor: SuperAdminUser) -> dict:
    station = await db.get(Station, station_id)
    if not station or station.deleted_at:
        raise HTTPException(status_code=404, detail="Estación no encontrada")
    station.active = False
    station.deleted_at = datetime.now(UTC)
    await write_audit(db, action="STATION_DELETE", user=actor, request=request, entity_type="station", entity_id=str(station.id))
    await db.commit()
    return {"ok": True}


@router.get("/{station_id}/readings")
async def readings(station_id: uuid.UUID, db: DbSession, _: AnalystUser, date_from: date | None = None, date_to: date | None = None, limit: int = 1000) -> dict:
    query = select(WeatherReading).where(WeatherReading.station_id == station_id)
    if date_from:
        query = query.where(WeatherReading.sampled_at >= date_from)
    if date_to:
        query = query.where(WeatherReading.sampled_at < date_to + timedelta(days=1))
    rows = (await db.scalars(query.order_by(WeatherReading.sampled_at.desc()).limit(min(limit, 10000)))).all()
    return {"items": [model_dict(row, exclude={"raw_payload"}) for row in rows]}


@router.post("/{station_id}/sync")
async def sync_station(station_id: uuid.UUID, db: DbSession, actor: AnalystUser, date_from: date | None = None, date_to: date | None = None) -> dict:
    station = await db.get(Station, station_id)
    if not station:
        raise HTTPException(status_code=404, detail="Estación no encontrada")
    if station.source_type != "FECOCLIMA_API" or not station.external_guid:
        raise HTTPException(status_code=400, detail="La estación no está configurada para API FECOCLIMA")
    end = date_to or date.today()
    start = date_from or end - timedelta(days=7)
    if start > end:
        raise HTTPException(status_code=400, detail="Rango inválido")
    job = await enqueue_job(db, "STATION_SYNC", {"station_id": str(station.id), "date_from": start.isoformat(), "date_to": end.isoformat()}, priority=20, created_by=actor.id)
    return {"job_id": str(job.id), "status": job.status, "message": "Sincronización encolada"}


@router.post("/{station_id}/test-connection")
async def test_connection(station_id: uuid.UUID, db: DbSession, _: AnalystUser) -> dict:
    from app.services.fecoclima_adapter import FecoclimaAdapter
    station = await db.get(Station, station_id)
    if not station or station.deleted_at or station.source_type != "FECOCLIMA_API" or not station.external_guid:
        raise HTTPException(status_code=400, detail="Seleccione una estación FECOCLIMA con GUID externo")
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo(station.timezone or "America/Asuncion")).date()
    rows = await FecoclimaAdapter(endpoint_url=station.endpoint_url).fetch_range(station.external_guid, today.replace(day=1), today, timezone=station.timezone)
    return {"ok": True, "records_received": len(rows), "latest_sample": rows[-1]["sampled_at"].isoformat() if rows else None}
