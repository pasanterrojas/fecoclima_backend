"""Workbook criteria follow the capture stage and preserve weather decisions."""

import hashlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.services.phenology import calculate_stage
from app.services.plot_agents import deterministic_summary
from app.services.soy_satellite_criteria import (
    SOURCE,
    SOURCE_SHA256,
    enrich_soy_context,
    evaluate_soy_satellite,
)

STAGES = [
    {"code": code, "name": code, "description": "", "order_index": i, "start_day": low, "end_day": high}
    for i, (code, low, high) in enumerate(
        [
            ("SIEMBRA", 0, 0),
            ("VE", 1, 5),
            ("V1", 6, 14),
            ("V2-V4", 15, 30),
            ("V5-V8", 31, 44),
            ("V9", 45, 54),
            ("R1", 55, 59),
            ("R3", 60, 80),
            ("R5", 81, 97),
            ("R7", 98, 108),
            ("R8", 109, 120),
            ("R9", 121, 127),
        ]
    )
]


def context(day=35, *, current_day=None, **values):
    planting = date(2026, 8, 1)
    captured = datetime.combine(planting + timedelta(days=day), datetime.min.time(), tzinfo=UTC).replace(
        hour=14
    )
    return {
        "reference_at": datetime.combine(planting + timedelta(days=current_day or day), datetime.max.time(), tzinfo=UTC).isoformat(),
        "crop": {"code": "SOJA"},
        "plot": {"planting_date": str(planting)},
        "phenology": calculate_stage(planting, planting + timedelta(days=current_day or day), STAGES),
        "windows": {"72": {"level": "NINGUNA"}},
        "satellite": {
            "captured_at": captured.isoformat(),
            "ndvi": values.get("ndvi", 0.7),
            "indices": {"savi": 0.4, "ndvi": 0.7, "ndre": 0.4, "ndmi": 0.3, **values},
            "data_is_stale": False,
            "quality": {"quality_band": "PREFERRED"},
        },
    }


@pytest.mark.parametrize(
    "day,primary",
    [
        (0, None),
        (1, "savi"),
        (14, "savi"),
        (30, "savi"),
        (31, "ndvi"),
        (54, "ndvi"),
        (55, "ndre"),
        (80, "ndre"),
        (108, "ndre"),
        (109, None),
        (128, None),
    ],
)
def test_index_selected_by_published_capture_calendar(day, primary):
    result = evaluate_soy_satellite(context(day))
    assert result["primary_index"] == primary
    assert (
        all(item["index"] != "ndmi" for item in result["evaluations"]) if primary in {None, "savi"} else True
    )


@pytest.mark.parametrize(
    "value,status",
    [
        (0.399, "CRITICAL"),
        (0.4, "ATTENTION"),
        (0.449, "ATTENTION"),
        (0.499, "ATTENTION"),
        (0.5, "OUTSIDE_REFERENCE_RANGE"),
        (0.599, "OUTSIDE_REFERENCE_RANGE"),
        (0.6, "REFERENCE_RANGE"),
        (0.9, "REFERENCE_RANGE"),
        (0.901, "OUTSIDE_REFERENCE_RANGE"),
        (None, "NO_DATA"),
        (float("nan"), "NO_DATA"),
        (True, "NO_DATA"),
    ],
)
def test_ndvi_boundary_conflict_and_unclassified_gaps(value, status):
    result = evaluate_soy_satellite(context(ndvi=value))
    assert result["evaluations"][0]["status"] == status
    assert result["evaluations"][0]["critical_below"] == 0.4
    assert result["source_conflicts"]


def test_capture_stage_wins_over_current_reproductive_stage():
    result = evaluate_soy_satellite(context(30, current_day=60, savi=0.2, ndre=0.5))
    assert result["primary_index"] == "savi"
    assert result["stage_code_at_capture"] == "V2-V4"
    assert result["current_stage_code"] == "R3"
    assert result["stage_differs_from_current"] is True
    assert result["actionable"] is True


def test_ndmi_only_applies_from_v5_to_r7():
    result = evaluate_soy_satellite(context(55, ndre=0.1, ndmi=0.099))
    assert [(row["index"], row["status"]) for row in result["evaluations"]] == [
        ("ndre", "CRITICAL"),
        ("ndmi", "CRITICAL"),
    ]
    result = evaluate_soy_satellite(context(55, ndmi=0.1))
    assert result["evaluations"][1]["status"] == "OUTSIDE_REFERENCE_RANGE"


def test_maturity_does_not_trigger_false_low_chlorophyll_alarm():
    result = evaluate_soy_satellite(context(115, ndvi=0.1, ndre=0.01))
    assert result["status"] == "NOT_APPLICABLE" and result["evaluations"] == []


def test_missing_or_very_old_evidence_does_not_justify_current_intervention():
    data = context()
    data["satellite"]["data_is_stale"] = True
    data["satellite"]["captured_at"] = (datetime.fromisoformat(data["reference_at"]) - timedelta(days=46)).isoformat()
    assert evaluate_soy_satellite(data)["actionable"] is False
    data = context()
    data["satellite"]["quality"] = {"quality_band": "REJECTED"}
    assert evaluate_soy_satellite(data)["status"] == "UNVERIFIED_QUALITY"
    data["phenology"]["timeline"] = []
    assert evaluate_soy_satellite(data)["status"] == "INSUFFICIENT_PHENOLOGY"
    data["satellite"] = None
    assert evaluate_soy_satellite(data)["status"] == "NO_SCENE"


def test_other_crops_weather_and_existing_snapshot_remain_unchanged():
    data = context(ndvi=0.2)
    enriched = enrich_soy_context(data)
    assert "soy_satellite_criteria" not in data
    assert enriched["windows"]["72"]["level"] == "NINGUNA"
    data["crop"]["code"] = "TRIGO"
    assert evaluate_soy_satellite(data) is None
    assert enrich_soy_context(data) is data


def test_without_paid_ai_fallback_uses_ndre_even_when_ndvi_is_high():
    output = deterministic_summary(context(55, ndvi=0.8, ndre=0.1), "SATELLITE_ANALYSIS", view_mode="technical")
    assert "NDRE 0.100" in output
    assert "crítica orientativa" in output
    assert "no confirman una enfermedad" in output


def test_source_workbook_is_preserved_and_auditable():
    source = Path(__file__).resolve().parents[1] / "docs" / SOURCE
    assert hashlib.sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256


def test_producer_keeps_action_without_index_jargon():
    output = deterministic_summary(context(55, ndvi=0.8, ndre=0.1), "SATELLITE_ANALYSIS")
    assert "NDRE" not in output
    assert "0.100" not in output
    assert "revisar" in output.lower()
