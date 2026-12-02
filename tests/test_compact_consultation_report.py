"""Complete report keeps Markdown and saved evidence without a page cap."""
from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader
from test_client_sources_and_water import report_context

from app.services.consultation_charts import phenology_figure, soil_tension_figure
from app.services.plot_reporting import branding_assets, plot_pdf_bytes
from app.services.soil_tension import soil_tension


def chart_context():
    context = report_context()
    context['raw_readings'] = [{'name': 'Estación Norte', 'soil_tension': soil_tension(68, 'cb')}]
    context['water_balance'] = {'stations': [{
        'name': 'Estación Norte', 'compared_days': 2, 'closed_days': 3,
        'rain_compared_mm': 5, 'required_compared_mm': 12,
        'days': [{'date': '2026-10-08', 'rain_mm': 0, 'required_mm': 6},
                 {'date': '2026-10-09', 'rain_mm': 5, 'required_mm': 6}],
        'stage_totals': [{'stage_code': 'R5', 'rain_compared_mm': 5, 'required_compared_mm': 12}],
    }]}
    return context


def test_executive_report_prioritizes_advice_and_keeps_figures_without_mutating_evidence():
    context = chart_context()
    original = deepcopy(context)
    narrative = '## Recomendación\nVerificar el cultivo y las mediciones.\n\n' * 100 + '\nÚLTIMA RECOMENDACIÓN COMPLETA'
    reader = PdfReader(BytesIO(plot_pdf_bytes(context, narrative, messages=[{'role': 'Productor', 'content': 'Observación final del productor.'}])))
    assert 1 <= len(reader.pages) <= 10
    text = ' '.join(' '.join(page.extract_text() for page in reader.pages).split())
    for label in ['Lluvia registrada', 'Demanda orientativa', 'Lluvias y fenología', '68 cb']:
        assert label in text
    assert 'ÚLTIMA RECOMENDACIÓN COMPLETA' not in text
    assert context == original
    assert all('Página' in page.extract_text() for page in reader.pages)


def test_soil_tension_is_not_invented_from_percentages():
    assert soil_tension_figure({'raw_readings': [{'soil_tension': {'value': 68, 'unit': '%'}}]}) == ''
    assert phenology_figure({'stations': []}) == ''


def test_custom_templates_can_flow_beyond_five_pages():
    pdf = plot_pdf_bytes({}, '', '<style>div{break-after:page}</style>' + '<div>Página</div>' * 6)
    assert len(PdfReader(BytesIO(pdf)).pages) == 6


def test_bundled_branding_has_explicit_image_types():
    logos, resources = branding_assets()
    assert {logo['name'] for logo in logos} == {'IICA', 'FECOPROD'}
    assert all(resources[logo['url']]['mime_type'].startswith('image/') for logo in logos)


def test_satellite_attachments_and_full_priorities_remain_in_complete_report(monkeypatch):
    import base64
    from PIL import Image
    from app.services import parcel_decision_support

    monkeypatch.setattr(parcel_decision_support, 'decision_support', lambda context: {
        'actions': ['Revise el cultivo y confirme en campo las condiciones observadas. ' * 5] * 5,
    })
    buffer = BytesIO()
    Image.new('RGB', (1100, 1100), '#aacccc').save(buffer, format='JPEG')
    content = buffer.getvalue()
    url = 'data:image/jpeg;base64,' + base64.b64encode(content).decode()
    images = [{'kind': 'satellite', 'url': url, 'caption': 'Imagen de la escena seleccionada y sus índices; confirmar en campo.'}] * 2
    reader = PdfReader(BytesIO(plot_pdf_bytes(chart_context(), 'Revisar el cultivo. ' * 200,
                                            images=images, resources={url: content})))
    text = '\n'.join(page.extract_text() for page in reader.pages)
    assert 'Imagen de la escena' in text
    assert 'Evidencia meteorológica' in text
