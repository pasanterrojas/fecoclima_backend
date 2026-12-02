"""Figures from saved evidence only; missing observations remain gaps."""

from io import StringIO
from math import isfinite
from threading import RLock

from matplotlib import rc_context
from matplotlib.figure import Figure

_LOCK = RLock()


def numeric(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _svg(figure):
    buffer = StringIO()
    figure.savefig(buffer, format="svg", bbox_inches="tight", facecolor="white")
    source = buffer.getvalue()
    return source[source.index("<svg") :]


def water_figures(balance):
    figures = []
    # Matplotlib's configuration is process-global; PDF workers may use threads.
    with _LOCK, rc_context({"svg.fonttype": "none", "font.size": 9}):
        for station in balance.get("stations") or []:
            days = station.get("days") or []
            if not days:
                continue
            figure = Figure(figsize=(7, 2.8), layout="constrained")
            axes = figure.subplots()
            plotted = False
            for key, label, color in [
                ("required_mm", "Demanda orientativa", "#b67700"),
                ("rain_mm", "Lluvia registrada", "#1674ae"),
                ("et_mm", "ET registrada", "#92549c"),
            ]:
                values = [numeric(day.get(key)) for day in days]
                if not any(value is not None for value in values):
                    continue
                plotted = True
                axes.plot(
                    range(len(days)),
                    [v if v is not None else float("nan") for v in values],
                    label=label,
                    color=color,
                    linewidth=1.6,
                    marker=".",
                    markersize=3,
                )
            if not plotted:
                continue
            ticks = sorted({0, len(days) // 2, len(days) - 1})
            axes.set_xticks(ticks, [str(days[i].get("date", "")) for i in ticks])
            axes.set_ylabel("mm/día")
            axes.set_ylim(bottom=0)
            axes.set_title(str(station.get("name") or "Estación"), loc="left", fontweight="bold")
            axes.grid(axis="y", alpha=0.2)
            axes.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncols=3, fontsize=8)
            figures.append('<div class="chart">' + _svg(figure) + "</div>")
    return "".join(figures)


def forecast_figure(forecast):
    days = (forecast.get("days") or [])[:3]
    if not days:
        return ""
    with _LOCK, rc_context({"svg.fonttype": "none", "font.size": 9}):
        figure = Figure(figsize=(7, 2.6), layout="constrained")
        axes = figure.subplots()
        plotted = False
        for key, label, color in [
            ("temperature_min_c", "Mínima prevista", "#1674ae"),
            ("temperature_max_c", "Máxima prevista", "#b65a30"),
        ]:
            values = [numeric(day.get(key)) for day in days]
            if any(value is not None for value in values):
                plotted = True
                axes.plot(
                    range(len(days)),
                    [v if v is not None else float("nan") for v in values],
                    marker="o",
                    label=label,
                    color=color,
                )
        axes.set_ylabel("Temperatura (°C)")
        rain = [(i, numeric(day.get("precipitation_mm"))) for i, day in enumerate(days)]
        rain = [(i, value) for i, value in rain if value is not None]
        if rain:
            plotted = True
            right = axes.twinx()
            right.bar([i for i, _ in rain], [v for _, v in rain], width=0.35, alpha=0.2, color="#1674ae")
            right.set_ylabel("Lluvia prevista (mm)")
            right.set_ylim(bottom=0)
        if not plotted:
            return ""
        axes.set_xticks(range(len(days)), [str(day.get("date", "")) for day in days])
        axes.set_title("Próximos tres días · pronóstico, no medición", loc="left", fontweight="bold")
        axes.grid(axis="y", alpha=0.2)
        handles, labels = axes.get_legend_handles_labels()
        if handles:
            axes.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncols=2, fontsize=8)
        return _svg(figure)


def phenology_figure(balance):
    """Compare rain and reference demand over the same observed days per stage."""
    with _LOCK, rc_context({"svg.fonttype": "none", "font.size": 8}):
        figure = Figure(figsize=(7, 2.5), layout="constrained")
        axes = figure.subplots()
        labels, rain, required = [], [], []
        for station in balance.get('stations') or []:
            for stage in station.get('stage_totals') or []:
                labels.append(f"{station.get('name', 'Estación')}\n{stage.get('stage_code', '')}")
                rain.append(numeric(stage.get('rain_compared_mm')))
                required.append(numeric(stage.get('required_compared_mm')))
        if not any(v is not None for v in rain + required):
            return ''
        for values, offset, label, color in [(rain, -.18, 'Lluvia registrada', '#1674ae'),
                                              (required, .18, 'Demanda orientativa', '#b67700')]:
            points = [(i, v) for i, v in enumerate(values) if v is not None]
            axes.bar([i + offset for i, _ in points], [v for _, v in points], width=.36, label=label, color=color)
        axes.set_xticks(range(len(labels)), labels, fontsize=7)
        axes.set_ylabel('mm en días comparables')
        axes.set_title('Lluvias y fenología · comparación por etapa', loc='left', fontweight='bold')
        axes.grid(axis='y', alpha=.2)
        axes.legend(fontsize=7)
        return _svg(figure)


def soil_tension_figure(context):
    """Show saved centibar readings on the same reference scale as the app."""
    from app.services.soil_tension import BANDS, soil_tension

    rows = []
    for row in context.get('raw_readings') or []:
        tension = row.get('soil_tension') or {}
        valid = soil_tension(numeric(tension.get('value')), tension.get('unit'))
        if valid:
            rows.append((str(row.get('name') or row.get('station_id') or 'Estación'), valid['value']))
    if not rows:
        return ''
    with _LOCK, rc_context({'svg.fonttype': 'none', 'font.size': 8}):
        figure = Figure(figsize=(7, 2.6), layout='constrained')
        axes = figure.subplots()
        for start, end, label, _, color in BANDS:
            axes.axvspan(start, end, color=color, alpha=.35, label=label)
        for index, (name, value) in enumerate(rows):
            axes.plot(value, index, 'v', color='#144b64', markersize=9)
            axes.annotate(f'{value:g} cb', (value, index), xytext=(0, 10), textcoords='offset points', ha='center')
        axes.set_yticks(range(len(rows)), [name for name, _ in rows])
        axes.set_ylim(-.7, len(rows) - .3)
        axes.set_xlim(0, 200)
        axes.set_xticks([0, 10, 30, 60, 100, 200])
        axes.set_xlabel('Tensión del agua en el suelo (cb) · última lectura guardada')
        axes.set_title('Tensión del suelo · escala orientativa', loc='left', fontweight='bold')
        axes.legend(loc='upper center', bbox_to_anchor=(.5, -.3), ncols=3, fontsize=6)
        return _svg(figure)


def parcel_map_figure(context):
    """A local vector sketch of saved geometry; no external map tiles."""
    geometry = (context.get('plot') or {}).get('geojson') or {}
    if geometry.get('type') == 'Feature':
        geometry = geometry.get('geometry') or {}
    polygons = [geometry.get('coordinates')] if geometry.get('type') == 'Polygon' else geometry.get('coordinates') if geometry.get('type') == 'MultiPolygon' else []
    if not polygons:
        return ''
    with _LOCK, rc_context({'svg.fonttype': 'none', 'font.size': 9}):
        figure = Figure(figsize=(7, 3), layout='constrained')
        axes = figure.subplots()
        for polygon in polygons:
            if not polygon:
                continue
            for index, ring in enumerate(polygon):
                if not ring:
                    continue
                x, y = zip(*[(point[0], point[1]) for point in ring])
                axes.fill(x, y, color='#9dd1b7' if index == 0 else 'white', alpha=.6)
                axes.plot(x, y, color='#18735b', linewidth=1.5)
        axes.set_xlabel('Longitud'); axes.set_ylabel('Latitud')
        axes.set_title('Delimitación de la parcela · geometría guardada', loc='left', fontweight='bold')
        axes.grid(alpha=.2)
        axes.ticklabel_format(useOffset=False)
        return _svg(figure)
