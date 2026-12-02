"""Sandboxed HTML templates rendered to PDF with external resource access disabled."""

from __future__ import annotations

from typing import Any
from pathlib import Path

from jinja2 import StrictUndefined, Undefined
from jinja2.sandbox import ImmutableSandboxedEnvironment

EXECUTIVE_TEMPLATE = (Path(__file__).parents[1] / 'templates' / 'consultation_report_executive.html').read_text()

DEFAULT_TEMPLATE = (Path(__file__).parents[1] / 'templates' / 'consultation_report.html').read_text()


def render_plot_html(context: dict[str, Any], narrative: str, template: str | None = None,
                     *, images: list | None = None, messages: list | None = None) -> str:
    env = ImmutableSandboxedEnvironment(autoescape=True, undefined=StrictUndefined)
    # Templates may arrange already-calculated values, never calculate them.
    env.globals.clear()
    env.filters = {
        key: value
        for key, value in env.filters.items()
        if key in {"escape", "e", "default", "d", "replace", "title", "capitalize", "lower", "upper", "join"}
    }
    from app.services.report_dates import report_date
    from app.core.config import settings
    report_timezone = context.get('timezone') or settings.prediction_timezone
    env.filters['report_date'] = lambda value: report_date(value, report_timezone)
    env.filters['observed'] = lambda value: 'No disponible' if value is None or isinstance(value, Undefined) else value
    from markupsafe import Markup
    from app.services.consultation_report import report_markdown_html
    env.filters['markdown'] = lambda value: Markup(report_markdown_html(value))
    source = template or DEFAULT_TEMPLATE
    tree = env.parse(source)
    from jinja2 import nodes

    forbidden = (nodes.Add, nodes.Sub, nodes.Mul, nodes.Div, nodes.FloorDiv, nodes.Mod, nodes.Pow)
    if any(isinstance(node, forbidden) for node in tree.find_all(nodes.Expr)):
        raise ValueError("La plantilla solo puede presentar resultados; calcule en Python")
    from app.services.consultation_report import report_view
    from app.services.executive_report import executive_view
    view = report_view(context)
    executive = executive_view(context, narrative, view, images or [])
    logos, _ = branding_assets()
    return env.from_string(source).render(
        context=context, narrative=narrative, narrative_html=Markup(report_markdown_html(narrative)),
        **view, **executive, report_logos=logos, report_timezone=report_timezone,
        report_images=images or [], consultation_messages=messages or [],
    )


def branding_assets():
    """Only bundled, trusted logos are readable by the PDF renderer."""
    import base64
    logos, resources = [], {}
    root = Path(__file__).parents[1] / 'templates' / 'branding'
    for name, stem in [('FECOPROD', 'fecoprod'), ('IICA', 'iica')]:
        for extension, mime in [('png', 'image/png'), ('jpg', 'image/jpeg'), ('svg', 'image/svg+xml')]:
            path = root / f'{stem}.{extension}'
            if path.is_file():
                content = path.read_bytes()
                url = f'data:{mime};base64,' + base64.b64encode(content).decode('ascii')
                logos.append({'name': name, 'url': url})
                resources[url] = {'string': content, 'mime_type': mime}
                break
    return logos, resources


def blocked_resource(url: str, *args, **kwargs):
    raise ValueError("Los PDF no permiten cargar recursos externos o archivos locales")


def plot_pdf_bytes(context: dict, narrative: str, template: str | None = None,
                   *, images: list | None = None, resources: dict | None = None, messages: list | None = None) -> bytes:
    from weasyprint import HTML

    _, branding = branding_assets()
    def fetch_resource(url, *args, **kwargs):
        if url in branding:
            return branding[url]
        if url in (resources or {}):
            return {'string': resources[url], 'mime_type': 'image/jpeg'}
        return blocked_resource(url, *args, **kwargs)
    html = HTML(
        string=render_plot_html(context, narrative, template or EXECUTIVE_TEMPLATE, images=images, messages=messages),
        url_fetcher=fetch_resource,
    )
    from weasyprint import CSS
    document = html.render()
    if len(document.pages) <= 10:
        return document.write_pdf()
    if not template:
        # Fit by tightening spacing, keeping readable type and all priority figures.
        compact = CSS(string='body{font-size:9pt!important;line-height:1.28!important}p,li{margin:4px 0!important}h2{margin-bottom:8px!important}td,th{padding:4px 5px!important}.chart svg,svg{max-height:55mm!important}.map svg{max-height:42mm!important}.photos img{max-height:42mm!important}')
        document = html.render(stylesheets=[compact])
        if len(document.pages) <= 10:
            return document.write_pdf()
        # An unusually long narrative yields to the requested tables and imagery.
        from app.services.executive_report import short_markdown
        limited = {**context, 'documentary_monitoring': []}
        html = HTML(string=render_plot_html(limited, short_markdown(narrative, 1500), EXECUTIVE_TEMPLATE, images=images, messages=messages), url_fetcher=fetch_resource)
        document = html.render(stylesheets=[compact])
        if len(document.pages) <= 10:
            return document.write_pdf()
    raise ValueError('El informe ejecutivo supera diez páginas; revise el volumen de los cuadros.')


async def generate_plot_report(db, report_id, *, client_model: bool = False, general_period: dict | None = None) -> dict:
    import asyncio
    from uuid import UUID

    from app.core.config import settings
    from app.db.models import PlotAnalysis, PlotReport
    from app.services.agent_runtime import select_agent_version
    from app.services.plot_agents import interpret_plot

    report = await db.get(PlotReport, report_id)
    if not report:
        raise ValueError("Informe no encontrado")
    analysis = await db.get(PlotAnalysis, report.analysis_id)
    report.status = "RUNNING"
    await db.commit()
    try:
        if client_model:
            from app.services.consultation_model import technical_report_narrative
            narrative, sources = technical_report_narrative(analysis)
            result = {"markdown": narrative, "sources": sources}
            template = None
        else:
            result = await interpret_plot(
                db, analysis, "PDF_REPORT", view_mode="technical",
                window_hours=analysis.context.get("selected_window_hours", 72)
            )
            _, version = await select_agent_version(db, UUID(analysis.context["crop"]["id"]), "PDF_REPORT")
            template = version.html_template if version else None
        from app.services.consultation_report import consultation_assets
        images, resources, messages = await consultation_assets(db, analysis)
        report_context = {**analysis.context, "sources": result["sources"]}
        sections = []
        hours = analysis.context.get('selected_window_hours', 72)
        for purpose, title in [('RAG_CROP','Documentos y riesgos del cultivo'), ('SATELLITE_ANALYSIS','Interpretación satelital'), ('PHENOLOGY_ANALYSIS','Interpretación de fenología y agua'), ('WEATHER_ANALYSIS','Interpretación del pronóstico'), ('FORECAST_ANALYSIS','Preparación para los próximos días')]:
            item = (analysis.agent_results or {}).get(f'{purpose}:technical:{hours}') or (analysis.agent_results or {}).get(purpose) or {}
            if item.get('markdown') and item.get('window_hours') == hours and item.get('view_mode') == 'technical':
                sections.append({'title':title,'markdown':item['markdown'],'status':item.get('status')})
                report_context['sources'] = [*report_context['sources'], *(item.get('sources') or [])]
        report_context['report_agent_sections'] = sections
        if general_period:
            from app.services.report_period import general_period_context
            report_context['general_period'] = await general_period_context(db, analysis.context, general_period)
        pdf = await asyncio.to_thread(
            plot_pdf_bytes, report_context, result["markdown"], template,
            images=images, resources=resources, messages=messages,
        )
        folder = settings.storage_path / "reports" / "plots"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{report.id}.pdf"
        path.write_bytes(pdf)
        report.storage_path, report.status, report.error = str(path), "COMPLETED", None
        await db.commit()
        return {"report_id": str(report.id), "size_bytes": len(pdf)}
    except Exception:
        await db.rollback()
        report = await db.get(PlotReport, report_id)
        report.status, report.error = (
            "FAILED",
            "No se pudo generar el PDF; revise la plantilla y las dependencias",
        )
        await db.commit()
        raise
