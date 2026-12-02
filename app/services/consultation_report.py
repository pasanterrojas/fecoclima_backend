"""Presentation data for the client's consultation model, from one saved analysis."""

from __future__ import annotations

import base64
import re
from html import escape
from io import BytesIO
from pathlib import Path

from app.services.technical_references import reference_manifest, stage_monitoring
from app.services.water_balance import water_summary

METRICS = [
    ("temperature_avg_c", "Temperatura media", "°C"),
    ("humidity_avg_pct", "Humedad relativa media", "%"),
    ("soil_temperature_avg_c", "Temperatura media del suelo", "°C"),
    ("soil_moisture_avg_pct", "Sensor de suelo (media)", ""),
    ("leaf_wetness_hours", "Mojado foliar según sensor configurado", "h"),
    ("rain_sum_mm", "Lluvia acumulada en la ventana exacta", "mm"),
    ("evapotranspiration_sum_mm", "Evapotranspiración acumulada en la ventana", "mm"),
]
STATUS = {"met": "Se cumple", "not_met": "No se cumple", "missing": "Sin medición compatible"}


def report_markdown_html(markdown: str) -> str:
    from markdown_it import MarkdownIt

    # Raw HTML and embedded images are disabled; images come only from vetted
    # consultation_assets. Markdown links use the parser's safe URL validator.
    parser = MarkdownIt('commonmark', {'html': False, 'breaks': True}).enable('table')
    parser.disable('image')
    return parser.render(markdown or '')


def water_chart_svg(balance: dict) -> str:
    from app.services.consultation_charts import water_figures

    return water_figures(balance)


def report_view(context: dict) -> dict:
    from markupsafe import Markup

    from app.services.parcel_decision_support import decision_support, producer_alert

    window = (context.get("windows") or {}).get(str(context.get("selected_window_hours", 72))) or {}
    names = {s["station_id"]: s["name"] for s in context.get("station_influences", [])}
    stations = []
    latest = {row.get("station_id"): row for row in context.get("raw_readings") or []}
    for station in window.get("stations", []):
        metrics = []
        for key, label, unit in METRICS:
            value = (station.get("values") or {}).get(key)
            raw_field = {
                "temperature_avg_c": "temperature_c",
                "humidity_avg_pct": "humidity_pct",
                "soil_temperature_avg_c": "soil_temperature_c",
                "soil_moisture_avg_pct": "soil_moisture_pct",
                "rain_sum_mm": "rain_mm",
                "evapotranspiration_sum_mm": "evapotranspiration_mm",
            }.get(key)
            stats = (station.get("statistics") or {}).get(raw_field, {})
            if key == "soil_moisture_avg_pct":
                unit = (station.get("units") or {}).get(key, "unidad no confirmada")
            if key == "soil_moisture_avg_pct" and unit == "cb":
                label = "Tensión del agua en el suelo (media)"
            metrics.append(
                {
                    "label": label,
                    "value": value if value is not None else "No reportado",
                    "unit": unit,
                    "minimum": stats.get("minimum"),
                    "maximum": stats.get("maximum"),
                    "mean": stats.get("mean", value if key not in {"rain_sum_mm", "evapotranspiration_sum_mm", "leaf_wetness_hours"} else None),
                    "accumulated": value if key in {"rain_sum_mm", "evapotranspiration_sum_mm", "leaf_wetness_hours"} else None,
                }
            )
        modes = (latest.get(station.get("station_id")) or {}).get('water_aggregation') or next((row.get('water_aggregation') or {} for row in (context.get('water_balance') or {}).get('stations', []) if str(row.get('station_id')) == str(station.get('station_id'))), {})
        for metric, (key, _, _) in zip(metrics, METRICS):
            channel = {'rain_sum_mm':'rain_mm', 'evapotranspiration_sum_mm':'evapotranspiration_mm'}.get(key)
            if channel and modes.get(channel) not in {'daily_counter', 'interval_sum'}:
                metric['accumulated'] = None
        alert = station.get("alert") or {}
        raw_row = latest.get(station.get("station_id")) or {}
        reading = raw_row.get('reading') or {}
        observed_metrics = [
            {'label':label,'value':reading.get(key),'unit':unit}
            for key,label,unit in [('temperature_c','Temperatura ambiente','°C'), ('humidity_pct','Humedad relativa','%'),
                ('rain_mm','Canal de lluvia de la última muestra','mm'), ('soil_moisture_pct','Sensor de suelo',(raw_row.get('sensor_units') or {}).get('soil_moisture_pct','unidad sin confirmar')),
                ('soil_temperature_c','Temperatura del suelo','°C'), ('wind_speed_ms','Viento','m/s'), ('wind_gust_ms','Ráfaga','m/s')]
        ]
        stations.append(
            {
                "name": names.get(station.get("station_id"), "Estación"),
                "latest_metrics": observed_metrics,
                "latest_observation_at": reading.get("sampled_at"),
                "from": station.get("from", ""),
                "to": station.get("to", ""),
                "samples": station.get("samples", 0),
                "status": alert.get("level_label")
                or {
                    "EVALUACION_PARCIAL": "Evaluación parcial",
                    "GRAVE": "Grave",
                    "MODERADA": "Moderada",
                    "NINGUNA": "Sin alerta",
                }.get(alert.get("level"), "Sin clasificación"),
                "metrics": metrics,
                "coverage": station.get("completeness_pct"),
                "stale": station.get("stale"),
                "latest_at": station.get("latest_at"),
                "soil_tension": (latest.get(station.get("station_id")) or {}).get("soil_tension"),
                "sensor_leaf_mean": (station.get("statistics") or {}).get("leaf_sensor_value", {}).get("mean"),
                "soil_sampled_at": ((latest.get(station.get("station_id")) or {}).get("soil_tension") or {}).get("sampled_at") or ((latest.get(station.get("station_id")) or {}).get("reading") or {}).get(
                    "sampled_at"
                ),
                "explanation": alert.get("simple_explanation", ""),
                "rain_source": ((latest.get(station.get("station_id")) or {}).get("reading") or {}).get("source_reference") or "Fuente no registrada en esta captura",
                "rain_mode": ((latest.get(station.get("station_id")) or {}).get("water_aggregation") or next((row.get("water_aggregation") or {} for row in (context.get("water_balance") or {}).get("stations", []) if str(row.get("station_id")) == str(station.get("station_id"))), {})).get("rain_mm", "unconfirmed"),
                "quality": station.get("quality") or {},
                "diseases": alert.get("diseases") or [],
                "conditions": [
                    {**c, "status": STATUS.get(c.get("status"), c.get("status"))}
                    for c in alert.get("conditions", [])
                ],
            }
        )
    from app.services.consultation_model import SOIL_REFERENCE
    from app.services.consultation_model import SOURCE as MODEL_SOURCE
    from app.services.parcel_guidance import field_review_candidate
    from app.services.soy_satellite_criteria import enrich_soy_context, soy_satellite_summary

    reviewed = enrich_soy_context(context)
    candidate = field_review_candidate(reviewed)
    # An isolated legacy NDVI minimum does not automatically justify a visit.
    visit = (
        candidate
        if candidate and candidate.get("spectral_neighborhood") and candidate.get("field_checks")
        else None
    )
    water = context.get("water_balance") or {}
    code = (context.get("crop") or {}).get("code", "")
    sources = list(context.get("sources") or [])
    sources += [
        {"document": d["document"], "page_or_section": "Referencia revisada · SHA-256 " + d["sha256"]}
        for d in reference_manifest(code)
    ]
    # Surface only documented symptoms/inspection, not a treatment table.
    guidance = (
        context.get("documentary_monitoring")
        or stage_monitoring(code, context.get("phenology", {}).get("stage_code"))
    )
    guidance_html = []
    for guide in guidance:
        symptoms = "".join("<li>" + report_markdown_html(re.sub(r"^\s*[-*•]\s*", "", text)) + "</li>" for text in guide.get("symptoms", []))
        inspection = "".join("<li>" + report_markdown_html(re.sub(r"^\s*[-*•]\s*", "", text)) + "</li>" for text in guide.get("inspection", []))
        guidance_html.append(
            "<h3>"
            + escape(guide["name"])
            + " · referencia para verificar</h3><h4>Síntomas descritos</h4><ul>"
            + symptoms
            + "</ul><h4>Inspección en campo</h4><ul>"
            + inspection
            + "</ul><small>"
            + escape(guide["document"] + " · " + guide["page_or_section"])
            + "</small>"
        )
    from app.services.consultation_charts import forecast_figure, phenology_figure, soil_tension_figure, parcel_map_figure

    # Keep source references unique while preserving their original order.
    unique_sources = []
    seen = set()
    for source in sources:
        key = (source.get("document"), source.get("page_or_section"))
        if key not in seen:
            seen.add(key)
            unique_sources.append(source)
    return {
        "phenology_chart": Markup(phenology_figure(water)),
        "soil_tension_chart": Markup(soil_tension_figure(context)),
        "parcel_map_chart": Markup(parcel_map_figure(context)),
        "report_actions_html": [Markup(report_markdown_html(re.sub(r"^\s*[-*•]\s*", "", item))) for item in decision_support(context)["actions"]],
        "forecast_chart": Markup(forecast_figure(context.get("forecast") or {})),
        "report_alert": producer_alert(context),
        "report_actions": decision_support(context)["actions"],
        "report_stations": stations,
        "soil_reference": SOIL_REFERENCE,
        "model_source": MODEL_SOURCE,
        "has_soil_tension": any(
            metric["unit"] in {"cb", "cB", "kPa"} for row in stations for metric in row["metrics"]
        ) or any(row.get("soil_tension") for row in context.get("raw_readings") or []),
        "satellite_criteria": soy_satellite_summary(reviewed.get("soy_satellite_criteria"), technical=True),
        "report_field_visit": visit,
        "water_text": Markup(report_markdown_html(water_summary(water))) if water else "",
        "water_chart": Markup(water_chart_svg(water)),
        "report_sources": unique_sources,
        "field_guidance": Markup("".join(guidance_html)),
    }


async def consultation_assets(db, analysis) -> tuple[list[dict], dict[str, bytes], list[dict]]:
    from PIL import Image, ImageOps
    from sqlalchemy import select

    from app.core.config import settings
    from app.db.models import PlotConversation, SatelliteObservation
    from app.services.satellite import local_satellite_image_path, local_satellite_index_image_path

    images, resources, messages = [], {}, []
    paths = []
    scene = analysis.context.get("satellite") or {}
    if scene.get("id"):
        from uuid import UUID

        observation = await db.get(SatelliteObservation, UUID(scene["id"]))
        if observation:
            path = local_satellite_image_path(observation)
            if path:
                paths.append(
                    (
                        path,
                        "Imagen de la escena seleccionada · " + str(scene.get("captured_at", "")),
                        "satellite",
                    )
                )
            ndvi_path = local_satellite_index_image_path(observation, "ndvi")
            if ndvi_path:
                paths.append(
                    (
                        ndvi_path,
                        "NDVI de la escena seleccionada · "
                        + str(scene.get("captured_at", ""))
                        + ". Colores orientativos; no confirman daño.",
                        "satellite",
                    )
                )
    conversations = (
        await db.scalars(
            select(PlotConversation)
            .where(PlotConversation.analysis_id == analysis.id)
            .order_by(PlotConversation.created_at)
        )
    ).all()
    root = (settings.storage_path / "plot-chat" / str(analysis.id)).resolve()
    for conversation in conversations:
        for message in conversation.messages or []:
            messages.append(
                {
                    "role": "Productor" if message.get("role") == "user" else "Asistente",
                    "content": str(message.get("content") or ""),
                }
            )
            for image in message.get("images") or []:
                candidate = Path(image.get("storage_path") or "").resolve()
                if candidate.is_relative_to(root) and candidate.is_file():
                    paths.append(
                        (candidate, "Fotografía adjunta a esta consulta; no confirma diagnóstico.", "field")
                    )
    for path, caption, kind in paths:
        try:
            if path.stat().st_size > 8 * 1024 * 1024:
                continue
            with Image.open(path) as source:
                if source.width * source.height > 30_000_000:
                    continue
                prepared = ImageOps.exif_transpose(source).convert("RGB")
                prepared.thumbnail((1100, 1100))
                output = BytesIO()
                prepared.save(output, format="JPEG", quality=82)
            content = output.getvalue()
            url = "data:image/jpeg;base64," + base64.b64encode(content).decode("ascii")
            resources[url] = content
            images.append({"url": url, "caption": caption, "kind": kind})
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    from app.services.consultation_model import documentary_support_images

    for content, caption in documentary_support_images(analysis.context):
        with Image.open(BytesIO(content)) as source:
            prepared = source.convert("RGB")
            prepared.thumbnail((1100, 1100))
            output = BytesIO()
            prepared.save(output, format="JPEG", quality=82)
        content = output.getvalue()
        url = "data:image/jpeg;base64," + base64.b64encode(content).decode("ascii")
        resources[url] = content
        images.append({"url": url, "caption": caption, "kind": "reference"})
    return images, resources, messages
