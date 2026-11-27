"""Different equipment, null fields, zeroes, delayed readings and explicit semantics."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.resources import StationSensorInventoryPayload
from app.services.alert_engine import maximum_level
from app.services.fecoclima_adapter import normalize_fecoclima_item
from app.services.station_capabilities import annotate_conditions, build_capabilities, capability_summary
from app.services.water_counters import water_total

NOW = datetime(2026, 11, 26, 20, tzinfo=UTC)


def station(**kwargs):
    return SimpleNamespace(
        integration_config={},
        external_guid=None,
        leaf_sensor_config={},
        expected_interval_minutes=10,
        timezone="America/Asuncion",
        **kwargs,
    )


def reading(at=NOW, **values):
    return {
        "sampled_at": at,
        "temperature_c": 25,
        "rain_mm": 0,
        "raw_payload": {
            "temp": 25,
            "rain": 0,
            "temperaturaSuelo": None,
            "humedadSuelo": None,
            "sensorHoja": None,
        },
        **values,
    }


def test_null_fields_are_not_absent_hardware_and_zero_remains_a_reading():
    profile = build_capabilities(station(), [reading()], reference=NOW, evidence_source="live_provider")
    assert profile["fields"]["soil_temperature_c"]["state"] == "NOT_REPORTED"
    assert profile["fields"]["soil_temperature_c"]["provider_field_present"] is True
    assert profile["fields"]["rain_mm"]["state"] == "AVAILABLE"
    assert profile["fields"]["rain_mm"]["valid_count"] == 1
    assert profile["fields"]["rain_mm"]["minimum"] == 0
    assert profile["manufacturer"] is None and profile["model"] is None


def test_changed_water_mapping_cannot_reuse_previously_normalized_values():
    s = station()
    s.integration_config = {"sensor_capabilities_audit": {"mapping_pending_fields": ["rain_mm"]}}
    assert water_total([SimpleNamespace(sampled_at=NOW, rain_mm=12)], s, "rain_mm") is None


def test_only_explicit_inventory_confirms_no_sensor_and_installed_no_data_is_incident():
    s = station()
    s.integration_config = {
        "sensor_inventory": {
            "sensors": {"soil_temperature_c": "not_installed", "leaf_sensor_value": "installed"}
        }
    }
    profile = build_capabilities(s, [reading()], reference=NOW)
    assert profile["fields"]["soil_temperature_c"]["state"] == "NOT_INSTALLED"
    assert profile["fields"]["leaf_sensor_value"]["state"] == "NO_RECENT_DATA"


def test_previously_reporting_sensor_is_not_silently_reclassified_as_absent():
    s = station()
    old = reading(NOW - timedelta(days=3), soil_temperature_c=20)
    s.integration_config = {
        "sensor_capabilities_audit": build_capabilities(s, [old], reference=NOW - timedelta(days=3))
    }
    profile = build_capabilities(s, [reading()], reference=NOW)
    assert profile["fields"]["soil_temperature_c"]["state"] == "NO_RECENT_DATA"
    cached = capability_summary(s, reference=NOW)
    assert cached["fields"]["soil_temperature_c"]["state"] == "STALE"


def test_unknown_leaf_scale_requires_configuration_not_guessing_wetness():
    r = reading(leaf_sensor_value=0)
    r["raw_payload"]["sensorHoja"] = 0
    profile = build_capabilities(station(), [r], reference=NOW)
    assert profile["fields"]["leaf_sensor_value"]["state"] == "UNCONFIGURED"
    assert profile["fields"]["leaf_sensor_value"]["valid_count"] == 1


def test_profile_distinguishes_wrong_mapping_and_invalid_units_from_nulls():
    s = station()
    s.integration_config = {
        "reading_field_mapping": {"soil_moisture_pct": {"source_field": "soil"}},
        "soil_moisture_unit": "%",
    }
    r = reading()
    r["raw_payload"]["soil"] = 150
    profile = build_capabilities(s, [r], reference=NOW)
    assert profile["fields"]["soil_moisture_pct"]["state"] == "UNMAPPED"
    r["soil_moisture_pct"] = 150
    profile = build_capabilities(s, [r], reference=NOW)
    assert profile["fields"]["soil_moisture_pct"]["state"] == "INVALID_DATA"


def test_explicit_brand_channel_names_and_units_are_normalized():
    row = normalize_fecoclima_item(
        {"fechaMuestreo": NOW.isoformat(), "AirF": 68, "WindKmh": 36, "RainIn": 1},
        field_mapping={
            "temperature_c": {"source_field": "AirF", "source_unit": "°F"},
            "wind_speed_ms": {"source_field": "WindKmh", "source_unit": "km/h"},
            "rain_mm": {"source_field": "RainIn", "source_unit": "in"},
        },
    )
    assert row["temperature_c"] == 20
    assert row["wind_speed_ms"] == 10
    assert row["rain_mm"] == 25.4


@pytest.mark.parametrize(
    "payload",
    [
        {"sensors": {"imaginary_sensor": "installed"}},
        {"sensors": {"rain_mm": "unavailable-maybe"}},
        {"field_mapping": {"soil_moisture_pct": {"source_field": "soil", "source_unit": "°C"}}},
        {"field_mapping": {"temperature_c": {"source_field": "AirF", "source_unit": "kelvin"}}},
    ],
)
def test_inventory_rejects_unknown_channels_states_and_incompatible_units(payload):
    with pytest.raises(ValidationError):
        StationSensorInventoryPayload(**payload)


def test_station_scope_explains_missing_without_changing_risk_or_denominator():
    profile = build_capabilities(station(), [reading()], reference=NOW)
    result = {
        "level": "EVALUACION_PARCIAL",
        "conditions_total": 6,
        "conditions_met": 2,
        "conditions": [{"key": "soil", "status": "missing", "label": "Suelo", "explanation": "missing"}],
    }
    annotated = annotate_conditions(result, profile, variables={"soil": "soil_temperature_avg_c"})
    assert annotated["level"] == "EVALUACION_PARCIAL"
    assert annotated["conditions_total"] == 6
    assert annotated["conditions_met"] == 2
    assert annotated["conditions"][0]["availability_kind"] == "station_scope"
    assert annotated["measurement_incidents"] == []
    assert maximum_level([{"level": "EVALUACION_PARCIAL"}, {"level": "NINGUNA"}]) == "EVALUACION_PARCIAL"
    assert maximum_level([{"level": "EVALUACION_PARCIAL"}, {"level": "GRAVE"}]) == "GRAVE"


def test_daily_rain_counter_repeated_samples_and_local_reset_are_not_summed():
    s = station()
    s.integration_config = {"water_aggregation": {"rain_mm": "daily_counter"}}
    rows = [
        SimpleNamespace(sampled_at=NOW + timedelta(minutes=i * 10), rain_mm=value)
        for i, value in enumerate([5, 5, 7, 7])
    ]
    assert water_total(rows, s, "rain_mm") == 7
    rows += [SimpleNamespace(sampled_at=NOW + timedelta(days=1), rain_mm=2)]
    assert water_total(rows, s, "rain_mm") == 9
    baseline = SimpleNamespace(sampled_at=NOW, rain_mm=5)
    assert water_total(rows[1:4], s, "rain_mm", window_start=NOW, baseline=baseline) == 2
    assert water_total(rows[1:4], s, "rain_mm", window_start=NOW) is None
    s.integration_config = {"water_aggregation": {"rain_mm": "interval_sum"}}
    assert water_total(rows[:4], s, "rain_mm") == 24
    s.integration_config = {"water_aggregation": {"rain_mm": "unconfirmed"}}
    assert water_total(rows, s, "rain_mm") is None
