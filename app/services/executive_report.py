"""Prioritized presentation of saved evidence for an executive PDF."""
import re


def short_markdown(text, limit=2600):
    """Keep whole Markdown paragraphs; omit repeated detail rather than break markup."""
    blocks = re.split(r'\n\s*\n', str(text or '').strip())
    kept, size = [], 0
    for block in blocks:
        if size + len(block) > limit:
            break
        kept.append(block)
        size += len(block) + 2
    if not kept and blocks:
        # Long single paragraphs: end on a complete sentence and remove emphasis
        # delimiters so no incomplete Markdown formatting reaches the PDF.
        plain = re.sub(r'[*_`]', '', blocks[0])
        sentences = re.split(r'(?<=[.!?])\s+', plain)
        for sentence in sentences:
            if size + len(sentence) > limit:
                break
            kept.append(sentence); size += len(sentence) + 1
        return ' '.join(kept) or 'Consulte la orientación detallada de este módulo en la plataforma.'
    return '\n\n'.join(kept)


def executive_view(context, narrative, view, images):
    stations = sorted(view['report_stations'], key=lambda row: row.get('coverage') or 0, reverse=True)
    unique_sources = {}
    for source in view['report_sources']:
        name = str(source.get('document') or '')
        unique_sources.setdefault(name, [])
        section = str(source.get('page_or_section') or '')
        if section not in unique_sources[name]:
            unique_sources[name].append(section)
    guides = context.get('documentary_monitoring') or []
    from markupsafe import Markup
    from app.services.consultation_charts import water_figures, phenology_figure
    water = {**(context.get('water_balance') or {}), 'stations':(context.get('water_balance') or {}).get('stations',[])[:1]}
    return {
        'executive_stations': stations[:1],
        'executive_water_chart': Markup(water_figures(water)),
        'executive_phenology_chart': Markup(phenology_figure(water)),
        'executive_general_stations': (context.get('general_period') or {}).get('stations',[])[:1],
        'other_station_count': max(0, len(stations)-1),
        'executive_actions': [short_markdown(item, 240) for item in view['report_actions'][:4]],
        'executive_narrative': short_markdown(narrative),
        'executive_guides': [{'name':g.get('name','Verificación en campo'),
            'symptoms':g.get('symptoms',[])[:2], 'inspection':[short_markdown(item, 240) for item in g.get('inspection',[])[:2]]} for g in guides[:2]],
        'executive_sources': [{'document':name, 'sections':'; '.join(sections[:3])[:220]} for name,sections in list(unique_sources.items())[:10]],
        'executive_satellite_images': [image for image in images if image.get('kind')=='satellite'][:2],
        'executive_support_images': [image for image in images if image.get('kind') in {'field','reference'}][:3],
        'executive_limitations': list(context.get('limitations') or [])[:4],
        'executive_water_stations': (context.get('water_balance') or {}).get('stations',[])[:1],
    }
