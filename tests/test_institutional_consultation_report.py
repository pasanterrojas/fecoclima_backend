"""Institutional PDF preserves observed units, missing data and saved evidence."""

from copy import deepcopy
from io import BytesIO

from pypdf import PdfReader
from test_client_sources_and_water import report_context

from app.services.consultation_charts import forecast_figure, water_figures
from app.services.plot_reporting import plot_pdf_bytes, render_plot_html


def test_charts_omit_unavailable_series_and_keep_zero_measurements():
    assert forecast_figure({"days": [{"date": "2026-11-30", "precipitation_mm": None}]}) == ""
    assert water_figures({"stations": [{"name": "Sin sensor", "days": [{"date": "2026-11-30"}]}]}) == ""
    chart = water_figures(
        {
            "stations": [
                {
                    "name": "Estación <Norte>",
                    "days": [
                        {"date": "2026-11-28", "rain_mm": 0},
                        {"date": "2026-11-29", "rain_mm": None},
                        {"date": "2026-11-30", "rain_mm": 5},
                    ],
                }
            ]
        }
    )
    assert "Lluvia registrada" in chart
    assert "Demanda orientativa" not in chart
    assert "ET registrada" not in chart
    assert "&lt;Norte&gt;" in chart
    assert "mm/día" in chart


def test_institutional_pdf_contains_station_quality_soil_and_forecast_without_mutation():
    context = report_context()
    context["station_influences"] = [{"station_id": "station", "name": "Raul Peña"}]
    context["windows"] = {
        "72": {
            "stations": [
                {
                    "station_id": "station",
                    "values": {"soil_moisture_avg_pct": 68},
                    "units": {"soil_moisture_avg_pct": "cb"},
                    "completeness_pct": 50,
                    "stale": True,
                    "latest_at": "2026-11-29T10:00:00+00:00",
                }
            ]
        }
    }
    context["forecast"]["days"] = [
        {"date": "2026-12-01", "temperature_min_c": 20, "temperature_max_c": 27, "precipitation_mm": 0},
        {"date": "2026-12-02", "temperature_min_c": None, "temperature_max_c": 28, "precipitation_mm": 25.4},
    ]
    original = deepcopy(context)
    html = render_plot_html(context, "Interpretación técnica de prueba.")
    assert "Tensión del agua en el suelo (media)" in html
    assert "lecturas atrasadas" in html
    assert "Cobertura de lecturas: 50 %" in html
    assert "Máxima prevista" in html
    assert "No disponible" in html
    pdf = plot_pdf_bytes(context, "Interpretación técnica de prueba.")
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    for expected in [
        "FECOPROD",
        "IICA",
        "1. Evidencia meteorológica",
        "5. Conclusión",
        "Decisiones prioritarias",
        "Raul Peña",
        "68",
        "cb",
        "Máxima prevista",
        "pronóstico, no medición",
    ]:
        assert expected in text
    assert context == original
