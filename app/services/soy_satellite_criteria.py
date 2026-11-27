"""Client workbook criteria, separated from spectral colors and weather alerts.

The planting calendar already published in the CMS remains authoritative.
Satellite values are interpreted at acquisition time, never at today's stage.
"""

from __future__ import annotations

import math
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.services.phenology import calculate_stage

REVISION = "soy-workbook-2026-11-26-v2-dated-reference"
SOURCE = "Indices Satelitales - Soja - para IA.xlsx"
SOURCE_SHA256 = "d75bd3d6c598ad742e8fb4411ce4df8f237faf3eb6fc517a349cb944f61a7922"
CRITERIA = {
    "savi": {
        "critical_below": 0.3,
        "attention_below": 0.3,
        "healthy_range": [0.3, 0.8],
        "source_cells": ["Indices !A9:H9", "Indice de Clorofila!E4:H6"],
        "meaning": "Cobertura y vigor durante implantación con suelo visible.",
        "field_checks": [
            "Contar plantas por metro de surco y comprobar uniformidad de emergencia.",
            "Revisar suelo, encharcamiento, malezas, plagas y síntomas foliares.",
            "Examinar raíces y nodulación, confirmando su estado en campo.",
        ],
    },
    "ndvi": {
        "critical_below": 0.4,
        "attention_below": 0.5,
        "healthy_range": [0.6, 0.9],
        "source_cells": ["Indices !A10:H10", "Indice de Clorofila!E7:H8"],
        "meaning": "Vigor y cobertura en crecimiento vegetativo; puede saturarse con dosel cerrado.",
        "field_checks": [
            "Comprobar crecimiento, cierre del entresurco y nodulación.",
            "Revisar compactación, trips/arañuelas y antecedentes de herbicidas.",
        ],
    },
    "ndre": {
        "critical_below": 0.2,
        "attention_below": 0.2,
        "healthy_range": [0.3, 0.6],
        "source_cells": ["Indices !A11:H11", "Indice de Clorofila!E9:H12"],
        "meaning": "Señal de clorofila en etapas reproductivas; no es una medición directa de nitrógeno.",
        "field_checks": [
            "Revisar nodulación y distribución de clorosis en hojas viejas y nuevas.",
            "Inspeccionar plagas, síntomas foliares, raíces, compactación y encharcamiento.",
        ],
    },
    "ndmi": {
        "critical_below": 0.1,
        "attention_below": 0.1,
        "healthy_range": [0.2, 0.5],
        "source_cells": ["Indices !A12:H12", "Indice de Humedad!E7:H12"],
        "meaning": "Contenido relativo de agua en el dosel; no equivale a humedad medida del suelo.",
        "field_checks": [
            "Contrastar con lluvia, balance hídrico y medición de suelo con unidad conocida.",
            "Revisar raíces, compactación y funcionamiento del riego, si existe.",
        ],
    },
}
SOURCE_CONFLICTS = [
    "NDVI: F7 fija crítico <0,4 y G7 menciona <0,45. Se usa F7; de 0,4 a <0,5 se aplica E10 (atención).",
    "NDRE: D11 declara 0,3–0,6; G9 menciona >0,65–0,7. Se conserva D11 sin adoptar el óptimo contradictorio.",
]
LIMITATIONS = [
    "Umbrales orientativos aportados por el cliente; requieren validación agronómica local.",
    "Un índice bajo no confirma enfermedad, deficiencia nutricional ni pérdida de rendimiento.",
    "La fenología es estimada por el calendario publicado; confirmar en campo.",
    "Las fechas de 2024 del Excel son un ejemplo; se conserva la siembra y el calendario publicado del CMS.",
    "SAVI conserva L=0,5; el Excel presenta L sin fijar su valor. NDRE conserva B8A/B05 del cálculo actual.",
]


def _number(value):
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _primary(stage: str) -> str | None:
    code = stage.upper().replace(" ", "").replace("_", "-")
    if code in {"VE", "V1", "V2", "V3", "V4", "V2-V4", "V2AV4"}:
        return "savi"
    if code in {"V5", "V6", "V7", "V8", "V9", "V5-V8", "V5AV8"}:
        return "ndvi"
    if code in {f"R{i}" for i in range(1, 8)}:
        return "ndre"
    return None


def evaluate_soy_satellite(context: dict) -> dict | None:
    crop = context.get("crop") or {}
    if str(crop.get("code") or (context.get("plot") or {}).get("crop_code") or "").upper() != "SOJA":
        return None
    scene = context.get("satellite") or {}
    phenology = context.get("phenology") or {}
    result = {
        "revision": REVISION,
        "source": SOURCE,
        "source_sha256": SOURCE_SHA256,
        "source_conflicts": SOURCE_CONFLICTS,
        "limitations": LIMITATIONS,
        "current_stage_code": phenology.get("stage_code"),
        "status": "NO_SCENE",
        "evaluations": [],
        "primary_index": None,
        "actionable": False,
        "basis": "stage_at_capture",
    }
    if not scene:
        return result
    result["captured_at"] = scene.get("captured_at")
    try:
        captured = datetime.fromisoformat(str(scene["captured_at"]).replace("Z", "+00:00"))
        zone = ZoneInfo(context.get("timezone") or "America/Asuncion")
        capture_date = captured.astimezone(zone).date() if captured.tzinfo else captured.date()
        planting = date.fromisoformat(
            str(phenology.get("planting_date") or (context.get("plot") or {}).get("planting_date"))
        )
        stage = calculate_stage(planting, capture_date, phenology.get("timeline") or [])
    except (KeyError, ValueError, TypeError):
        result["status"] = "INSUFFICIENT_PHENOLOGY"
        return result
    result["stage_code_at_capture"] = stage.get("stage_code")
    result["stage_differs_from_current"] = bool(
        phenology.get("stage_code") and phenology["stage_code"] != stage.get("stage_code")
    )
    result["days_after_planting_at_capture"] = stage.get("days_after_planting")
    primary = None if stage.get("cycle_finished") else _primary(stage.get("stage_code") or "")
    result["primary_index"] = primary
    if not primary:
        result["status"] = "INSUFFICIENT_PHENOLOGY" if not stage.get("stage_code") else "NOT_APPLICABLE"
        return result
    quality = scene.get("quality") or {}
    quality_verified = quality.get("quality_band") in {"PREFERRED", "ACCEPTABLE"} or (
        not quality.get("quality_band")
        and (_number(quality.get("valid_pixels")) or 0) > 0
        and (_number(quality.get("valid_coverage_percentage")) or 0) >= 20
    )
    result["quality_verified"] = quality_verified
    result["historical_only"] = bool(scene.get("data_is_stale"))
    from app.services.satellite_reference import satellite_reference
    result['reference_use'] = satellite_reference(context)
    result["actionable"] = quality_verified and result['reference_use']['eligible']
    result["status"] = "EVALUATED" if quality_verified else "UNVERIFIED_QUALITY"
    values = scene.get("indices") or {}
    for name in [primary, *(["ndmi"] if primary in {"ndvi", "ndre"} else [])]:
        criterion = CRITERIA[name]
        value = _number(values.get(name, scene.get(name)))
        low, high = criterion["healthy_range"]
        status = (
            "NO_DATA"
            if value is None
            else "CRITICAL"
            if value < criterion["critical_below"]
            else "ATTENTION"
            if value < criterion["attention_below"]
            else "REFERENCE_RANGE"
            if low <= value <= high
            else "OUTSIDE_REFERENCE_RANGE"
        )
        result["evaluations"].append(
            {
                "index": name,
                "value": value,
                "status": status,
                **criterion,
                "requires_field_confirmation": True,
            }
        )
    return result


def enrich_soy_context(context: dict) -> dict:
    criteria = evaluate_soy_satellite(context)
    return {**context, "soy_satellite_criteria": criteria} if criteria else context


def soy_satellite_summary(criteria: dict | None, *, technical: bool = True) -> list[str]:
    if not criteria or not criteria.get("evaluations"):
        return []
    if not technical:
        affected = [row for row in criteria["evaluations"] if row["status"] in {"CRITICAL", "ATTENTION"}]
        lines = ["La imagen muestra señales que conviene revisar en el cultivo." if affected else
                 "La imagen no activa una señal de atención para esta etapa; puede haber problemas puntuales."]
        if criteria.get("actionable"):
            checks = list(dict.fromkeys(check for row in affected for check in row["field_checks"]))
            lines.extend(checks[:2])
        else:
            lines.append("Conserve esta imagen como antecedente. Organice la recorrida con las señales actuales del cultivo y del clima.")
        lines.append("La imagen orienta la revisión; no confirma una enfermedad.")
        return lines
    lines = [
        f"Criterios de soja del Excel, para la etapa estimada {criteria['stage_code_at_capture']} "
        f"en la fecha de captura ({criteria.get('captured_at')}):"
    ]
    labels = {
        "CRITICAL": "señal crítica orientativa",
        "ATTENTION": "señal de atención",
        "REFERENCE_RANGE": "dentro del rango de referencia",
        "OUTSIDE_REFERENCE_RANGE": "fuera del rango de referencia; no implica por sí solo daño",
    }
    for row in criteria["evaluations"]:
        if row["value"] is None:
            lines.append(f"{row['index'].upper()}: sin valor válido; no evaluado.")
            continue
        lines.append(f"{row['index'].upper()} {row['value']:.3f}: {labels[row['status']]}.")
        if row["status"] in {"CRITICAL", "ATTENTION"}:
            lines.extend(row["field_checks"])
    if not criteria.get("actionable"):
        lines.append(
            "La vigencia o calidad de esta escena limita su uso para decidir una intervención actual."
        )
    lines.append("Las causas son hipótesis para revisar en campo; estos índices no confirman una enfermedad.")
    return lines
