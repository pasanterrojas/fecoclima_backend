"""Annotated Word requests apply to current evidence, never the legacy examples."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

from pypdf import PdfReader
from test_client_sources_and_water import report_context
from test_spectral_field_visits import evidence

from app.services.consultation_model import technical_report_narrative
from app.services.plot_reporting import plot_pdf_bytes, render_plot_html


def test_model_reuses_only_the_selected_technical_explanation():
    context = report_context()
    context["selected_window_hours"] = 72
    analysis = SimpleNamespace(
        context=context,
        agent_results={
            "ORCHESTRATOR": {
                "view_mode": "producer",
                "window_hours": 72,
                "status": "completed",
                "markdown": "TEXTO PRODUCTOR",
            },
            "ORCHESTRATOR:technical:72": {
                "view_mode": "technical",
                "window_hours": 72,
                "status": "completed",
                "markdown": "CRITERIO TÉCNICO GUARDADO",
            },
        },
    )
    text, sources = technical_report_narrative(analysis)
    assert text == "CRITERIO TÉCNICO GUARDADO"
    assert any(".docx" in row["document"] for row in sources)
    analysis.agent_results.pop("ORCHESTRATOR:technical:72")
    text, _ = technical_report_narrative(analysis)
    assert "TEXTO PRODUCTOR" not in text
    assert text


def test_soil_reference_is_not_a_conversion_or_a_replacement_for_observation():
    context = report_context()
    station = {"station_id": "fixture", "values": {}, "units": {}}
    context["windows"] = {"72": {"stations": [station]}}
    station.setdefault("values", {})["soil_moisture_avg_pct"] = 115.846
    station.setdefault("units", {})["soil_moisture_avg_pct"] = "cb"
    original = deepcopy(context)
    html = render_plot_html(context, "Verifique el suelo.")
    assert "115.846" in html and "cb" in html
    assert "No se convierten automáticamente" in html
    assert "Arenoso (%)" in html
    assert "Período:" not in html
    assert context == original
    station["units"]["soil_moisture_avg_pct"] = "%"
    assert "Arenoso (%)" not in render_plot_html(context, "")


def test_maps_link_in_pdf_requires_valid_current_spatial_evidence():
    context = report_context()
    point_context = evidence()
    context.update(
        {key: point_context[key] for key in ("inspection_point", "soy_satellite_criteria", "satellite")}
    )
    context["plot"]["geojson"] = point_context["plot"]["geojson"]
    from test_soy_satellite_criteria import STAGES

    from app.services.phenology import calculate_stage

    today = datetime.now(UTC).date()
    planting = today - timedelta(days=20)
    context["reference_at"] = datetime.now(UTC).isoformat()
    context["plot"]["planting_date"] = planting.isoformat()
    context["phenology"] = calculate_stage(planting, today, STAGES)
    context["satellite"]["quality"] = {"quality_band": "PREFERRED"}
    context["satellite"]["indices"] = {"savi": 0.4}
    html = render_plot_html(context, "Revise la zona indicada.")
    assert "Abrir ubicación en Google Maps" in html
    pdf = plot_pdf_bytes(context, "Revise la zona indicada.")
    reader = PdfReader(BytesIO(pdf))
    assert any(
        "google.com/maps" in str(annotation.get_object().get("/A", {}))
        for page in reader.pages
        for annotation in page.get("/Annots", [])
    )
    context["satellite"]["data_is_stale"] = True
    context["satellite"]["captured_at"] = (datetime.now(UTC) - timedelta(days=46)).isoformat()
    context["inspection_point"]["captured_at"] = context["satellite"]["captured_at"]
    assert "Abrir ubicación en Google Maps" not in render_plot_html(context, "")


def test_reference_photos_from_legacy_word_are_not_parcel_observations():
    html = render_plot_html(
        report_context(),
        "",
        images=[
            {"url": "data:fixture-satellite", "caption": "ESCENA REAL", "kind": "satellite"},
            {"url": "data:fixture-field", "caption": "FOTO DE LA CONSULTA", "kind": "field"},
        ],
    )
    assert html.index("ESCENA REAL") < html.index("2. Identificación")
    assert html.index("FOTO DE LA CONSULTA") > html.index("3. Sugerencia")
    assert "image12.png" not in html


def test_word_reference_images_are_scoped_to_soybean_monitoring_stage():
    from app.services.consultation_model import documentary_support_images

    context = report_context()
    assert len(documentary_support_images(context)) == 3
    context["crop"]["code"] = "TRIGO"
    assert documentary_support_images(context) == []
    context["crop"]["code"] = "SOJA"
    context["phenology"]["stage_code"] = "VE"
    assert documentary_support_images(context) == []
