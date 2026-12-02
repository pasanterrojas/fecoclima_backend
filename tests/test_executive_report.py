from io import BytesIO
from pypdf import PdfReader
from test_compact_consultation_report import chart_context
from app.services.plot_reporting import plot_pdf_bytes
from app.services.executive_report import short_markdown


def test_executive_report_with_historical_period_keeps_requested_panels_under_ten_pages():
    context = chart_context()
    context['phenology']['timeline'] = [dict(code=f'R{i}',name='Etapa de referencia',estimated_start_date='2026-11-01',estimated_end_date='2026-11-07') for i in range(12)]
    context['general_period'] = dict(start='2026-11-01',end='2026-11-30',timezone='America/Asuncion',stations=[dict(name='Estación Norte',samples=4000,rain_mode='daily_counter',metrics=[dict(label='Lluvia acumulada',value=40,unit='mm')])])
    context['sources']=[dict(document=f'Fuente {i}',page_or_section='Sección revisada '*20) for i in range(40)]
    narrative='## Conclusión\n\n**Verificar en campo** antes de decidir.\n\n' + 'Detalle repetido. '*2000
    reader=PdfReader(BytesIO(plot_pdf_bytes(context,narrative)))
    assert len(reader.pages)<=10
    text=' '.join(' '.join(p.extract_text() for p in reader.pages).split())
    for label in ['Decisiones prioritarias','Evidencia meteorológica','Fenología y calendario','Lluvias y disponibilidad','Suelo e imágenes','Conclusión y acciones','Pronóstico y preparación','Período histórico solicitado','Fuentes y limitaciones','68 cb']:
        assert label in text
    assert '**Verificar' not in text


def test_markdown_summary_keeps_whole_paragraphs_and_does_not_inflate_sentences():
    text=short_markdown('## Conclusión\n\nUn párrafo completo.\n\n'+'detalle '*200,100)
    assert text=='## Conclusión\n\nUn párrafo completo.'
    single=short_markdown('Una oración. '*100,100)
    assert '\n\n' not in single
