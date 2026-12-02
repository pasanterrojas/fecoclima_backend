from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import ValidationError
from test_client_sources_and_water import report_context

from app.schemas.plots import ReportPeriodPayload
from app.services.consultation_report import report_markdown_html
from app.services.plot_reporting import render_plot_html
from app.services.report_period import general_period_context


def test_markdown_preserves_structure_and_escapes_untrusted_html():
    rendered = report_markdown_html('## Conclusión\n\n**Prioridad**\n\n1. Revisar\n2. Registrar\n\n| Variable | Valor |\n|---|---|\n| Lluvia | 0 |\n\n<script>alert(1)</script>\n\n[Enlace](javascript:alert(1))\n\n![imagen](https://external.invalid/image.jpg)')
    for tag in ['<h2>Conclusión</h2>', '<strong>Prioridad</strong>', '<ol>', '<table>']:
        assert tag in rendered
    assert '<script>' not in rendered and '<img' not in rendered and 'href="javascript:' not in rendered


def test_full_report_includes_requested_panels_and_untruncated_markdown():
    context = report_context()
    context['phenology']['timeline'] = [{'code':'R3','name':'Inicio de vainas','estimated_start_date':'2026-11-30','estimated_end_date':'2026-12-20'}]
    html = render_plot_html(context, '## Conclusión\n\n**Acción prioritaria**\n\n- Revisar raíces\n\n' + 'Evidencia completa. ' * 200)
    for label in ['Calendario fenológico', 'Agua requerida', 'Fuentes y trazabilidad', '<strong>Acción prioritaria</strong>', '<li>Revisar raíces</li>']:
        assert label in html
    assert 'Continúa en la plataforma' not in html
    assert html.count('Evidencia completa.') == 200


def test_general_period_requires_both_ordered_dates_and_a_bounded_range():
    assert ReportPeriodPayload().start_date is None
    for payload in [{'start_date':'2026-01-01'}, {'start_date':'2026-12-01','end_date':'2026-11-01'}, {'start_date':'2020-01-01','end_date':'2026-01-01'}]:
        with pytest.raises(ValidationError):
            ReportPeriodPayload(**payload)


async def test_general_period_keeps_daily_counters_from_being_double_counted():
    sid = uuid4()
    station = SimpleNamespace(id=sid,name='Estación de prueba',timezone='America/Asuncion',expected_interval_minutes=60,
                              integration_config={'water_aggregation':{'rain_mm':'daily_counter'}},external_guid=None,leaf_sensor_config={})
    def reading(hour):
        return SimpleNamespace(sampled_at=datetime(2026,11,1,hour,tzinfo=UTC),temperature_c=20,humidity_pct=80,
                               rain_mm=5,soil_temperature_c=22,soil_moisture_pct=50,leaf_sensor_value=0,
                               solar_wm2=None,evapotranspiration_mm=None)
    result = SimpleNamespace(all=lambda:[reading(8),reading(9)])
    db=SimpleNamespace(get=AsyncMock(return_value=station),scalars=AsyncMock(return_value=result))
    context={'timezone':'America/Asuncion','station_influences':[{'station_id':str(sid)}]}
    report=await general_period_context(db,context,{'start_date':'2026-11-01','end_date':'2026-11-01'})
    rain=next(row for row in report['stations'][0]['metrics'] if row['label']=='Lluvia acumulada')
    assert rain['value']==5
    assert report['stations'][0]['samples']==2
    et=next(row for row in report['stations'][0]['metrics'] if row['label']=='Evapotranspiración acumulada')
    assert et['value'] is None
