from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.services.soil_tension import latest_tension_observation

NOW = datetime(2026, 12, 2, 10, 10, tzinfo=UTC)


def reading(hours, value):
    return SimpleNamespace(sampled_at=NOW - timedelta(hours=hours), soil_moisture_pct=value)


def test_null_latest_row_keeps_dated_previous_measurement_without_mutating_readings():
    rows = [reading(0, None), reading(3.5, 81)]
    result = latest_tension_observation(rows, 'cb', reference=NOW, window_hours=72, field_state='STALE')
    assert result['value'] == 81 and result['stale'] is True
    assert result['sampled_at'] == '2026-12-02T06:40:00+00:00'
    assert rows[0].soil_moisture_pct is None


def test_window_units_inventory_and_valid_zero_are_respected():
    args = dict(reference=NOW, window_hours=72)
    assert latest_tension_observation([reading(73, 81)], 'cb', **args) is None
    assert latest_tension_observation([reading(-1, 81)], 'cb', **args) is None
    assert latest_tension_observation([reading(0, 81)], '%', **args) is None
    assert latest_tension_observation([reading(0, 81)], 'cb', field_state='MAPPING_PENDING', **args) is None
    assert latest_tension_observation([reading(0, 201)], 'cb', **args) is None
    result = latest_tension_observation([reading(0, 0)], 'cb', **args)
    assert result['value'] == 0 and result['stale'] is False
