"""Evidence-based station capability profiles, independent of make or model.

Absence of values never proves absence of hardware. Only explicit inventory can
confirm NOT_INSTALLED/NOT_INTEGRATED. Failed audits retain last successful evidence.
"""

from __future__ import annotations

import math
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import IntegrationLog, Station, WeatherReading
from app.services.station_variables import RULE_CHANNELS, STATE_LABELS, STRUCTURAL_STATES, VARIABLES

PROFILE_KEY = "sensor_capabilities_audit"
INVENTORY_KEY = "sensor_inventory"
MAPPING_KEY = "reading_field_mapping"
REVISION = "station-capabilities-v1"


def numeric(value: Any) -> float | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        result = float(str(value).replace(",", "."))
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def instant(value: Any) -> datetime | None:
    try:
        parsed = (
            value
            if isinstance(value, datetime)
            else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        )
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    except (ValueError, TypeError):
        return None


def build_capabilities(
    station: Station,
    readings: list[Any],
    *,
    reference: datetime | None = None,
    evidence_source: str = "stored_readings",
    mapping_ready: bool = False,
) -> dict:
    from app.services.weather import VALID_RANGES, effective_leaf_sensor_config, effective_soil_moisture_unit

    now = reference or datetime.now(UTC)
    config = station.integration_config or {}
    previous = config.get(PROFILE_KEY) or {}
    inventory = config.get(INVENTORY_KEY) or {}
    mapping = config.get(MAPPING_KEY) or {}

    def get(row, key):
        return row.get(key) if isinstance(row, dict) else getattr(row, key, None)

    rows = [
        row
        for row in readings
        if (at := instant(get(row, "sampled_at"))) and now - timedelta(days=32) <= at <= now
    ]
    raw_payloads = [(get(row, "raw_payload") or {}) for row in rows]
    recent_minutes = max(60, (station.expected_interval_minutes or 10) * 3)
    fields = {}
    for key, (default_source, label, default_unit) in VARIABLES.items():
        source = (mapping.get(key) or {}).get("source_field", default_source)
        unit = effective_soil_moisture_unit(station) if key == "soil_moisture_pct" else default_unit
        if key == "leaf_sensor_value":
            unit = "h" if effective_leaf_sensor_config(station).get("mode") == "hours" else "señal"
        present = [raw for raw in raw_payloads if source in raw]
        raw_values = [raw.get(source) for raw in present]
        raw_numeric = [v for value in raw_values if (v := numeric(value)) is not None]
        converted = [(instant(get(row, "sampled_at")), numeric(get(row, key))) for row in rows]
        numeric_values = [(at, value) for at, value in converted if value is not None]
        bounds = VALID_RANGES.get(key)
        if key == "soil_moisture_pct" and unit == "%":
            bounds = (0, 100)
        valid = [
            (at, value) for at, value in numeric_values if bounds is None or bounds[0] <= value <= bounds[1]
        ]
        old = (previous.get("fields") or {}).get(key) or {}
        if old.get("source_field", source) != source or old.get("unit", unit) != unit:
            old = {}
        latest_valid = max(
            [at for at, _ in valid] + ([old_at] if (old_at := instant(old.get("last_valid_at"))) else []),
            default=None,
        )
        declaration = (inventory.get("sensors") or {}).get(key, "auto")
        if declaration == "not_installed":
            state = "NOT_INSTALLED"
        elif declaration == "not_integrated":
            state = "NOT_INTEGRATED"
        elif valid:
            state = (
                "AVAILABLE"
                if latest_valid and (now - latest_valid).total_seconds() / 60 <= recent_minutes
                else "STALE"
            )
        elif numeric_values:
            state = "INVALID_DATA"
        elif raw_numeric:
            state = "UNMAPPED"
        elif latest_valid or declaration == "installed":
            state = "NO_RECENT_DATA"
        elif rows and (present or evidence_source == "live_provider"):
            state = "NOT_REPORTED"
        else:
            state = "UNKNOWN"
        if (
            state in {"AVAILABLE", "STALE"}
            and key == "leaf_sensor_value"
            and effective_leaf_sensor_config(station).get("mode", "unknown")
            not in {"threshold", "binary_wet", "hours"}
        ):
            state = "UNCONFIGURED"
        if not mapping_ready and key in (previous.get("mapping_pending_fields") or []):
            state = "MAPPING_PENDING"
        fields[key] = {
            "field": key,
            "label": label,
            "source_field": source,
            "unit": unit,
            "aggregation": (config.get("water_aggregation") or {}).get(key)
            if key in {"rain_mm", "evapotranspiration_mm"}
            else None,
            "unit_source": "station_configuration"
            if key in mapping or key == "soil_moisture_pct"
            else "integration_contract",
            "state": state,
            "state_label": STATE_LABELS[state],
            "inventory": declaration,
            "provider_field_present": bool(present),
            "provider_numeric_count": len(raw_numeric),
            "provider_types": dict(Counter(type(value).__name__ for value in raw_values)),
            "valid_count": len(valid),
            "invalid_count": len(numeric_values) - len(valid),
            "observed_count": len(numeric_values),
            "sample_count": len(rows),
            "last_valid_at": latest_valid.isoformat() if latest_valid else None,
            "minimum": min((value for _, value in numeric_values), default=None),
            "maximum": max((value for _, value in numeric_values), default=None),
            "inventory_conflict": declaration == "not_installed" and bool(valid),
            "usable": state == "AVAILABLE",
        }
    known = (
        {value[0] for value in VARIABLES.values()}
        | {entry.get("source_field") for entry in mapping.values()}
        | {"fechaMuestreo", "fechaMinTemp", "fechaMaxTemp", "nombreEstacion"}
    )
    unmapped = sorted(
        {
            key
            for raw in raw_payloads
            for key, value in raw.items()
            if key not in known and numeric(value) is not None
        }
    )
    return {
        "revision": REVISION,
        "checked_at": now.isoformat(),
        "last_attempt_at": now.isoformat(),
        "last_check_status": "COMPLETED",
        "evidence_source": evidence_source,
        "manufacturer": inventory.get("manufacturer") or None,
        "model": inventory.get("model") or None,
        "hardware_identity_source": "admin_declared"
        if inventory.get("manufacturer") or inventory.get("model")
        else "unconfirmed",
        "sample_count": len(rows),
        "latest_sample_at": max((instant(get(row, "sampled_at")) for row in rows), default=None).isoformat()
        if rows
        else None,
        "fields": fields,
        "unmapped_source_fields": unmapped,
        "mapping_pending_fields": [] if mapping_ready else previous.get("mapping_pending_fields", []),
        "mapping_requires_sync": False if mapping_ready else bool(previous.get("mapping_pending_fields")),
        "note": (
            "Campos vacíos no confirman que falte el sensor. "
            "Marca, modelo, unidades y modos se validan por estación."
        ),
    }


def capability_summary(
    station: Station, readings: list[Any] | None = None, *, reference: datetime | None = None
) -> dict:
    profile = (station.integration_config or {}).get(PROFILE_KEY)
    if readings is not None:
        return build_capabilities(station, readings, reference=reference)
    if not profile:
        return build_capabilities(station, [], reference=reference)
    from copy import deepcopy

    result = deepcopy(profile)
    now = reference or datetime.now(UTC)
    for field in (result.get("fields") or {}).values():
        last = instant(field.get("last_valid_at"))
        if field.get("state") == "AVAILABLE" and (
            not last
            or (now - last).total_seconds() > max(60, (station.expected_interval_minutes or 10) * 3) * 60
        ):
            field.update(state="STALE", state_label=STATE_LABELS["STALE"], usable=False)
    return result


def compact_capabilities(profile: dict) -> dict:
    """Only decision-relevant evidence enters public widgets and AI context."""
    return {
        key: profile.get(key)
        for key in ["revision", "checked_at", "last_check_status", "manufacturer", "model"]
    } | {
        "fields": {
            key: {
                name: field.get(name)
                for name in [
                    "label",
                    "state",
                    "state_label",
                    "unit",
                    "usable",
                    "last_valid_at",
                    "aggregation",
                ]
            }
            for key, field in (profile.get("fields") or {}).items()
        }
    }


def annotate_conditions(result: dict, profile: dict, *, variables: dict | None = None) -> dict:
    """Explain limits; NEVER remove predicates or change published risk thresholds."""
    fields = profile.get("fields") or {}
    unavailable, outages = [], []
    for condition in result.get("conditions") or []:
        if condition.get("status") != "missing":
            continue
        variable = (
            (variables or {}).get(condition.get("key")) or condition.get("variable") or condition.get("key")
        )
        condition["variable"] = variable
        channel = RULE_CHANNELS.get(variable)
        field = fields.get(channel) or {}
        if not field:
            continue
        condition["capability_state"] = field["state"]
        condition["capability_label"] = field["state_label"]
        condition["channel"] = channel
        if condition.get("missing_reason") == "incompatible_unit":
            condition["availability_kind"] = "configuration"
            condition["capability_label"] = "Unidad incompatible con la regla"
            outages.append({"label": field["label"], "field": channel, "state": "INCOMPATIBLE_UNIT"})
            continue
        structural = field["state"] in STRUCTURAL_STATES
        condition["availability_kind"] = "station_scope" if structural else "data_incident"
        if structural:
            explanation = (
                f"{field['label']}: {field['state_label']}. "
                "Esta condición no es evaluable con la integración actual de esta estación."
            )
            condition["explanation"] = explanation
            condition["missing_reason"] = field["state"].lower()
            unavailable.append(
                {"label": field["label"], "field": channel, "state": field["state"], "message": explanation}
            )
        else:
            outages.append({"label": field["label"], "field": channel, "state": field["state"]})
    return {
        **result,
        "station_scope": unavailable,
        "measurement_incidents": outages,
        "missing_reasons": [
            c.get("explanation", "") for c in result.get("conditions") or [] if c.get("status") == "missing"
        ],
        "capabilities_revision": REVISION,
    }


async def audit_station_capabilities(db: AsyncSession, station_id: UUID, *, live: bool = True) -> dict:
    from app.services.fecoclima_adapter import FecoclimaAdapter, MonthBlock, normalize_fecoclima_item

    station = await db.get(Station, station_id)
    if not station or station.deleted_at:
        raise ValueError("Estación no encontrada")
    started = datetime.now(UTC)
    original = {
        key: (station.integration_config or {}).get(key)
        for key in [INVENTORY_KEY, MAPPING_KEY, "soil_moisture_unit"]
    }
    endpoint_before = (
        station.external_guid,
        station.endpoint_url,
        station.source_type,
        station.leaf_sensor_config,
    )
    profile = None
    status = "COMPLETED"
    try:
        if live and station.source_type == "FECOCLIMA_API" and station.external_guid:
            local = started.astimezone(ZoneInfo(station.timezone or "America/Asuncion"))
            raw = await FecoclimaAdapter(endpoint_url=station.endpoint_url).fetch_block(
                station.external_guid, MonthBlock(local.year, local.month, local.month)
            )
            rows = []
            for item in raw:
                try:
                    rows.append(
                        normalize_fecoclima_item(
                            item,
                            timezone=ZoneInfo(station.timezone or "America/Asuncion"),
                            field_mapping=(station.integration_config or {}).get(MAPPING_KEY),
                        )
                    )
                except (TypeError, ValueError):
                    continue
            profile = build_capabilities(station, rows, reference=started, evidence_source="live_provider")
        else:
            rows = list(
                (
                    await db.scalars(
                        select(WeatherReading)
                        .where(
                            WeatherReading.station_id == station_id,
                            WeatherReading.sampled_at >= started - timedelta(days=32),
                            WeatherReading.sampled_at <= started,
                        )
                        .order_by(WeatherReading.sampled_at.desc())
                        .limit(10000)
                    )
                ).all()
            )
            profile = build_capabilities(station, rows, reference=started)
    except Exception as exc:
        status = "FAILED"
        profile = {
            **((station.integration_config or {}).get(PROFILE_KEY) or {}),
            "last_attempt_at": started.isoformat(),
            "last_check_status": "FAILED",
            "last_error": type(exc).__name__,
        }
    # Network requests run outside locks. Merge metadata only after re-reading it.
    station = await db.scalar(
        select(Station)
        .where(Station.id == station_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not station or station.deleted_at:
        return {"status": "SKIPPED"}
    if original != {
        key: (station.integration_config or {}).get(key) for key in original
    } or endpoint_before != (
        station.external_guid,
        station.endpoint_url,
        station.source_type,
        station.leaf_sensor_config,
    ):
        await db.rollback()
        return {"status": "CONFIG_CHANGED", "station_id": str(station_id)}
    station.integration_config = {**(station.integration_config or {}), PROFILE_KEY: profile}
    db.add(
        IntegrationLog(
            station_id=station.id,
            operation="STATION_CAPABILITIES_AUDIT",
            status=status,
            started_at=started,
            finished_at=datetime.now(UTC),
            extra_data={
                "profile_revision": REVISION,
                "source": profile.get("evidence_source"),
                "samples": profile.get("sample_count", 0),
            },
            error_message=profile.get("last_error") if status == "FAILED" else None,
        )
    )
    await db.commit()
    return {"station_id": str(station_id), "status": status, "profile": profile}
