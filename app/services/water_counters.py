"""Water-channel aggregation follows each station's explicit delivery mode."""

from datetime import UTC
from math import isfinite
from zoneinfo import ZoneInfo


def water_total(readings, station, field, *, window_start=None, baseline=None):
    config = getattr(station, "integration_config", None) or {}
    inventory = (config.get("sensor_inventory") or {}).get("sensors") or {}
    pending = (config.get("sensor_capabilities_audit") or {}).get("mapping_pending_fields") or []
    if inventory.get(field) in {"not_installed", "not_integrated"} or field in pending:
        return None
    modes = config.get("water_aggregation") or {}
    mode = modes.get(field)
    pairs = []
    interval_values = []
    for row in readings:
        value = getattr(row, field, None)
        if isinstance(value, bool) or not isinstance(value, int | float) or not isfinite(value) or value < 0:
            continue
        if field == "rain_mm" and value > 1000:
            continue
        if mode in {None, "interval_sum"}:
            interval_values.append(value)
            continue
        at = getattr(row, "sampled_at", None)
        if at is None:
            return None
        at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
        pairs.append((at, value))
    if mode in {None, "interval_sum"}:
        # Preserve legacy stations without metadata; audits expose the unconfirmed mode.
        return round(sum(interval_values), 3) if interval_values else None
    pairs = sorted(dict(pairs).items())
    if not pairs or mode == "unconfirmed":
        return None
    if mode != "daily_counter":
        return None
    zone = ZoneInfo(station.timezone or "America/Asuncion")
    result = 0.0
    previous_day, previous_value = None, 0.0
    if window_start:
        start = (
            window_start.replace(tzinfo=UTC) if window_start.tzinfo is None else window_start.astimezone(UTC)
        )
        day = pairs[0][0].astimezone(zone).date()
        local_start = start.astimezone(zone)
        if day == local_start.date() and (local_start.hour or local_start.minute or local_start.second):
            value = getattr(baseline, field, None) if baseline else None
            at = getattr(baseline, "sampled_at", None) if baseline else None
            if at is not None:
                at = at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
            if (
                not isinstance(value, int | float)
                or isinstance(value, bool)
                or not isfinite(value)
                or value < 0
                or not at
                or at > start
                or at.astimezone(zone).date() != day
                or (start - at).total_seconds() > max(60, 3 * (station.expected_interval_minutes or 10)) * 60
            ):
                return None  # Cannot subtract the part before the requested window.
            previous_day, previous_value = day, value
    for at, value in pairs:
        day = at.astimezone(zone).date()
        if previous_day != day:
            previous_value = 0.0
        result += value - previous_value if value >= previous_value else value
        previous_day, previous_value = day, value
    return round(result, 3)
