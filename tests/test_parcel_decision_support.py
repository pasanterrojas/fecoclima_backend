from copy import deepcopy

import pytest

from app.services.parcel_decision_support import decision_support, producer_alert


def context(stale=False):
    return {
        "selected_window_hours": 72,
        "windows": {
            "72": {
                "level": "DATOS_INSUFICIENTES",
                "stations": [
                    {
                        "station_id": "selected",
                        "stale": stale,
                        "completeness_pct": 95,
                        "alert": {
                            "conditions": [
                                {"label": "Humedad alta", "status": "met", "value": 90, "unit": "%"},
                                {"label": "Suelo", "status": "missing", "value": None},
                            ]
                        },
                    }
                ],
            }
        },
        "forecast": {
            "status": "COMPLETED",
            "days": [{"date": "2026-11-27", "variables": {"precipitation_mm": {"value": 5}}}],
        },
    }


def test_incomplete_risk_still_produces_actions_with_traceable_measured_signals():
    source = context()
    before = deepcopy(source)
    result = decision_support(source)
    assert result["mode"] == "CONTINGENCY"
    assert result["signals"][0]["station_id"] == "selected"
    assert len(result["signals"]) == 1
    assert result["forecast_rain_dates"] == ["2026-11-27"]
    assert len(result["actions"]) >= 2
    assert result["risk_level"] == "DATOS_INSUFICIENTES"
    assert not result["diagnosis_confirmed"] and not result["imputed_variables"]
    assert source == before


def test_stale_measurements_cannot_trigger_current_signal():
    result = decision_support(context(stale=True))
    assert not result["signals"]
    assert result["forecast_rain_dates"]


def test_no_data_still_gives_field_plan_without_inventing_sources_or_coordinates():
    result = decision_support({})
    assert result["actions"]
    assert result["sources"] == [] and result["signals"] == []
    assert "latitude" not in result and "longitude" not in result


def test_satellite_boolean_and_stale_values_are_not_usable_evidence():
    for satellite in [{"ndvi": True}, {"ndvi": 0.5, "data_is_stale": True}]:
        assert not decision_support({"satellite": satellite})["sources"]


def test_valid_zero_satellite_and_documented_stage_inspection_are_usable():
    result = decision_support(
        {"satellite": {"ndvi": 0}, "documentary_monitoring": [{"inspection": ["Revisar hojas inferiores"]}]}
    )
    assert "Revisar hojas inferiores" in result["actions"]
    assert len(result["sources"]) == 2


@pytest.mark.parametrize("level,color", [("NINGUNA", "green"), ("MODERADA", "yellow"), ("GRAVE", "red")])
def test_producer_semaphore_requires_supported_published_level(level, color):
    data = context()
    data["windows"]["72"]["level"] = level
    assert producer_alert(data)["color"] == color
    data["windows"]["72"]["stations"][0]["stale"] = True
    assert producer_alert(data) is None


def test_partial_unknown_or_unsupported_level_never_creates_semaphore():
    data = context()
    assert producer_alert(data) is None
    data["windows"]["72"]["level"] = "EVALUACION_PARCIAL"
    assert producer_alert(data) is None
    data["windows"]["72"]["level"] = "GRAVE"
    data["windows"]["72"]["stations"][0]["alert"]["conditions"] = [{"status": "missing", "value": None}]
    assert producer_alert(data) is None
