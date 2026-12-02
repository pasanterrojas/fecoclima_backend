"""Readable Spanish dates for reports without changing saved timestamps."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MONTHS = ('ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic')


def report_date(value, zone='America/Asuncion'):
    if value is None or not str(value).strip():
        return 'No disponible'
    text = str(value).strip()
    try:
        if len(text) == 10:
            day = date.fromisoformat(text)
            return f'{day.day} {MONTHS[day.month - 1]} {day.year}'
        stamp = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        try:
            local = stamp.astimezone(ZoneInfo(zone))
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            local = stamp.astimezone(timezone.utc)
            zone = 'UTC'
        offset = local.strftime('%z')
        offset = f'{offset[:3]}:{offset[3:]}'
        return f'{local.day} {MONTHS[local.month - 1]} {local.year}, {local:%H:%M} (UTC{offset})'
    except (ValueError, TypeError):
        return 'No disponible'
