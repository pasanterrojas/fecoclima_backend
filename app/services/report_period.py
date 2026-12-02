"""Additional user-selected historical period; operational alert remains unchanged."""
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.db.models import Station, WeatherReading
from app.services.weather import summarize_readings_for_conditions, effective_soil_moisture_unit


async def general_period_context(db, context, period):
    from app.core.config import settings
    zone = context.get('timezone') or settings.prediction_timezone
    tz = ZoneInfo(zone)
    first, last = date.fromisoformat(period['start_date']), date.fromisoformat(period['end_date'])
    if last < first or (last-first).days > 365 or last > datetime.now(tz).date():
        raise ValueError('Seleccione un período histórico válido de hasta 366 días.')
    start = datetime.combine(first, time.min, tzinfo=tz).astimezone(UTC)
    until = datetime.combine(last + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    results = []
    ids = list(dict.fromkeys(row['station_id'] for row in context.get('station_influences') or []))
    for station_id in ids:
        station = await db.get(Station, UUID(str(station_id)))
        if not station:
            continue
        rows = list((await db.scalars(select(WeatherReading).where(
            WeatherReading.station_id == station.id, WeatherReading.sampled_at >= start,
            WeatherReading.sampled_at < until,
        ).order_by(WeatherReading.sampled_at))).all())
        # Include midnight; no part of a preceding day is silently subtracted.
        values = summarize_readings_for_conditions(rows, station)
        fields = [('temperature_avg_c','Temperatura media','°C'),
                  ('humidity_avg_pct','Humedad relativa media','%'),
                  ('rain_sum_mm','Lluvia acumulada','mm'),
                  ('soil_temperature_avg_c','Temperatura media del suelo','°C'),
                  ('soil_moisture_avg_pct','Lectura media del sensor de suelo',effective_soil_moisture_unit(station)),
                  ('leaf_wetness_hours','Mojado foliar según configuración','h'),
                  ('evapotranspiration_sum_mm','Evapotranspiración acumulada','mm')]
        mode = ((station.integration_config or {}).get('water_aggregation') or {}).get('rain_mm','unconfirmed')
        modes = (station.integration_config or {}).get('water_aggregation') or {}
        for field, key in [('rain_mm', 'rain_sum_mm'), ('evapotranspiration_mm', 'evapotranspiration_sum_mm')]:
            if modes.get(field) not in {'daily_counter', 'interval_sum'}:
                values[key] = None
        results.append({'name':station.name,'samples':len(rows),'from':start.isoformat(),'to':until.isoformat(),
                        'rain_mode':mode,'metrics':[{'label':label,'value':values.get(key),'unit':unit} for key,label,unit in fields]})
    return {'start':first.isoformat(),'end':last.isoformat(),'timezone':zone,'stations':results,
            'generated_at':datetime.now(UTC).isoformat()}
