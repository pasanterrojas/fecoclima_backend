from app.services.report_dates import report_date


def test_readable_report_dates_convert_zone_without_changing_calendar_dates():
    assert report_date('2026-12-02T10:02:15.833294+00:00', 'America/Costa_Rica') == '2 dic 2026, 04:02 (UTC-06:00)'
    assert report_date('2026-11-29T10:02:15.833294+00:00', 'America/Asuncion') == '29 nov 2026, 07:02 (UTC-03:00)'
    assert report_date('2026-12-02', 'America/Costa_Rica') == '2 dic 2026'
    assert report_date(None) == 'No disponible'
    assert report_date('fecha inválida') == 'No disponible'
    assert 'UTC+00:00' in report_date('2026-12-02T10:02:00Z', 'invalid/zone')
