"""Actionable contingency from independently usable evidence; never impute sensors."""

from math import isfinite


def producer_alert(context: dict) -> dict | None:
    window = (context.get("windows") or {}).get(str(context.get("selected_window_hours", 72))) or {}
    styles = {
        "NINGUNA": ("Sin alerta", "green"),
        "MODERADA": ("Atención", "yellow"),
        "GRAVE": ("Alerta alta", "red"),
    }
    level = window.get("level")
    if level not in styles:
        return None
    supported = any(
        not station.get("stale")
        and station.get("completeness_pct", 0) >= 80
        and len((station.get("alert") or {}).get("possible_levels") or []) <= 1
        and any(
            c.get("status") in {"met", "not_met"}
            and not isinstance(c.get("value"), bool)
            and isinstance(c.get("value"), int | float)
            and isfinite(c["value"])
            for c in (station.get("alert") or {}).get("conditions") or []
        )
        for station in window.get("stations") or []
    )
    if not supported:
        return None
    label, color = styles[level]
    return {"level": level, "label": label, "color": color, "basis": "published_rules_with_measured_evidence"}


def decision_support(context: dict) -> dict:
    window = (context.get("windows") or {}).get(str(context.get("selected_window_hours", 72))) or {}
    signals, actions, sources = [], [], []
    for station in window.get("stations") or []:
        if station.get("stale") or station.get("completeness_pct", 0) < 80:
            continue
        for condition in (station.get("alert") or {}).get("conditions") or []:
            if condition.get("status") != "met":
                continue
            signals.append(
                {
                    "text": condition["label"],
                    "kind": "observed_condition",
                    "station_id": station.get("station_id"),
                    "value": condition.get("value"),
                    "unit": condition.get("unit"),
                }
            )
        if any(
            c.get("status") in {"met", "not_met"}
            for c in (station.get("alert") or {}).get("conditions") or []
        ):
            sources.append("Mediciones de las estaciones seleccionadas para el polígono")
    if signals:
        actions.append(
            "Priorice una recorrida: hay condiciones medidas que favorecen riesgos para el cultivo. "
            "Confirme síntomas con su técnico antes de tratar."
        )
    satellite = context.get("satellite") or {}
    values = [satellite.get("ndvi"), *(satellite.get("indices") or {}).values()]
    if not satellite.get("data_is_stale") and any(
        isinstance(v, int | float) and not isinstance(v, bool) and isfinite(v) for v in values
    ):
        sources.append("Imagen satelital seleccionada del polígono")
        actions.append(
            "Compare las zonas de menor vegetación en la imagen y revíselas en campo; "
            "la imagen por sí sola no confirma una enfermedad."
        )
    forecast = context.get("forecast") or {}
    rainy_days = []
    if forecast.get("status") == "COMPLETED":
        for day in forecast.get("days") or []:
            rain = (day.get("variables") or {}).get("precipitation_mm") or {}
            rain = rain.get("value") if isinstance(rain, dict) else None
            if rain is None:
                rain = day.get("precipitation_mm")
            if isinstance(rain, int | float) and not isinstance(rain, bool) and isfinite(rain) and rain > 0:
                rainy_days.append(str(day.get("date", "")))
        if rainy_days:
            sources.append("Pronóstico para la parcela (estimación, no medición)")
            actions.append(
                "Se prevé lluvia: revise el pronóstico antes de organizar las labores "
                "y compruebe el drenaje de las zonas bajas."
            )
    for guide in (context.get("documentary_monitoring") or [])[:2]:
        for inspection in (guide.get("inspection") or [])[:1]:
            actions.append(str(inspection))
        if guide.get("inspection"):
            sources.append("Guía del cultivo para la etapa estimada")
    if not actions:
        actions.append(
            "Recorra la parcela y compare plantas de distintas zonas: "
            "revise hojas, tallos y humedad del suelo. "
            "Registre diferencias y compártalas con su técnico para decidir la siguiente labor."
        )
    limited = window.get("level") in {None, "DATOS_INSUFICIENTES", "EVALUACION_PARCIAL"}
    return {
        "revision": "parcel-contingency-v1",
        "mode": "CONTINGENCY" if limited else "STANDARD",
        "title": "Priorice una revisión de su cultivo" if signals else "Su plan para revisar la parcela",
        "summary": "Hay señales medidas para orientar su recorrida."
        if signals
        else "Use la imagen, el pronóstico y la etapa del cultivo para organizar su próxima revisión."
        if sources
        else "Puede avanzar con una revisión guiada en campo.",
        "signals": signals,
        "actions": list(dict.fromkeys(actions))[:5],
        "sources": list(dict.fromkeys(sources)),
        "forecast_rain_dates": rainy_days,
        "risk_level": window.get("level"),
        "diagnosis_confirmed": False,
        "scope": (
            "Orientación preventiva para el polígono; no sustituye sensores ni confirma ausencia de riesgo."
        ),
        "imputed_variables": [],
    }
