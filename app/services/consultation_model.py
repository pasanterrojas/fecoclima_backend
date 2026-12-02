"""Reviewed presentation requests from the client's annotated legacy Word model."""

from __future__ import annotations

SOURCE = "BORRADOR MODELO -Informe de Consulta Tecnica Realizada.docx"
REVISION = "consultation-client-model-2026-12-02-v9-executive-ten-pages"

# Documentary examples, never a transfer function for actual sensor readings.
SOIL_REFERENCE = [
    ("0 a 10", "Saturado", "> 30%", "> 40%", "> 50%"),
    ("10 a 30", "Capacidad de campo", "10% a 15%", "22% a 30%", "32% a 40%"),
    ("30 a 60", "Humedad disponible", "6% a 9%", "15% a 21%", "25% a 31%"),
    ("60 a 100", "Suelo seco", "< 5%", "10% a 14%", "18% a 24%"),
    ("> 100", "Suelo críticamente seco", "Próximo a 0%", "< 9%", "< 15%"),
]


def technical_report_narrative(analysis) -> tuple[str, list[dict]]:
    """Reuse saved technical evidence without purchasing another model response."""
    from app.services.plot_agents import deterministic_summary
    from app.services.soy_satellite_criteria import SOURCE as SOY_SOURCE
    from app.services.soy_satellite_criteria import enrich_soy_context

    context = enrich_soy_context(analysis.context)
    hours = context.get("selected_window_hours", 72)
    results = analysis.agent_results or {}
    result = results.get(f"ORCHESTRATOR:technical:{hours}") or results.get("ORCHESTRATOR") or {}
    if (
        result.get("view_mode") == "technical"
        and result.get("window_hours") == hours
        and result.get("status") == "completed"
        and result.get("markdown")
    ):
        narrative = result["markdown"]
        sources = list(result.get("sources") or [])
    else:
        narrative = deterministic_summary(context, "ORCHESTRATOR", view_mode="technical")
        sources = list(context.get("sources") or [])
    if context.get("soy_satellite_criteria"):
        sources.append(
            {"document": SOY_SOURCE, "page_or_section": "Criterios satelitales por estado fenológico"}
        )
    sources.append(
        {"document": SOURCE, "page_or_section": "Estructura y anotaciones del modelo; ejemplos no observados"}
    )
    return narrative, sources


def documentary_support_images(context: dict) -> list[tuple[bytes, str]]:
    """Only the Word's illustrative soybean photos, scoped to its monitoring stage."""
    from pathlib import Path
    from zipfile import ZipFile

    from app.services.technical_references import stage_monitoring

    crop = (context.get("crop") or {}).get("code", "")
    stage = (context.get("phenology") or {}).get("stage_code")
    if not any(row["name"] == "Tizón de Cercospora" for row in stage_monitoring(crop, stage)):
        return []
    source = Path(__file__).parents[2] / "docs" / SOURCE
    if not source.is_file():
        return []
    with ZipFile(source) as archive:
        return [
            (
                archive.read(f"word/media/image{number}.png"),
                "Ejemplo documental de síntomas de Cercospora · "
                + SOURCE
                + ". No es una fotografía de esta parcela ni confirma su presencia.",
            )
            for number in (12, 13, 14)
        ]
